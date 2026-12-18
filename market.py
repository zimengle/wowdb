"""Local, idempotent ForeverAH import. Monetary fields use copper."""
from collections import defaultdict
from contextlib import closing
import json
import math
import re
import sqlite3
import zlib

import export as fah
from paths import DB, HISTORY, PROF, WTF

PROFESSIONS = {171:'炼金术', 164:'锻造', 165:'制皮', 197:'裁缝', 202:'工程学', 333:'附魔',
               185:'烹饪', 186:'采矿', 129:'急救', 40:'毒药'}
CLASSES = {0:'消耗品',1:'容器',2:'武器',4:'护甲',5:'材料',6:'弹药',7:'商品',9:'配方',11:'箭袋',12:'任务',13:'钥匙',15:'其它'}


def connect():
    return sqlite3.connect(HISTORY, timeout=20)


def initialize():
    HISTORY.parent.mkdir(exist_ok=True)
    with closing(connect()) as db, db:
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS scans (
                market TEXT, ts INTEGER, meta TEXT NOT NULL, payload BLOB NOT NULL, PRIMARY KEY(market,ts)
            );
            CREATE TABLE IF NOT EXISTS history (
                market TEXT, item INTEGER, ts INTEGER, low REAL, median REAL, units INTEGER,
                PRIMARY KEY(market,item,ts)
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS archives (
                market TEXT, ts INTEGER, filename TEXT NOT NULL,
                PRIMARY KEY(market,ts), FOREIGN KEY (market,ts) REFERENCES scans(market,ts)
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS imports (
                id INTEGER PRIMARY KEY, at INTEGER NOT NULL, source TEXT, filename TEXT,
                status TEXT, market TEXT, ts INTEGER, rows INTEGER, message TEXT
            );
            CREATE INDEX IF NOT EXISTS history_time ON history (market, ts);
        """)


def game_catalog():
    if not DB.is_file():
        raise FileNotFoundError('缺少 wow_full_database.db，请先运行 build_db.py')
    with closing(sqlite3.connect(DB.as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('pragma trusted_schema=off')
        origin = dict(db.execute('select * from origin').fetchone()) if db.execute(
            "select 1 from sqlite_master where type='table' and name='origin'").fetchone() else {}
        if origin.get('product', 'wowf') != 'wowf':
            raise ValueError('数据库客户端分支不是 wowf')
        items = {r['item_id']: dict(r) for r in db.execute(
            """select item_id,name,quality,class_id,sell_price_copper,buy_price_copper,max_stack,bonding
            from items where lower(source) not like '%sample%'""")}
        spells = {r['spell_id']:dict(r) for r in db.execute(
            """select spell_id,name,profession_id,crafted_item_id,crafted_qty_min,reagents_json
            from spells where crafted_item_id>0 and reagents_json!='[]' and lower(source) not like '%sample%'""")}
    if not items or not spells:
        raise ValueError('静态库缺少实测物品或配方，已排除样例数据')
    return items, spells, origin


def blocks(text):
    # Read only the data literals. Do not load or execute third-party Lua.
    yield from re.finditer(r'^([ ]{6})\[(\d+)\] = \{\n(.*?)^\1\},', text, re.M | re.S)


def recipes_and_vendors(items, spells):
    recipes, vendors = {}, {}
    for path in (PROF/'Recipes').glob('*.lua'):
        for match in blocks(path.read_text(encoding='utf-8-sig')):
            spell = int(match[2])
            r = spells.get(spell)
            if not r:
                continue
            text = match[3]
            if 'availability = "live"' not in text or 'outputKind = "item"' not in text:
                continue
            nums = {k:int(v) for k,v in re.findall(r'^        (\w+) = (\d+),', text, re.M)}
            output = r['crafted_item_id']
            if nums.get('outputItemID') != output or nums.get('spellID') != spell:
                continue
            reagents = sorted((int(a['item_id']),int(a['qty'])) for a in json.loads(r['reagents_json']))
            check = sorted((int(i),int(q)) for q,i in re.findall(r'\{ count = (\d+), itemID = (\d+) \}',text))
            if not reagents or check != reagents or any(q <= 0 or i == output for i,q in reagents):
                continue
            prof = PROFESSIONS.get(nums.get('skillLineID'))
            cdg = re.search(r'^        cooldownGroup = "([^"]+)",', text, re.M)
            if prof and nums.get('outputCountMin',0)>0:
                recipes[spell] = dict(spell=spell, prof=prof, skill=nums.get('learnedAt',0),
                    yieldMin=nums['outputCountMin'], cd=nums.get('cooldownSeconds',0),
                    cdGroup=cdg[1] if cdg else '', output=output, mats=reagents, title=r['name'])
    if not recipes:
        # A corrected external DataForge export can supply professions directly.
        for spell, r in spells.items():
            if r['profession_id'] in PROFESSIONS and r['crafted_qty_min']>0:
                mats = [(int(a['item_id']),int(a['qty'])) for a in json.loads(r['reagents_json'])]
                if mats and all(q>0 for _,q in mats):
                    recipes[spell] = dict(spell=spell, prof=PROFESSIONS[r['profession_id']], skill=0,
                        yieldMin=r['crafted_qty_min'], cd=None, cdGroup='', output=r['crafted_item_id'], mats=mats, title=r['name'])
    file = PROF/'Sources.lua'
    if file.exists():
        offers = file.read_text(encoding='utf-8-sig').partition('    vendorOffers = {')[2]
        for match in blocks(offers):
            item = int(match[2])
            # Use only common, unlimited, verified offers. DB buy_price alone is not proof of availability.
            if 'commonVendorCount' not in match[3]:
                continue
            offers = []
            for line in match[3].splitlines():
                if 'maxStock = -1,' in line and 'priceVerified = true' in line:
                    a = {k:int(v) for k,v in re.findall(r'(\w+) = (\d+)',line)}
                    if a.get('priceCopper'):
                        offers.append((a.get('bundleSize',1),a['priceCopper']))
            if offers:
                base = items.get(item,{}).get('buy_price_copper',0)
                if len({o[0] for o in offers})==1:
                    vendors[item] = (offers[0][0],max(base,max(p for _,p in offers)))
                else:
                    # Mixed pack sizes: take the highest unit-price verified offer to stay conservative.
                    bundle, price = max(offers, key=lambda o: (o[1]/o[0], -o[0]))
                    vendors[item] = (bundle, max(base, price) if bundle==1 else price)
    return list(recipes.values()), vendors


def watchlist():
    """Read optional static sales-grade hints from DungeonsForeverProf (no Lua execution)."""
    file = PROF/'MarketWatchlist.lua'
    if not file.is_file():
        return {}, {}
    text = file.read_text(encoding='utf-8-sig')
    tables = {}
    for m in re.finditer(r'^      \["([^"]+)"\] = \{\n(.*?)^      \},', text, re.M | re.S):
        slug = m[1].lower()
        entries = {}
        for row in re.finditer(r'\[(\d+)\] = \{[^}]*?avgDailySold = ([0-9.]+)[^}]*?grade = "([A-Z]+)"', m[2]):
            entries[int(row[1])] = (float(row[2]), row[3])
        if entries:
            tables[slug] = entries
    updated = re.search(r'updatedAt = "([^"]+)"', text)
    window = re.search(r'windowDays = (\d+)', text)
    meta = dict(updatedAt=updated[1] if updated else '', windowDays=int(window[1]) if window else 0,
                markets={k:len(v) for k,v in tables.items()})
    return tables, meta


def watchlist_for(key, tables):
    parts = key.split('/')
    if len(parts)!=4 or parts[0]!='5':
        return {}
    return tables.get(f'cn/{parts[1].lower()}-{parts[3].lower()}', {})


def read_book(source, stamp, scan, records=None):
    meta, cols = scan['meta'],scan['columns']
    total = int(meta['expected'])
    if meta['currency']!='copper' or not 0<total<=source.stat().st_size//10 or int(meta['invalid']):
        raise ValueError('挂单数量、异常数或币种不正确')
    seen = bytearray(total)
    ladder, variants = defaultdict(dict), defaultdict(dict)
    quantity = buyouts = 0
    if records is None:
        records = (row for ts,_,data in fah.blocks(source,True) if ts==stamp for row in fah.records(data))
    for row in records:
        if len(row)!=len(cols['auctions']):
            raise ValueError('挂单字段数量异常')
        idx, key, vid, count, price = int(row[0]),row[1],row[2],int(row[3]),int(row[6])
        var = scan['variants'][vid]
        if (not 0<=idx<total or seen[idx] or not 0<count<2**53 or not 0<=price<2**53
                or row[-1] or var[0]!=key or key not in scan['items']):
            raise ValueError('索引重复或物品关联错误')
        quantity += count
        seen[idx] = 1
        if price<=0:
            continue
        buyouts += 1
        unit = price/count
        level = ladder[key].setdefault(unit,[0,0,0])
        level[0] += count
        level[1] += 1
        level[2] += price
        name = var[1]
        if name:
            v = variants[key].setdefault(name,[0,unit])
            v[0] += count
            v[1] = min(v[1],unit)
    fah.validate(scan)
    if not all(seen) or buyouts!=int(meta['buyoutCount']) or quantity!=int(meta['quantity']):
        raise ValueError('快照校验失败，未覆盖历史')
    result = {}
    for key, fields in scan['items'].items():
        p = scan['prices'][key]
        levels = [[u,*b] for u,b in sorted(ladder[key].items())]
        if (sum(x[1] for x in levels)!=int(p[3]) or sum(x[3] for x in levels)!=int(p[6])
                or sum(x[2] for x in levels)!=int(p[2]) or not 0<int(key)<2**32
                or str(int(key))!=key):
            raise ValueError(f'物品 {key} 的价格或数量不一致')
        for field in (2,9,10,11):
            if fields[field] and not -1<=int(fields[field])<2**53:
                raise ValueError('物品字段异常')
        if levels and not math.isclose(float(p[7]),levels[0][0],rel_tol=1e-8):
            raise ValueError('最低价异常')
        thresholds = [int(p[3])*q for q in (1,2,3)]
        summed = check = 0
        for price, units, _, _ in levels:
            summed += units*4
            while check<3 and summed>=thresholds[check]:
                if not math.isclose(float(p[9+check]),price,rel_tol=1e-8):
                    raise ValueError('分位价异常')
                check += 1
        if not levels and any(p[9:12]):
            raise ValueError('竞拍单缺少有效一口价')
        labels = sorted(([k,*v] for k,v in variants[key].items()),key=lambda a:-a[1])
        result[key] = dict(id=int(key), name=fields[0], category=fields[5], sub=fields[6],
             quality=fields[2], icon=int(fields[9] or 0), sell=fields[10], cls=fields[11],
             lots=int(p[2]), units=int(p[3]), low=levels[0][0] if levels else 0,
             q1=float(p[9] or 0), median=float(p[10] or 0), q3=float(p[11] or 0),
             levels=levels, variants=labels)
    return result


def sources():
    return sorted([f for pat in ('ForeverAH.lua','ForeverAH.lua.bak') for f in
        WTF.glob('*/SavedVariables/'+pat)], key=lambda p:p.stat().st_mtime,reverse=True)


def sync():
    from importer import ingest, summary
    return summary([e for path in sources() for e in ingest(path,'WTF')])


def scans():
    with closing(connect()) as db:
        return [json.loads(m) for m, in db.execute('select meta from scans order by ts desc')]


def load(key, stamp, items):
    with closing(connect()) as db:
        row = db.execute('select payload from scans where market=? and ts=?',(key,stamp)).fetchone()
        if not row:
            raise ValueError('快照不存在')
        book = {int(k):v for k,v in json.loads(zlib.decompress(row[0])).items()}
        times = [t for t, in db.execute(
            'select ts from scans where market=? and ts<? order by ts desc limit 12',(key,stamp))]
        history = defaultdict(list)
        if times:
            for i,ts,low in db.execute('select item,ts,low from history where market=? and ts>=? and ts<? and low>0 order by ts desc',
                                        (key,min(times),stamp)):
                history[i].append([ts,low])
    for i,r in book.items():
        ref = items.get(i,{})
        names = {v[0].partition('之')[2] or v[0] for v in r['variants']}
        fallback = r['variants'][0][0] if r['variants'] else f'物品 #{i}'
        if len(r['variants'])>1 and len(names)==1:
            fallback = next(iter(names))
        r['name'] = r['name'] or ref.get('name') or fallback
        r['cls'] = int(r['cls']) if r['cls'] else ref.get('class_id',-1)
        r['category'] = r['category'] or CLASSES.get(r['cls'],'其它')
        r['quality'] = int(r['quality']) if r['quality'] else ref.get('quality',1)
        r['sellSource'] = '游戏缓存' if r['sell'] else ('wowdb' if ref else '未知')
        r['sell'] = int(r['sell']) if r['sell'] else ref.get('sell_price_copper',0)
        r['maxStack'] = max(1, int(ref.get('max_stack') or 1))
        r['history'] = history[i]
        r['prior'] = history[i][0][1] if history[i] and history[i][0][0]==times[0] else None
    return book


def series(market,item,stamp):
    with closing(connect()) as db:
        return [list(r) for r in db.execute('select ts,low,median,units from history where market=? and item=? and ts<=? order by ts',
                                           (market,item,stamp))]


def timeline(key, item, stamp):
    # Leave gaps when an item was absent or had no buyout.
    with closing(connect()) as db:
        return [list(r) for r in db.execute("""
            SELECT s.ts, nullif(h.low,0), nullif(h.median,0), h.units
            FROM scans s LEFT JOIN history h
              ON h.market=s.market AND h.ts=s.ts AND h.item=?
            WHERE s.market=? AND s.ts<=? ORDER BY s.ts
        """, (item,key,stamp))]
