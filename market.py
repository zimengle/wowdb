"""Local, idempotent ForeverAH import. Monetary fields use copper."""
from collections import defaultdict
from contextlib import closing
import json
import math
import re
import sqlite3
import time
import zlib

import build_db
import export as fah
from item_prices import no_vendor_ids, sell_price
from paths import DB, HISTORY, PROF, WTF

PROFESSIONS = {171:'炼金术', 164:'锻造', 165:'制皮', 197:'裁缝', 202:'工程学', 333:'附魔',
               185:'烹饪', 186:'采矿', 129:'急救', 40:'毒药'}
PROF_SLUGS = {'enchanting':'附魔'}
PREF_KEYS = frozenset({'cfg','stars','trades','lvlOpt','gearPlans','talentPlans','charProfiles'})
LVL_PROG_RE = re.compile(r'^lvlProg:[^\x00-\x1f]{1,220}:[a-z-]{1,32}$')
CLASSES = {0:'消耗品',1:'容器',2:'武器',4:'护甲',5:'材料',6:'弹药',7:'商品',9:'配方',11:'箭袋',12:'任务',13:'钥匙',15:'其它',18:'时光徽章'}
BONDINGS = {1:'拾取后绑定',2:'装备后绑定',3:'使用后绑定',4:'任务物品',5:'任务物品'}
INVENTORY_TYPES = {
    1:'头部',2:'颈部',3:'肩部',4:'衬衣',5:'胸部',6:'腰部',7:'腿部',8:'脚',
    9:'手腕',10:'手',11:'手指',12:'饰品',13:'单手',14:'副手',15:'远程',
    16:'背部',17:'双手',18:'背包',19:'战袍',20:'胸部',21:'主手',22:'副手',
    23:'副手物品',24:'弹药',25:'投掷',26:'远程',28:'圣物',
}
SUBCLASSES = {
    (0,0):'消耗品',(0,1):'药水',(0,2):'药剂',(0,3):'合剂',(0,4):'卷轴',(0,5):'食物和饮料',
    (0,6):'物品强化',(0,7):'绷带',(0,8):'其它',(0,14):'装置',(0,15):'物品强化',
    (1,0):'容器',(1,1):'灵魂袋',(1,2):'草药袋',(1,3):'附魔袋',(1,6):'矿石袋',(1,7):'制皮袋',(1,11):'材料包',
    (2,0):'单手斧',(2,1):'双手斧',(2,2):'弓',(2,3):'枪械',(2,4):'单手锤',(2,5):'双手锤',
    (2,6):'长柄武器',(2,7):'单手剑',(2,8):'双手剑',(2,9):'战刃',(2,10):'法杖',(2,13):'拳套',
    (2,14):'其它',(2,15):'匕首',(2,16):'投掷武器',(2,17):'长矛',(2,18):'弩',(2,19):'魔杖',(2,20):'鱼竿',
    (4,0):'其它',(4,1):'布甲',(4,2):'皮甲',(4,3):'锁甲',(4,4):'板甲',(4,5):'装饰品',
    (4,6):'盾牌',(4,7):'圣契',(4,8):'神像',(4,9):'图腾',
    (5,0):'材料',(6,2):'箭',(6,3):'子弹',
    (7,0):'商品',(7,1):'零件',(7,2):'爆炸物',(7,5):'布料',(7,6):'皮革',(7,7):'金属和矿石',
    (7,8):'肉类',(7,9):'草药',(7,10):'元素',(7,11):'其它',(7,12):'附魔',
    (9,0):'书籍',(9,1):'制皮',(9,2):'裁缝',(9,3):'工程学',(9,4):'锻造',(9,5):'烹饪',
    (9,6):'炼金术',(9,7):'急救',(9,8):'附魔',(9,9):'钓鱼',
    (11,2):'箭袋',(11,3):'弹药袋',(12,0):'任务',(13,0):'钥匙',(13,1):'开锁工具',
    (15,0):'垃圾',(15,1):'材料',(15,2):'宠物',(15,3):'节日',(15,4):'其它',(15,5):'坐骑',
}


def connect():
    return sqlite3.connect(HISTORY, timeout=20)


def initialize():
    HISTORY.parent.mkdir(exist_ok=True)
    with closing(connect()) as db, db:
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS ah_pages (
                market TEXT, version TEXT, cursor TEXT, page BLOB NOT NULL,
                PRIMARY KEY(market,version,cursor)
            ) WITHOUT ROWID;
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
            CREATE TABLE IF NOT EXISTS prefs (
                key TEXT PRIMARY KEY, value TEXT NOT NULL, rev INTEGER NOT NULL, updated INTEGER NOT NULL
            ) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS history_time ON history (market, ts);
        """)


def game_catalog(path=None):
    path = path or DB
    if not path.is_file():
        raise FileNotFoundError('缺少 wow_full_database.db，请先运行 build_db.py')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('pragma trusted_schema=off')
        origin = dict(db.execute('select * from origin').fetchone()) if db.execute(
            "select 1 from sqlite_master where type='table' and name='origin'").fetchone() else {}
        if origin.get('product', 'wowf') != 'wowf':
            raise ValueError('数据库客户端分支不是 wowf')
        items = {r['item_id']: dict(r) for r in db.execute(
            """select item_id,name,quality,class_id,subclass_id,inventory_type,
            item_level,required_level,sell_price_copper,buy_price_copper,
            max_stack,bonding,item_delay_ms,description
            from items where lower(source) not like '%sample%'""")}
        spells = {r['spell_id']:dict(r) for r in db.execute(
            """select spell_id,name,profession_id,crafted_item_id,crafted_qty_min,reagents_json
            from spells where crafted_item_id>0 and reagents_json!='[]' and lower(source) not like '%sample%'""")}
    if not items or not spells:
        raise ValueError('静态库缺少实测物品或配方，已排除样例数据')
    for iid in no_vendor_ids(path) & items.keys():
        items[iid]['sell_price_copper'] = 0
    return items, spells, origin


def blocks(text):
    # Read only the data literals. Do not load or execute third-party Lua.
    yield from re.finditer(r'^([ ]{6})\[(\d+)\] = \{\n(.*?)^\1\},', text, re.M | re.S)


def essence_conversions(items):
    """Read bidirectional essence conversion rules from DungeonsForeverProf/Data/Systems.lua."""
    file = PROF/'Systems.lua'
    if not file.is_file():
        return []
    sec = file.read_text(encoding='utf-8-sig').partition('    essences = {')[2].partition('\n    },')[0]
    out = []
    for match in re.finditer(r'\[(\d+)\]\s*=\s*\{([^\n}]+)\}', sec):
        body = match[2]
        nums = {k:int(v) for k,v in re.findall(r'(\w+)\s*=\s*(\d+)', body)}
        inp, out_id = nums.get('inputItemID'), nums.get('outputItemID')
        in_q, out_q = nums.get('inputCount', 0), nums.get('outputCount', 0)
        prof_m = re.search(r'profession\s*=\s*"([^"]+)"', body)
        prof = PROF_SLUGS.get(prof_m[1]) if prof_m else None
        if not (prof and inp == int(match[1]) and out_id and inp != out_id and in_q > 0 and out_q > 0):
            continue
        if inp not in items or out_id not in items:
            continue
        label = f'{in_q}合{out_q}' if in_q > out_q else f'{in_q}拆{out_q}'
        title = items[out_id].get('name') or f'物品 #{out_id}'
        out.append(dict(spell=-inp, prof=prof, skill=0, yieldMin=out_q, cd=0, cdGroup='',
                        output=out_id, mats=[(inp, in_q)], title=f'精华{label}：{title}', convert=label))
    return out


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
    for rec in essence_conversions(items):
        recipes.setdefault(rec['spell'], rec)
    casts = build_db.spell_cast_seconds()
    for sid, recipe in recipes.items():
        if sid in casts:
            recipe['castSec'] = casts[sid]
    file = PROF/'Sources.lua'
    if file.exists():
        offers = file.read_text(encoding='utf-8-sig').partition('    vendorOffers = {')[2].partition('\n    },')[0]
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
    if len(parts)!=4 or parts[0] not in ('5', 'qd'):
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
        hist_meds = defaultdict(list)
        if times:
            for i,ts,low,med in db.execute('select item,ts,low,median from history where market=? and ts>=? and ts<? and low>0 order by ts desc',
                                           (key,min(times),stamp)):
                history[i].append([ts,low])
                if med and med>0:
                    hist_meds[i].append(med)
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
        # Resolve at read time so archived snapshots also respect the current game rules.
        r['sellSource'] = '游戏缓存' if r['sell'] not in (None, '') else ('wowdb' if ref else '未知')
        r['sell'] = sell_price(i, r['sell'], ref.get('sell_price_copper'))
        if i in no_vendor_ids():
            r['noVendorValue'] = True
            r['sellSource'] = '物品属性'
        r['maxStack'] = max(1, int(ref.get('max_stack') or 1))
        r['history'] = history[i]
        r['histMeds'] = hist_meds[i]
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


def _validate_pref(key, value):
    if not isinstance(key, str) or (key not in PREF_KEYS and not LVL_PROG_RE.fullmatch(key)):
        raise ValueError('不支持的设置项')
    if key == 'stars':
        if not isinstance(value, list) or len(value) > 5000 or not all(type(x) is int and 0 < x < 2**32 for x in value):
            raise ValueError('关注清单格式无效')
    elif key == 'trades':
        if not isinstance(value, list) or len(value) > 20000 or not all(isinstance(x, dict) for x in value):
            raise ValueError('交易记录格式无效')
    elif key in ('gearPlans', 'talentPlans'):
        if not isinstance(value, list) or len(value) > 200 or not all(isinstance(x, dict) for x in value):
            raise ValueError('自定义方案格式无效')
    elif key == 'charProfiles':
        if not isinstance(value, list) or len(value) > 40 or not all(isinstance(x, dict) for x in value):
            raise ValueError('角色档案格式无效')
    elif not isinstance(value, dict):
        raise ValueError('设置值必须为对象')
    return json.dumps(value, ensure_ascii=False, separators=(',',':'), allow_nan=False)


def prefs_rev():
    with closing(connect()) as db:
        return db.execute('SELECT coalesce(max(rev),0) FROM prefs').fetchone()[0]


def get_prefs():
    with closing(connect()) as db:
        rows = db.execute('SELECT key, value, rev FROM prefs').fetchall()
    return dict(items={k:json.loads(v) for k,v,_ in rows}, rev=max((r for _,_,r in rows), default=0))


def save_prefs(items, mode='set'):
    if mode not in ('set','seed','replace') or not isinstance(items, dict) or len(items) > 500:
        raise ValueError('设置参数无效')
    encoded = [(k, _validate_pref(k, v)) for k, v in items.items()]
    now = int(time.time() * 1000)
    with closing(sqlite3.connect(HISTORY, timeout=20, isolation_level=None)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            cur = db.execute('SELECT coalesce(max(rev),0) FROM prefs').fetchone()[0]
            if mode == 'replace':
                rev = cur + 1 if encoded else 0
                db.execute('DELETE FROM prefs')
                db.executemany('INSERT INTO prefs(key,value,rev,updated) VALUES(?,?,?,?)',
                               ((k, v, rev, now) for k, v in encoded))
                db.execute('COMMIT')
                return rev
            if not encoded:
                db.execute('COMMIT')
                return cur
            rev = cur + 1
            sql = ('INSERT OR IGNORE INTO prefs(key,value,rev,updated) VALUES(?,?,?,?)' if mode == 'seed'
                   else 'INSERT INTO prefs(key,value,rev,updated) VALUES(?,?,?,?) '
                        'ON CONFLICT(key) DO UPDATE SET value=excluded.value, rev=excluded.rev, updated=excluded.updated')
            changed = db.executemany(sql, ((k, v, rev, now) for k, v in encoded)).rowcount
            db.execute('COMMIT')
            return rev if changed else cur
        except Exception:
            db.execute('ROLLBACK')
            raise
