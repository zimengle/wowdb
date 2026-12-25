"""Read public, faction-specific WoW Forever AH listings from Qiandao."""
import http.client
import json
import os
import time
import zlib
from contextlib import closing
from functools import lru_cache
from urllib.parse import urlencode

import market
from update_raid_prices import fetch

API = '/wow-auction-web/v1/'
BACKUP = 'https://www.wirus.cn/data/ah/'
MARKETS = {f'{pool}-{side.lower()}': (rule, side)
           for pool, rule in [('normal', 'PvE'), ('pvp', 'PvP'), ('rp', 'RP-PvE'), ('rp-pvp', 'RP-PvP')]
           for side in ('Horde', 'Alliance')}


def key(slug):
    rule, side = MARKETS[slug]
    return f'qd/{rule}//{side}'


def selected():
    override = os.getenv('GOLDVEIN_AH_MARKETS', '').strip()
    if override:
        names = list(dict.fromkeys(x.strip() for x in override.split(',')))
        if not all(x in MARKETS for x in names):
            raise ValueError('GOLDVEIN_AH_MARKETS 支持 ' + ', '.join(MARKETS))
        return names
    # Only use market identities from previous scans, never their prices.
    with closing(market.connect()) as db:
        markets = db.execute('SELECT market FROM scans GROUP BY market ORDER BY max(ts) DESC').fetchall()
    names = []
    for (name,) in markets:
        parts = name.split('/')
        if len(parts) != 4 or parts[0] not in ('5', 'qd'):
            continue
        for slug, pair in MARKETS.items():
            if pair == (parts[1], parts[3]) and slug not in names:
                names.append(slug)
    return names or ['normal-horde']


def request(conn, path, **params):
    conn.request('GET', API + path + ('?' + urlencode(params) if params else ''),
                 headers={'Accept': 'application/json', 'User-Agent': 'Goldvein/1.0 (WoW Forever price reader)'})
    with conn.getresponse() as res:
        if res.status != 200:
            raise ValueError(f'千岛 HTTP {res.status}')
        payload = res.read(1024 * 1024 + 1)
    if len(payload) > 1024 * 1024:
        raise ValueError('千岛响应过大')
    response = json.loads(payload)
    if response['code'] != 0 or not isinstance(response['data'], dict):
        raise ValueError('千岛接口未返回有效行情')
    return response['data']


def positive(value):
    if type(value) is not int or not 0 < value < 2**53:
        raise ValueError('千岛返回的数值无效')
    return value


class Changed(ValueError):
    pass


def row_of(iid, name, cls, quality, low, units, lots, suffix):
    if (positive(lots) > positive(units) or not isinstance(name or '', str)
            or (cls is not None and type(cls) is not int)
            or (quality is not None and type(quality) is not int)):
        raise ValueError('挂单数量或物品信息异常')
    # Only a single listing guarantees its entire quantity at the quoted unit price.
    qty = units if lots == 1 else 1
    return dict(id=positive(iid), name=(name or '')[:160], cls=str(cls) if cls is not None else '',
                quality=str(quality) if quality is not None else '', category='', sub='', icon=0, sell='',
                low=positive(low), units=units, lots=lots, q1=0, median=0, q3=0, variants=[],
                randomSuffix=bool(suffix), levels=[[low, qty, 1, low * qty]])


def overview(conn, slug, stamp, progress=print, version=None):
    """Use server cursors, and never publish pages from different scans together."""
    if version is None:
        return _pages(conn, slug, stamp, progress, None, None)
    revision = f'{stamp}/{version}'
    with closing(market.connect()) as db:
        with db:
            db.execute('DELETE FROM ah_pages WHERE market=? AND version<>?', (slug, revision))
        try:
            return _pages(conn, slug, stamp, progress, db, revision)
        except (Changed, zlib.error, json.JSONDecodeError):
            with db:
                db.execute('DELETE FROM ah_pages WHERE market=? AND version=?', (slug, revision))
            raise


def _pages(conn, slug, stamp, progress, db, revision):
    rows = {}
    params = dict(m=slug, catKey='all', limit=50)
    total = None
    seen = set()
    while True:
        page_key = (slug, revision, params.get('cursor', ''))
        cached = db and db.execute(
            'SELECT page FROM ah_pages WHERE market=? AND version=? AND cursor=?', page_key).fetchone()
        if cached:
            page = json.loads(zlib.decompress(cached[0]))
        else:
            if rows:
                time.sleep(0.25)
            page = request(conn, 'items/overview', **params)
        if total is None:
            total = positive(page['totalCount'])
        if (page['marketCoverageState'] != 'full' or total > 30000 or page['totalCount'] != total
                or not page['rows'] or len(page['rows']) > 50):
            raise Changed('千岛行情覆盖不完整或已换版')
        for row in page['rows']:
            item = row['item']
            iid = positive(item['itemId'])
            if row['quoteSnapshotTsMs'] != stamp or iid in rows:
                raise Changed(f'千岛翻页期间行情已变动 #{iid}')
            if row['isOnsale'] is not True or row['suffixId'] != 0:
                raise ValueError('千岛物品状态异常')
            rows[iid] = row_of(iid, item.get('nameCn'), item.get('classId'), item.get('quality'),
                               row['lowestPrice'], row['onsaleCount'], row['listingCount'],
                               item.get('hasRandomSuffix'))
        if not page['hasMore']:
            break
        cursor = page['nextCursor']
        if not isinstance(cursor, str) or not cursor or len(cursor)>512 or cursor in seen or len(rows) >= total:
            raise Changed('千岛分页中断')
        if db and not cached:
            # Partial downloads are never visible to the application or the addon.
            blob = zlib.compress(json.dumps(page, ensure_ascii=False).encode(), 1)
            with db:
                db.execute('INSERT OR REPLACE INTO ah_pages VALUES(?,?,?,?)', (*page_key, blob))
        params['cursor'] = cursor
        seen.add(cursor)
        if len(seen) % 10 == 1:
            progress(f'千岛 {slug}  {len(rows)} / {total}')
    if len(rows) != total:
        raise Changed('千岛物品总数校验失败')
    return rows


@lru_cache(maxsize=256)
def depth(name, ts, iid, low, units):
    """Fetch only on explicit item lookup. Reject depth from another snapshot."""
    slug = next((s for s in MARKETS if key(s) == name), None)
    if not slug:
        return []
    with closing(http.client.HTTPSConnection('qiandao.com', timeout=8)) as conn:
        data = request(conn, 'items/' + str(positive(iid)), m=slug, suffixId=0)
    meta = data['exactMetrics']
    if (meta.get('ladderSnapshotTsMs') != ts * 1000 or meta.get('quoteSnapshotTsMs') != ts * 1000
            or meta.get('onsaleCount') != units or meta.get('lowestPrice') != low):
        return []
    levels = []
    total = quantity = 0
    for line in data['priceLevels']:
        n, cost = positive(line['quantity']), positive(line['cumCost'])
        quantity += n
        if quantity != line['cumQty'] or quantity > units or cost <= total:
            raise ValueError('挂单档位校验失败')
        levels.append([(cost-total)/n, n, positive(line['listingCount']), cost-total])
        total = cost
    return levels


def fallback(slug, latest):
    info = next((h for h in fetch(BACKUP + 'index.json')['houses'] if h['key'] == slug), None)
    if not info:
        raise ValueError('备用站未覆盖该市场')
    ts = positive(info['updated'])
    if ts <= latest:
        return None
    data = fetch(BACKUP + slug + '.json')
    snap = data['snapshot']
    if data['key'] != slug or snap['house']['key'] != slug or ts != snap['time']:
        raise ValueError('备用行情市场或时间不符')
    # WIRUS separates random suffixes. Aggregate by item ID, without pooling quantiles.
    rows = {}
    for item in data['items']:
        iid = positive(item['id'])
        old = rows.get(iid)
        low, units, lots = positive(item['min']), positive(item['qty']), positive(item['l'])
        if old:
            low = min(low, old['low'])
            units += old['units']
            lots += old['lots']
        rows[iid] = row_of(iid, item['n'], item['c'], item['q'], low, units, lots, old is not None)
    if len(rows) != positive(snap['items']) or sum(r['lots'] for r in rows.values()) != snap['listings']:
        raise ValueError('备用行情不完整')
    return ts, rows


def latest_scan(db, slug):
    row = db.execute('SELECT meta FROM scans WHERE market=? ORDER BY ts DESC LIMIT 1', (key(slug),)).fetchone()
    return json.loads(row[0]) if row else {}


def publish(slug, ts, version, source, rows):
    """Publish a complete new revision only. Keep the old one readable until commit."""
    if not rows or not 0 < ts <= time.time() + 300:
        raise ValueError('行情为空或发布时间异常')
    name = key(slug)
    rule, side = MARKETS[slug]
    lots = sum(r['lots'] for r in rows.values())
    payload = zlib.compress(json.dumps(rows, ensure_ascii=False, separators=(',', ':')).encode(), 3)
    with closing(market.connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        last = latest_scan(db, slug)
        if ts <= int(last.get('observedAt', 0)):
            return False
        before = {iid: (price, units) for iid, price, units in db.execute(
            'SELECT item,low,units FROM history WHERE market=? AND ts=?', (name, last.get('observedAt')))}
        changed = sum(before.get(i) != (r['low'], r['units']) for i, r in rows.items())
        meta = dict(key=name, ruleset=rule, faction=side, realm='', region='5', currency='copper',
                    source=source, ahMarket=slug, ahVersion=version, observedAt=str(ts),
                    rows=str(lots), expected=str(lots), buyoutCount=str(lots), itemCount=str(len(rows)),
                    changed=changed, removed=len(before.keys() - rows.keys()))
        db.execute('INSERT INTO scans(market,ts,meta,payload) VALUES(?,?,?,?)',
                   (name, ts, json.dumps(meta, ensure_ascii=False), payload))
        db.executemany('INSERT INTO history(market,item,ts,low,median,units) VALUES(?,?,?,?,?,?)',
                       ((name, i, ts, r['low'], r['median'], r['units']) for i, r in rows.items()))
        if source == '千岛':
            db.execute('DELETE FROM ah_pages WHERE market=? AND version=?', (slug, f'{ts*1000}/{version}'))
    return True


def update(progress=print):
    market.initialize()
    added, notes = 0, []
    for slug in selected():
        with closing(market.connect()) as db:
            last = latest_scan(db, slug)
        ts = int(last.get('observedAt', 0))
        progress(f'正在检查千岛 {slug}')
        try:
            for attempt in range(2):
                try:
                    with closing(http.client.HTTPSConnection('qiandao.com', timeout=10)) as conn:
                        version = request(conn, 'markets/versions')['versions'][slug]
                        stamp = positive(version['publishedTsMs'])
                        if stamp // 1000 <= ts or version['version'] == last.get('ahVersion'):
                            break
                        rows = overview(conn, slug, stamp, progress, version['version'])
                        added += publish(slug, stamp // 1000, version['version'], '千岛', rows)
                        break
                except (Changed, http.client.RemoteDisconnected, ConnectionResetError):
                    if attempt:
                        raise
                    progress(f'正在重新核对千岛 {slug} 版本')
        except (ValueError, KeyError, TypeError, OSError, http.client.HTTPException) as exc:
            progress(f'{slug} 千岛读取失败，正在核对备用行情  {exc}')
            try:
                data = fallback(slug, ts)
                if data:
                    stamp, rows = data
                    added += publish(slug, stamp, f'wir:{stamp}', '无限图鉴 · WIRUS', rows)
                    notes.append(f'{slug} 使用无限图鉴备用行情')
                    continue
            except (ValueError, KeyError, TypeError, OSError, http.client.HTTPException) as err:
                progress(f'{slug} 备用行情读取失败  {err}')
            notes.append(f'{slug} 暂无更新，' + ('保留上次网络行情' if ts else '未取得网络行情'))
    return added, notes


def scans():
    return [s for s in market.scans() if s.get('ahMarket') in MARKETS and s['key'] == key(s['ahMarket'])]


def _latest_tooltip_scan(db, slug):
    rule, side = MARKETS[slug]
    rows = db.execute(
        "SELECT market, ts, meta FROM scans WHERE market=? OR market LIKE ? "
        "ORDER BY ts DESC, (market LIKE '5/%') DESC",
        (key(slug), f'5/{rule}/%/{side}'),
    ).fetchall()
    for market_key, ts, raw in rows:
        quotes = {
            i: (int(round(low)), units)
            for i, low, units in db.execute(
                'SELECT item, low, units FROM history WHERE market=? AND ts=? AND low>0',
                (market_key, ts),
            )
        }
        if quotes:
            meta = json.loads(raw)
            source = meta.get('source', '网络行情') if market_key.startswith('qd/') else '本机扫描'
            return [source, int(ts), quotes]
    return None


def tooltip_data():
    if not market.HISTORY.is_file():
        return {}
    output = {}
    with closing(market.connect()) as db:
        for slug in selected():
            entry = _latest_tooltip_scan(db, slug)
            if entry:
                output[slug] = entry
    return output


if __name__ == '__main__':
    count, warnings = update()
    print(f'新增 {count} 份网络行情', *warnings)
