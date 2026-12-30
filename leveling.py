"""Live-price-aware profession leveling planner using DungeonsForeverProf & local DB.
Reads only static Lua data literals (never executes Lua). Monetary values use copper."""
from collections import defaultdict, namedtuple
from contextlib import closing
from math import ceil, floor
from functools import lru_cache
import json
import re
import sqlite3

import build_db
import engine
from item_prices import no_vendor_ids, sell_price
from paths import BASE, DB, PROF

CAP = 300
CAPITAL_IDS = {1497, 1519, 1537, 1637, 1638, 1657}

PROF_META = [
    ('alchemy', '炼金术', 'craft', 171, 'alchemy.lua'),
    ('blacksmithing', '锻造', 'craft', 164, 'blacksmithing.lua'),
    ('enchanting', '附魔', 'craft', 333, 'enchanting.lua'),
    ('engineering', '工程学', 'craft', 202, 'engineering.lua'),
    ('leatherworking', '制皮', 'craft', 165, 'leatherworking.lua'),
    ('tailoring', '裁缝', 'craft', 197, 'tailoring.lua'),
    ('mining', '采矿', 'both', 186, 'mining.lua'),
    ('herbalism', '草药学', 'gather', 182, None),
    ('skinning', '剥皮', 'gather', 393, None),
    ('cooking', '烹饪', 'aux', 185, 'cooking.lua'),
    ('first-aid', '急救', 'aux', 129, 'first-aid.lua'),
    ('fishing', '钓鱼', 'gather', 356, None),
    ('poisons', '毒药', 'aux', 40, 'poisons.lua'),
]
PROF_BY_SLUG = {p[0]: p for p in PROF_META}
RODS = [
    (1, 'runed_copper_rod', 7421, 6218, 1),
    (2, 'runed_silver_rod', 7795, 6339, 100),
    (3, 'runed_golden_rod', 13628, 11130, 150),
    (4, 'runed_truesilver_rod', 13702, 11145, 200),
    (5, 'runed_arcanite_rod', 20051, 16207, 290),
]
ROD_TIER = {r[1]: r[0] for r in RODS}
TOOL_ITEM_BY_KEY = {
    'blacksmith_hammer': 5956, 'arclight_spanner': 6219,
    'gyromatic_micro_adjustor': 10498, 'philosophers_stone': 9149,
    'mining_pick': 2901, 'skinning_knife': 7005,
    'runed_copper_rod': 6218, 'runed_silver_rod': 6339,
    'runed_golden_rod': 11130, 'runed_truesilver_rod': 11145,
    'runed_arcanite_rod': 16207,
}
EXOTIC_STATIONS = {'black_anvil', 'black_forge', 'arcane_forge', 'molten_foundry',
                   'moonwell', 'icebellow_anvil', 'alchemy_lab'}
RANK_ZH = {'apprentice': '学徒', 'journeyman': '技工', 'expert': '专家', 'artisan': '大师'}
STANDING_ZH = {4: '中立', 5: '友善', 6: '尊敬', 7: '崇敬', 8: '崇拜'}

_TOK = re.compile(
    r'\s*(?:--[^\n]*\s*)*'
    r'(?:(\{|\}|\[|\]|=|,)|("(?:\\.|[^"\\])*")|(-?\d+(?:\.\d+)?)|([A-Za-z_]\w*))'
)
_ESC = {'n': '\n', 'r': '\r', 't': '\t', '\\': '\\', '"': '"', "'": "'"}
_EMPTY = {}


def _unesc(s):
    if '\\' not in s:
        return s[1:-1]
    return re.sub(r'\\(.)', lambda m: _ESC.get(m[1], m[1]), s[1:-1])


def parse_lua(text, pos=0):
    """Iterative safe parser for a single Lua literal expression starting near `pos`."""
    m = _TOK.match(text, pos)
    if not m or not m.group(0).strip():
        raise ValueError('empty lua')
    p, s, num, ident = m.group(1), m.group(2), m.group(3), m.group(4)
    if s is not None:
        return _unesc(s), m.end()
    if num is not None:
        return (float(num) if '.' in num else int(num)), m.end()
    if ident is not None:
        if ident == 'true':
            return True, m.end()
        if ident == 'false':
            return False, m.end()
        if ident == 'nil':
            return None, m.end()
        if ident == '_E':
            return {}, m.end()
        return ident, m.end()
    if p != '{':
        raise ValueError(f'unexpected token {p}')
    # Stack frames: [dict_out, list_out, is_dict, pending_key, expect_val]
    stack = [[{}, [], False, None, False]]
    pos = m.end()
    while stack:
        frame = stack[-1]
        m = _TOK.match(text, pos)
        if not m or not m.group(0).strip():
            raise ValueError('unclosed lua table')
        p, s, num, ident = m.group(1), m.group(2), m.group(3), m.group(4)
        pos = m.end()
        if p == '}':
            d, lst, is_d, _, _ = stack.pop()
            val = d if is_d or not lst else lst
            if not stack:
                return val, pos
            _put(stack[-1], val)
            continue
        if p == ',':
            continue
        if p == '[':
            k, pos = parse_lua(text, pos)
            m2 = _TOK.match(text, pos)
            if not m2 or m2.group(1) != ']':
                raise ValueError('expected ]')
            m3 = _TOK.match(text, m2.end())
            if not m3 or m3.group(1) != '=':
                raise ValueError('expected =')
            frame[2] = True
            frame[3] = k
            frame[4] = True
            pos = m3.end()
            continue
        if ident is not None and not frame[4]:
            m2 = _TOK.match(text, pos)
            if m2 and m2.group(1) == '=':
                frame[2] = True
                frame[3] = ident
                frame[4] = True
                pos = m2.end()
                continue
        if p == '{':
            stack.append([{}, [], False, None, False])
            continue
        if s is not None:
            val = _unesc(s)
        elif num is not None:
            val = float(num) if '.' in num else int(num)
        elif ident == 'true':
            val = True
        elif ident == 'false':
            val = False
        elif ident == 'nil':
            val = None
        elif ident == '_E':
            val = {}
        else:
            val = ident
        _put(frame, val)
    raise ValueError('unterminated lua table')


def _put(frame, val):
    d, lst, is_d, key, exp = frame
    if exp:
        if lst:
            for idx, v in enumerate(lst, 1):
                d[idx] = v
            lst.clear()
        d[key] = val
        frame[3] = None
        frame[4] = False
    elif is_d:
        d[len(d) + 1] = val
    else:
        lst.append(val)


def _extract_section(text, marker):
    _, sep, rest = text.partition(marker)
    if not sep:
        return {}
    if marker.endswith('{'):
        return parse_lua('{' + rest, 0)[0]
    idx = rest.find('{')
    if idx < 0:
        return {}
    return parse_lua(rest, idx)[0]


def _as_list(x):
    if isinstance(x, list):
        return x
    if isinstance(x, dict):
        return [x[k] for k in sorted(x) if isinstance(k, int)]
    return []


def _as_dict(x):
    return x if isinstance(x, dict) else {}


def _item_sell(iid, row, meta, db):
    price = row.get('sell')
    # Missing dynamic equipment prices in the raw DB are also stored as zero.
    # Only a zero from the game cache is an explicit quote.
    if row.get('sellSource') in ('wowdb', '未知') and not price:
        price = None
    return sell_price(iid, price, meta.get('sellPriceCopper'), db.get('sell_price_copper'))


def _icon_id(v):
    if isinstance(v, int) and not isinstance(v, bool) and v > 0:
        return v
    if isinstance(v, str) and v.isdigit():
        return int(v)
    return 0


class Catalog:
    """Lazy-loaded static leveling metadata from DungeonsForeverProf & local DB."""

    def __init__(self, db_items=None):
        self.db_items = db_items or {}
        self.db_spells = {}
        self.available = PROF.is_dir()
        self.loc = defaultdict(dict)
        self.recipes_by_prof = defaultdict(list)
        self.recipes_by_spell = {}
        self.learning = {}
        self.vendor_offers = {}
        self.drops = {}
        self.extra_sources = {}
        self.recipes_by_output = defaultdict(list)
        self.spell_by_teaching_item = {}
        self.recipe_items_by_name = {}
        self.npcs = {}
        self.items_meta = {}
        self.zones = {}
        self.quests = {}
        self.factions = {}
        self.ranks = {}
        self.specs = {}
        self.tools = {}
        self.guides = {}
        self.gathering = {}
        self.fishing = {}
        if self.available:
            self._load()

    def _load(self):
        if DB.is_file():
            with closing(sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True)) as db:
                for sid, nm in db.execute('SELECT spell_id, name FROM spells'):
                    if nm:
                        self.db_spells[int(sid)] = nm
        zh = PROF / 'Locales' / 'zhCN.lua'
        if zh.is_file():
            txt = zh.read_text(encoding='utf-8-sig')
            for sec in ('item', 'spell', 'spell_effect', 'npc', 'npc_tag', 'zone', 'quest', 'faction',
                        'station', 'profession', 'rank', 'cond', 'currency', 'object'):
                self.loc[sec] = _as_dict(_extract_section(txt, f'\n  {sec} = {{'))
        ent = PROF / 'Entities.lua'
        if ent.is_file():
            txt = ent.read_text(encoding='utf-8-sig')
            self.npcs = _as_dict(_extract_section(txt, '    npcs = {'))
            self.items_meta = _as_dict(_extract_section(txt, '    items = {'))
            self.zones = _as_dict(_extract_section(txt, '    zones = {'))
            self.quests = _as_dict(_extract_section(txt, '    quests = {'))
            self.factions = _as_dict(_extract_section(txt, '    factions = {'))
        src = PROF / 'Sources.lua'
        if src.is_file():
            txt = src.read_text(encoding='utf-8-sig')
            self.learning = _as_dict(_extract_section(txt, '    learningRoutes = {'))
            self.vendor_offers = _as_dict(_extract_section(txt, '    vendorOffers = {'))
            self.drops = _as_dict(_extract_section(txt, '    drops = {'))
            self.extra_sources = _as_dict(_extract_section(txt, '    extraSources = {'))
        sysf = PROF / 'Systems.lua'
        if sysf.is_file():
            txt = sysf.read_text(encoding='utf-8-sig')
            self.ranks = _as_dict(_extract_section(txt, '    ranks = {'))
            self.specs = _as_dict(_extract_section(txt, '    specializations = {'))
            self.tools = _as_dict(_extract_section(txt, '    tools = {'))
        gf = PROF / 'Guides.lua'
        if gf.is_file():
            txt = gf.read_text(encoding='utf-8-sig')
            self.guides = _as_dict(_extract_section(txt, '    levelingGuides = {'))
            self.gathering = _as_dict(_extract_section(txt, '    gatheringGuides = {'))
            self.fishing = _as_dict(_extract_section(txt, '    fishingGuides = {'))
        casts = build_db.spell_cast_seconds()
        for slug, prof, _, _, fname in PROF_META:
            if not fname:
                continue
            path = PROF / 'Recipes' / fname
            if not path.is_file():
                continue
            raw = _as_dict(_extract_section(path.read_text(encoding='utf-8-sig'), '    recipes = {'))
            if not raw:
                txt = path.read_text(encoding='utf-8-sig')
                idx = txt.find('return {')
                if idx >= 0:
                    top = _as_dict(parse_lua(txt, idx + 7)[0])
                    raw = _as_dict(top.get('recipes') or top)
            for sid, rec in raw.items():
                if not isinstance(sid, int) or not isinstance(rec, dict):
                    continue
                if rec.get('availability') != 'live':
                    continue
                if rec.get('outputKind') not in ('item', 'enchant'):
                    continue
                if 'yellow' not in rec or 'grey' not in rec:
                    continue
                mats = [(int(r['itemID']), int(r['count']))
                        for r in _as_list(rec.get('reagents'))
                        if r.get('itemID') and r.get('count', 0) > 0]
                if not mats:
                    continue
                tools = [str(t) for t in _as_list(rec.get('requiredTools'))]
                rod_req = max((ROD_TIER.get(t, 0) for t in tools), default=0)
                item = dict(
                    spell=sid, slug=slug, trainingCost=_training_cost({}, rec),
                    prof=prof, castSec=casts.get(sid),
                    name=self.spell_name(sid),
                    kind=rec['outputKind'],
                    output=int(rec.get('outputItemID') or 0),
                    yieldMin=max(1, int(rec.get('outputCountMin') or 1)),
                    learnedAt=int(rec.get('learnedAt') or 1),
                    orange=int(rec.get('orange') or rec.get('learnedAt') or 1),
                    yellow=int(rec['yellow']),
                    green=int(rec.get('green') or rec['yellow']),
                    grey=int(rec['grey']),
                    cd=int(rec.get('cooldownSeconds') or 0),
                    mats=mats,
                    tools=tools,
                    rodReq=rod_req,
                    station=str(rec.get('stationKey') or ''),
                    spec=int(rec.get('requiredAbilityID') or 0),
                    enchantSlot=str(rec.get('enchantSlot') or ''),
                    isNew=bool(rec.get('isNew')),
                )
                self.recipes_by_prof[slug].append(item)
                self.recipes_by_spell[sid] = item
                if item['output']:
                    self.recipes_by_output[item['output']].append(item)
            self.recipes_by_prof[slug].sort(key=lambda r: (r['learnedAt'], r['yellow'], r['spell']))
        for iid, meta in self.db_items.items():
            if meta.get('class_id') == 9 and meta.get('name'):
                self.recipe_items_by_name.setdefault(meta['name'], int(iid))
        for sid, ent in self.learning.items():
            if not isinstance(sid, int) or not isinstance(ent, dict):
                continue
            for rt in _as_list(ent.get('routes')):
                if isinstance(rt, dict) and rt.get('kind') == 'item' and rt.get('teachingItemID'):
                    self.spell_by_teaching_item.setdefault(int(rt['teachingItemID']), sid)

    def item_name(self, iid, book=None):
        v = self.loc['item'].get(iid)
        if v:
            return v
        if iid in self.db_items and self.db_items[iid].get('name'):
            return self.db_items[iid]['name']
        if book and iid in book and book[iid].get('name'):
            return book[iid]['name']
        return f'物品 #{iid}'

    def item_icon(self, iid, book=None):
        if book and iid in book and book[iid].get('icon'):
            ic = _icon_id(book[iid]['icon'])
            if ic:
                return ic
        return _icon_id(_as_dict(self.items_meta.get(iid)).get('icon'))

    def item_quality(self, iid, book=None):
        if book and iid in book and book[iid].get('quality') is not None:
            return book[iid]['quality']
        meta = _as_dict(self.items_meta.get(iid))
        if meta.get('quality') is not None:
            return int(meta['quality'])
        return int(self.db_items.get(iid, {}).get('quality') or 1)

    def item_sell(self, iid, book=None):
        meta = _as_dict(self.items_meta.get(iid))
        return _item_sell(iid, (book or {}).get(iid, {}), meta, self.db_items.get(iid, {}))

    def spell_name(self, sid):
        v = self.loc['spell'].get(sid)
        if v:
            return v if isinstance(v, str) else v.get('name', f'法术 #{sid}')
        return self.db_spells.get(sid) or f'法术 #{sid}'

    def npc_info(self, nid):
        raw = _as_dict(self.npcs.get(nid))
        name = self.loc['npc'].get(nid) or f'NPC #{nid}'
        tag = self.loc['npc_tag'].get(nid) or ''
        fac = raw.get('faction') or 'N'
        spawns = _as_list(raw.get('spawns'))
        best = spawns[0] if spawns else {}
        for sp in spawns:
            z = _as_dict(self.zones.get(sp.get('areaID')))
            if z.get('isCapital'):
                best = sp
                break
        aid = best.get('areaID')
        if aid is None:
            aids = _as_list(raw.get('areaIDs'))
            if aids:
                aid = aids[0]
        zmeta = _as_dict(self.zones.get(aid))
        zname = self.loc['zone'].get(aid) or ''
        coord = f"{best['x']},{best['y']}" if best.get('x') is not None and best.get('y') is not None else ''
        return dict(id=nid, name=name, tag=tag, faction=fac, zone=zname, coord=coord,
                    capital=bool(zmeta.get('isCapital') or aid in CAPITAL_IDS))

    def station_name(self, key):
        return self.loc['station'].get(key) or key

    def pick_npcs(self, entries, faction, limit=3):
        out = []
        seen = set()
        for e in entries:
            nid = int(e['npcID']) if isinstance(e, dict) else int(e)
            if nid in seen:
                continue
            conds = _as_list(e.get('conditions')) if isinstance(e, dict) else []
            if any(c.get('kind') == 'faction' and c.get('side') not in (faction, 'N', None) for c in conds):
                continue
            info = self.npc_info(nid)
            if info['faction'] not in (faction, 'N', 'Neutral', ''):
                continue
            seen.add(nid)
            out.append(info)
        out.sort(key=lambda x: (not x['capital'], x['faction'] != faction, x['id']))
        return out[:limit]


def skill_up_prob(rec, skill, overtime=0):
    if skill < rec['learnedAt'] or skill >= rec['grey']:
        return 0.0
    y = rec['yellow']
    if skill <= y:
        return 1.0
    span = rec['grey'] - y
    if span <= 0:
        return 0.0
    base = (rec['grey'] - skill) / span
    if overtime > 0:
        base *= 1.0 + 0.04 * min(5, overtime)
    return min(1.0, base)


def diff_color(rec, skill):
    if skill >= rec['grey']:
        return 'grey'
    if skill >= rec['green']:
        return 'green'
    if skill >= rec['yellow']:
        return 'yellow'
    return 'orange'


def segment_crafts(rec, start, end, overtime=0, conf=0.90):
    """Exact expected, median, and `conf`-quantile craft counts via IIR geometric convolution."""
    pts = max(0, end - start)
    if pts == 0:
        return 0.0, 0, 0, 0
    mean = 0.0
    probs = []
    for s in range(start, end):
        p = skill_up_prob(rec, s, overtime)
        if p <= 0:
            return float('inf'), 0, 0, 0
        mean += 1.0 / p
        if p < 1.0 - 1e-12:
            probs.append(p)
    if not probs:
        return float(pts), pts, pts, pts
    var = sum((1.0 - p) / (p * p) for p in probs)
    extra_mean = mean - pts
    cap = min(4000, max(16, int(ceil(extra_mean + 5.0 * (var ** 0.5) + 12))))
    dist = [0.0] * (cap + 1)
    dist[0] = 1.0
    for p in probs:
        q = 1.0 - p
        acc = 0.0
        for k in range(cap + 1):
            acc = acc * q + dist[k]
            dist[k] = acc * p
    cdf = 0.0
    p50 = cap
    q_hi = cap
    got50 = False
    for k, v in enumerate(dist):
        cdf += v
        if not got50 and cdf >= 0.5:
            p50 = k
            got50 = True
        if cdf >= conf:
            q_hi = k
            break
    return mean, int(ceil(mean - 1e-9)), pts + p50, pts + q_hi


def _conds_ok(conds, faction, allow_rogue=False):
    for c in _as_list(conds):
        k = c.get('kind')
        if k == 'faction' and c.get('side') not in (faction, 'N', None):
            return False
        if k == 'class':
            cids = _as_list(c.get('classIDs'))
            if not (allow_rogue and 4 in cids):
                return False
    return True


def vendor_offer_for(cat, iid, faction, market_offers=None, allow_rogue=False,
                     allow_unverified=False, allow_limited=False):
    """Return conservative (bundle, price, limited, verified, npc_list) or None."""
    mo = market_offers.get(iid) if market_offers else None
    entry = _as_dict(cat.vendor_offers.get(iid))
    unlim, lim = [], []
    for o in _as_list(entry.get('offers')):
        if not isinstance(o, dict) or not o.get('priceCopper'):
            continue
        if not _conds_ok(o.get('conditions'), faction, allow_rogue=allow_rogue):
            continue
        ver = bool(o.get('priceVerified'))
        if not ver and not allow_unverified:
            continue
        nid = o.get('npcID')
        if nid:
            info = cat.npc_info(int(nid))
            if info['faction'] not in (faction, 'N', 'Neutral', ''):
                continue
        else:
            info = None
        is_lim = int(o.get('maxStock', -1)) != -1
        row = (int(o.get('bundleSize') or 1), int(o['priceCopper']), ver, info)
        (lim if is_lim else unlim).append(row)
    if mo and not unlim:
        return (mo[0], mo[1], False, True, [])
    pool = unlim if unlim else (lim if allow_limited else [])
    if not pool:
        return None
    base = int(_as_dict(cat.items_meta.get(iid)).get('buyPriceCopper')
               or cat.db_items.get(iid, {}).get('buy_price_copper') or 0)
    # Prefer verified unlimited offers; take conservative highest unit price within chosen tier.
    if unlim and any(r[2] for r in unlim):
        pool = [r for r in unlim if r[2]]
    pack, price, ver, _ = max(pool, key=lambda r: (r[1] / r[0], -r[0]))
    if pack == 1 and base > 0:
        price = max(price, base)
    if mo and mo[0] == pack:
        price = max(price, mo[1])
    npcs = []
    seen = set()
    for _, _, _, info in pool:
        if info and info['id'] not in seen:
            seen.add(info['id'])
            npcs.append(info)
    npcs.sort(key=lambda x: (not x['capital'], x['faction'] != faction, x['id']))
    return (pack, price, not bool(unlim), ver, npcs[:3])


def _drop_hint(cat, iid):
    rows = _as_list(cat.drops.get(iid))
    if not rows:
        return ''
    top = sorted(rows, key=lambda r: -(r.get('dropRatePct') or 0))[:2]
    parts = []
    for r in top:
        nm = cat.loc['npc'].get(r.get('npcID')) or f"NPC #{r.get('npcID')}"
        zn = cat.loc['zone'].get(r.get('areaID')) or ''
        pct = r.get('dropRatePct') or 0
        parts.append(f"{nm}" + (f"({zn})" if zn else '') + f" {pct:.1f}%")
    return ' / '.join(parts)


def learn_info(cat, rec, faction, book):
    """Classify how a recipe is learned and its minimum obtainable copper cost.
    tier: 'free' | 'trainer' | 'vendor' | 'ah' | 'limited' | 'rep' | 'quest' | 'drop' | 'other'."""
    sid = rec['spell']
    entry = _as_dict(cat.learning.get(sid))
    routes = _as_list(entry.get('routes'))
    best = None
    order = {'free': 0, 'trainer': 1, 'vendor': 2, 'ah': 3, 'limited': 4, 'quest': 5, 'rep': 6, 'drop': 7, 'other': 8}

    def pick(cand):
        nonlocal best
        if best is None or (order[cand['tier']], cand['cost']) < (order[best['tier']], best['cost']):
            best = cand

    for rt in routes:
        if not isinstance(rt, dict):
            continue
        k = rt.get('kind')
        conds = _as_list(rt.get('conditions'))
        if any(c.get('kind') == 'faction' and c.get('side') not in (faction, 'N', None) for c in conds):
            continue
        if k == 'autoGrant':
            pick(dict(tier='free', label='自动学会', cost=0, itemId=0, npcs=[], detail=''))
        elif k == 'trainer':
            npcs = cat.pick_npcs(_as_list(rt.get('trainers')), faction, limit=2)
            pick(dict(tier='trainer', label='训练师学习', cost=0, itemId=0, npcs=npcs, detail=''))
        elif k == 'quest':
            qids = [int(q) for q in _as_list(rt.get('questIDs'))]
            qname = cat.loc['quest'].get(qids[0]) if qids else ''
            qname = qname if isinstance(qname, str) else (_as_dict(qname).get('name') or (f'任务 #{qids[0]}' if qids else '任务'))
            pick(dict(tier='quest', label='任务获取', cost=0, itemId=0, npcs=[], detail=qname))
        elif k == 'item' and rt.get('teachingItemID'):
            tid = int(rt['teachingItemID'])
            tname = cat.item_name(tid, book)
            rep_c = next((c for c in conds if c.get('kind') == 'reputation'), None)
            if rep_c:
                fname = cat.loc['faction'].get(rep_c.get('factionID')) or f"声望 #{rep_c.get('factionID')}"
                st = STANDING_ZH.get(int(rep_c.get('minStanding') or 6), '')
                pick(dict(tier='rep', label='声望图纸', cost=0, itemId=tid, itemName=tname,
                          npcs=[], detail=f'{fname} · {st}'))
                continue
            vo = vendor_offer_for(cat, tid, faction, allow_unverified=True, allow_limited=True)
            ah_r = book.get(tid) if book else None
            ah_p = int(ah_r['low']) if (ah_r and ah_r.get('levels')) else None
            if vo and not vo[2]:
                v_cost = vo[1]
                if ah_p is not None and ah_p < v_cost:
                    pick(dict(tier='ah', label='拍卖行买图纸', cost=ah_p, itemId=tid, itemName=tname,
                              npcs=vo[4], detail=f'NPC价 {v_cost} 铜'))
                else:
                    pick(dict(tier='vendor', label='NPC 买图纸', cost=v_cost, itemId=tid, itemName=tname,
                              npcs=vo[4], detail='不限量' + ('' if vo[3] else '·参考价')))
            elif ah_p is not None:
                det = '限量 NPC 亦可购' if (vo and vo[2]) else ''
                pick(dict(tier='ah', label='拍卖行买图纸', cost=ah_p, itemId=tid, itemName=tname,
                          npcs=(vo[4] if vo else []), detail=det))
            elif vo and vo[2]:
                pick(dict(tier='limited', label='限量 NPC 图纸', cost=vo[1], itemId=tid, itemName=tname,
                          npcs=vo[4], detail='拍卖行暂无'))
            else:
                hint = _drop_hint(cat, tid)
                pick(dict(tier='drop', label='掉落/未知图纸', cost=0, itemId=tid, itemName=tname,
                          npcs=[], detail=hint or '拍卖行暂无'))
    if best is None:
        return dict(tier='other', label='其他来源', cost=0, itemId=0, npcs=[], detail='')
    return best


EXTRA_SOURCE_ZH = {
    'contained_in_item': '开启物品',
    'contained_in_object': '开启宝箱/物体',
    'fished': '钓鱼',
    'pickpocketed': '偷窃',
    'gathered': '采集',
    'mined': '采矿',
    'skinned': '剥皮',
}
RECIPE_PREFIXES = ('配方：', '图样：', '设计图：', '结构图：', '公式：', '食谱：', '手册：')


def faction_from_key(key):
    parts = str(key or '').split('/')
    if 'Alliance' in parts:
        return 'A'
    if 'Horde' in parts:
        return 'H'
    return 'N'


def _fmt_copper(c):
    c = int(round(c))
    sign = '−' if c < 0 else ''
    a = abs(c)
    g, rem = divmod(a, 10000)
    s, cp = divmod(rem, 100)
    parts = []
    if g:
        parts.append(f'{g}金')
    if s:
        parts.append(f'{s}银')
    if cp or not parts:
        parts.append(f'{cp}铜')
    return sign + ''.join(parts)


def _rep_text(cat, conds):
    for c in _as_list(conds):
        if isinstance(c, dict) and c.get('kind') == 'reputation':
            fid = c.get('factionID')
            fname = cat.loc['faction'].get(fid) or f'声望 #{fid}'
            st = STANDING_ZH.get(int(c.get('minStanding') or 6), '')
            return f'{fname} · {st}' if st else fname
    return ''


def _quest_info(cat, qid, faction):
    raw = _as_dict(cat.quests.get(qid))
    qfac = raw.get('faction') or 'N'
    if faction in ('A', 'H') and qfac in ('A', 'H') and qfac != faction:
        return None
    qname = cat.loc['quest'].get(qid)
    if isinstance(qname, dict):
        qname = qname.get('name')
    qname = qname or f'任务 #{qid}'
    zname = cat.loc['zone'].get(raw.get('areaID')) or ''
    npc = None
    for nid in _as_list(raw.get('startNpcIDs')):
        info = cat.npc_info(int(nid))
        if info['faction'] in (faction, 'N', 'Neutral', ''):
            npc = info
            break
    return dict(
        id=int(qid), name=qname, zone=zname or (npc['zone'] if npc else ''),
        minLevel=int(raw.get('minLevel') or 0),
        npc=npc['name'] if npc else '', coord=npc['coord'] if npc else '',
    )


def _vendor_offers_detail(cat, tid, faction, book, route_rep=''):
    vo = _as_dict(cat.vendor_offers.get(tid))
    usable = []
    opp_count = 0
    seen = set()
    for o in _as_list(vo.get('offers')):
        if not isinstance(o, dict):
            continue
        conds = _as_list(o.get('conditions'))
        if any(c.get('kind') == 'faction' and c.get('side') not in (faction, 'N', None) for c in conds):
            opp_count += 1
            continue
        nid = o.get('npcID')
        info = cat.npc_info(int(nid)) if nid else dict(id=0, name='商人', tag='', faction='N', zone='', coord='', capital=False)
        if faction in ('A', 'H') and info['faction'] in ('A', 'H') and info['faction'] != faction:
            opp_count += 1
            continue
        price = int(o.get('priceCopper') or 0)
        max_stock = int(o.get('maxStock', -1))
        limited = max_stock != -1
        currencies = [
            dict(id=int(c['currencyID']),
                 name=cat.loc['currency'].get(int(c['currencyID'])) or f"货币 #{c['currencyID']}",
                 amount=int(c.get('amount') or 0))
            for c in _as_list(o.get('currencies')) if isinstance(c, dict) and c.get('currencyID')
        ]
        cost_items = [
            dict(id=int(c['itemID']),
                 name=cat.item_name(int(c['itemID']), book),
                 count=int(c.get('count') or 0))
            for c in _as_list(o.get('costItems')) if isinstance(c, dict) and c.get('itemID')
        ]
        rep = _rep_text(cat, conds) or route_rep
        key = (info['id'], price, max_stock, rep, tuple((x['id'], x['amount']) for x in currencies),
               tuple((x['id'], x['count']) for x in cost_items))
        if key in seen:
            continue
        seen.add(key)
        usable.append(dict(
            id=info['id'], name=info['name'], tag=info['tag'], zone=info['zone'],
            coord=info['coord'], faction=info['faction'], capital=info['capital'],
            price=price, maxStock=max_stock, limited=limited,
            currencies=currencies, costItems=cost_items, rep=rep,
        ))

    def _vrank(v):
        is_exch = bool(v['currencies'] or v['costItems'])
        tier = 0 if (v['price'] > 0 and not v['limited'] and not v['rep'] and not is_exch) else (
            1 if (v['price'] > 0 and not v['limited'] and not is_exch) else (
                2 if (v['price'] > 0 and v['limited'] and not is_exch) else 3
            )
        )
        return (tier, not v['capital'], v['price'] or 10**12, v['faction'] != faction, v['id'])

    usable.sort(key=_vrank)
    return usable, opp_count


def exchange_part(amount, name):
    return f'{amount} 个{name}' if amount > 0 else f'{name}（数量待确认）'


def exchange_summary(offers):
    """Collapse identical quotes, but keep each distinct cost tied to its merchant."""
    by_cost = defaultdict(list)
    for merchant, cost in offers:
        if cost and merchant not in by_cost[cost]:
            by_cost[cost].append(merchant)
    if len(by_cost) <= 1:
        return next(iter(by_cost), '')
    return ' / '.join(f'{"、".join(names)} {cost}' for cost, names in by_cost.items())


def _exchange_text(v):
    parts = [exchange_part(c['amount'], c['name']) for c in v.get('currencies', ())]
    parts += [exchange_part(c['count'], c['name']) for c in v.get('costItems', ())]
    if v.get('price', 0) > 0:
        parts.insert(0, _fmt_copper(v['price']))
    return ' + '.join(parts)


TRAINER_SERVICES = BASE / 'trainer_services.json'


@lru_cache(maxsize=1)
def trainer_services():
    if not TRAINER_SERVICES.is_file():
        return {}
    records = json.loads(TRAINER_SERVICES.read_text(encoding='utf-8'))['services']
    return {int(sid): dict(row, npcs={int(k): v for k, v in row['npcs'].items()})
            for sid, row in records.items()}


def _training_cost(route, recipe):
    requirements = _as_dict(recipe.get('learningRequirements'))
    for value in (route.get('trainingCostCopper'), route.get('trainingCost'),
                  requirements.get('trainingCost'), recipe.get('trainingCostCopper'), recipe.get('trainingCost')):
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return None


def recipe_source(cat, spell, faction, book=None, full=False):
    """Resolve how a crafting spell is learned/bought, vendor prices, availability/ease,
    and live AH recipe scroll price. Returns compact summary when full=False, or full detail."""
    if spell is None:
        return None
    spell = int(spell)
    if spell < 0:
        base = dict(kind='free', label='专业自带', ease='直接可用', easy=True, itemId=0, buyCost=0, bind=0)
        if full:
            base.update(easeNote='附魔专业直接右键精华拆分或合并，无需额外配方。',
                        trainers=[], vendors=[], quests=[], drops=[], extras=[], craftedBy=[],
                        specReq='', station='', tools=[])
        return base
    if not cat or not cat.available:
        return None
    rec = cat.recipes_by_spell.get(spell) or {}
    entry = _as_dict(cat.learning.get(spell))
    routes = _as_list(entry.get('routes'))
    has_auto = False
    trainer_raw = []
    training_cost = None
    total_trainers = 0
    quest_ids = []
    item_routes = []
    for rt in routes:
        if not isinstance(rt, dict):
            continue
        conds = _as_list(rt.get('conditions'))
        if any(c.get('kind') == 'faction' and c.get('side') not in (faction, 'N', None) for c in conds):
            continue
        k = rt.get('kind')
        if k == 'autoGrant':
            has_auto = True
        elif k == 'trainer':
            if training_cost is None:
                training_cost = _training_cost(rt, rec)
            trainer_raw.extend(_as_list(rt.get('trainers')))
            total_trainers = max(total_trainers, int(rt.get('totalTrainerCount') or 0))
        elif k == 'quest':
            quest_ids.extend(int(q) for q in _as_list(rt.get('questIDs')))
        elif k == 'item' and rt.get('teachingItemID'):
            item_routes.append((int(rt['teachingItemID']), conds, [int(q) for q in _as_list(rt.get('questIDs'))]))
    if not routes:
        sname = cat.spell_name(spell)
        for pref in RECIPE_PREFIXES:
            tid = cat.recipe_items_by_name.get(pref + sname)
            if tid:
                item_routes.append((tid, [], []))
                break

    trainers = cat.pick_npcs(trainer_raw, faction, limit=5 if full else 1) if trainer_raw else []
    for _, _, qids in item_routes:
        quest_ids.extend(qids)
    quests = []
    seen_q = set()
    for qid in quest_ids:
        if qid in seen_q:
            continue
        seen_q.add(qid)
        qi = _quest_info(cat, qid, faction)
        if qi:
            quests.append(qi)

    # Pick the best teaching item route (usually 1; if several, prefer cheapest/easiest).
    tid = 0
    item_name = ''
    item_quality = 1
    non_ah = False
    base_buy = 0
    route_rep = ''
    vendors = []
    opp_vendors = 0
    ah_price = ah_median = None
    ah_units = ah_lots = 0
    drops = []
    extras = []
    crafted_by = []

    if item_routes:
        tid, item_conds, _ = item_routes[0]
        route_rep = _rep_text(cat, item_conds)
        item_name = cat.item_name(tid, book)
        item_quality = cat.item_quality(tid, book)
        meta = _as_dict(cat.items_meta.get(tid))
        db_row = cat.db_items.get(tid, {})
        non_ah = bool(meta.get('nonAuctionable') or meta.get('bindType') == 1 or db_row.get('bonding') in (1, 4))
        base_buy = int(meta.get('buyPriceCopper') or db_row.get('buy_price_copper') or 0)
        vendors, opp_vendors = _vendor_offers_detail(cat, tid, faction, book, route_rep=route_rep)
        ah_r = book.get(tid) if book else None
        if ah_r and ah_r.get('levels'):
            ah_price = round(ah_r['low'])
            ah_median = round(ah_r['median']) if ah_r.get('median') else None
            ah_units = int(ah_r.get('units') or 0)
            ah_lots = int(ah_r.get('lots') or 0)
        if full or not vendors:
            for dr in sorted(_as_list(cat.drops.get(tid)), key=lambda r: -(r.get('dropRatePct') or 0))[:3]:
                if not isinstance(dr, dict):
                    continue
                nid = dr.get('npcID')
                drops.append(dict(
                    npcId=nid, npc=cat.loc['npc'].get(nid) or f'NPC #{nid}',
                    zone=cat.loc['zone'].get(dr.get('areaID')) or '',
                    rate=round(float(dr.get('dropRatePct') or 0), 2),
                    minLevel=int(dr.get('minLevel') or 0),
                    maxLevel=int(dr.get('maxLevel') or 0),
                ))
            for ex in sorted(_as_list(cat.extra_sources.get(tid)), key=lambda r: -(r.get('dropRatePct') or 0))[:3]:
                if not isinstance(ex, dict):
                    continue
                sk = str(ex.get('sourceKind') or '')
                tt = str(ex.get('targetType') or '')
                tg = ex.get('targetID')
                tname = (cat.item_name(int(tg), book) if tt == 'item' and tg else
                         cat.loc['object'].get(tg) if tt == 'object' else
                         cat.loc['zone'].get(tg) if tt == 'zone' else
                         cat.loc['npc'].get(tg) if tt == 'npc' else '') or (f'#{tg}' if tg else '')
                extras.append(dict(
                    kind=EXTRA_SOURCE_ZH.get(sk, sk or '其他'),
                    name=tname,
                    rate=round(float(ex.get('dropRatePct') or 0), 2),
                ))
            for cr in cat.recipes_by_output.get(tid, ()):
                crafted_by.append(dict(
                    spell=cr['spell'], prof=PROF_BY_SLUG[cr['slug']][1],
                    name=cr['name'], skill=cr['learnedAt'],
                ))

    spec_req = cat.spell_name(rec['spec']) if rec.get('spec') else ''
    station = cat.station_name(rec['station']) if rec.get('station') else ''
    tools = [cat.item_name(TOOL_ITEM_BY_KEY[t], book) if t in TOOL_ITEM_BY_KEY else t for t in (rec.get('tools') or ())]

    gold_unlim_free = [v for v in vendors if v['price'] > 0 and not v['limited'] and not v['rep'] and not v['currencies'] and not v['costItems']]
    gold_unlim_rep = [v for v in vendors if v['price'] > 0 and not v['limited'] and v['rep'] and not v['currencies'] and not v['costItems']]
    gold_lim = [v for v in vendors if v['price'] > 0 and v['limited'] and not v['currencies'] and not v['costItems']]
    exch_v = [v for v in vendors if v['currencies'] or v['costItems']]
    gold_all = gold_unlim_free + gold_unlim_rep + gold_lim

    vendor_price = min(v['price'] for v in gold_all) if gold_all else None
    vendor_price_max = max(v['price'] for v in gold_all) if gold_all else None
    vendor_limited = bool(gold_lim and not gold_unlim_free and not gold_unlim_rep)
    vendor_stock = max(v['maxStock'] for v in gold_lim) if vendor_limited else -1
    rep_req = route_rep or (vendors[0]['rep'] if vendors and all(v['rep'] for v in vendors) else '')
    exch_text = exchange_summary((v['name'], _exchange_text(v)) for v in exch_v)

    # Determine primary classification, ease assessment, and cheapest gold purchase cost.
    buy_cost = None
    ease_note = ''
    if has_auto:
        kind, label, ease, easy, buy_cost = 'free', '自动学会', '直接可用', True, 0
        ease_note = '学习专业后自动学会，免费。'
    elif trainers:
        kind, label, ease, easy = 'trainer', '训练师', '很好学', True
        ease_note = '达到专业技能要求后，向下列训练师学习。'
    elif gold_unlim_free:
        v0 = min(v['price'] for v in gold_unlim_free)
        kind, label, ease, easy = 'vendor', '商店不限量', '很好买', True
        buy_cost = min(v0, ah_price) if ah_price is not None else v0
        if ah_price is not None and ah_price < v0:
            ease_note = f'商人无限量直售（{_fmt_copper(v0)}），当前拍卖行更便宜（{_fmt_copper(ah_price)}，省 {_fmt_copper(v0 - ah_price)}）。'
        elif ah_price is not None and ah_price > v0:
            ease_note = f'商人无限量直售（{_fmt_copper(v0)}），随时可买；比拍卖行便宜 {_fmt_copper(ah_price - v0)}，建议直接找商人买。'
        else:
            ease_note = f'商人无限量直售（{_fmt_copper(v0)}），随时有货，不用抢购。'
    elif gold_unlim_rep:
        v0 = min(v['price'] for v in gold_unlim_rep)
        rtxt = gold_unlim_rep[0]['rep']
        kind, label, ease, easy = 'rep', '声望商店', '需声望', False
        buy_cost = min(v0, ah_price) if (ah_price is not None and not non_ah) else v0
        ease_note = f'达到声望要求（{rtxt}）后商人无限量直售（{_fmt_copper(v0)}）。'
        if ah_price is not None and not non_ah:
            ease_note += f' 当前拍卖行亦有售（{_fmt_copper(ah_price)}，{ah_units} 件）。'
    elif exch_v:
        kind = 'exchange'
        label = '货币兑换' if exch_v[0]['currencies'] else '以物换图'
        ease, easy = '需兑换', False
        buy_cost = ah_price if (ah_price is not None and not non_ah) else None
        if len(exch_v) > 1:
            ease_note = f'商人兑换条件：{exch_text}'
        else:
            ease_note = f'在商人处用 {exch_text} 兑换' + ('（不限量）' if not exch_v[0]['limited'] else f'（限量 {exch_v[0]["maxStock"]} 本）')
        if len(exch_v) == 1 and exch_v[0]['rep']:
            ease_note += f'，需声望 {exch_v[0]["rep"]}'
        ease_note += '。'
        if ah_price is not None and not non_ah:
            ease_note += f' 当前拍卖行亦可直购（{_fmt_copper(ah_price)}）。'
    elif gold_lim:
        v0 = min(v['price'] for v in gold_lim)
        kind, label, easy = 'limited', '限量商店', False
        ease = '限量店/AH有货' if (ah_price is not None and ah_units >= 3) else '不好买(限量)'
        buy_cost = ah_price if ah_price is not None else v0
        ease_note = f'商人限量供应（库存上限 {vendor_stock} 本，店价 {_fmt_copper(v0)}），需蹲点刷新，不太好买'
        if gold_lim[0]['rep']:
            ease_note += f'，且需声望 {gold_lim[0]["rep"]}'
        if ah_price is not None:
            ease_note += f'；当前拍卖行有 {ah_units} 件在售（最低 {_fmt_copper(ah_price)}），急用可直接拍。'
        elif non_ah:
            ease_note += '；图纸拾取绑定，无法在拍卖行购买。'
        else:
            ease_note += '；当前拍卖行暂无在售。'
    elif quests:
        kind, label, ease, easy = 'quest', '任务获取', '任务获取', False
        buy_cost = ah_price if (ah_price is not None and not non_ah) else 0
        ease_note = f'完成任务「{quests[0]["name"]}」获取'
        if ah_price is not None and not non_ah:
            ease_note += f'；当前拍卖行亦可直购（{_fmt_copper(ah_price)}，{ah_units} 件）。'
        else:
            ease_note += '。'
    elif ah_price is not None:
        kind, label, easy = 'ah', 'AH可买', False
        ease = '很好买(AH现货足)' if ah_units >= 10 else ('较易买(AH有货)' if ah_units >= 3 else '可买(AH现货少)')
        buy_cost = ah_price
        origin = ('怪物掉落' if drops else ('宝箱/活动产出' if extras else ('其他专业制作' if crafted_by else '非商店渠道')))
        ease_note = f'无本阵营 NPC 直售（{origin}），当前拍卖行有 {ah_units} 件在售，最低 {_fmt_copper(ah_price)}。'
    elif drops:
        kind, label, ease, easy = 'drop', '掉落图纸', '较难获取', False
        ease_note = '需刷怪掉落（' + ('拾取绑定，不可拍卖行购买' if non_ah else '当前拍卖行暂无在售') + '）。'
    elif extras:
        kind, label, ease, easy = 'extra', '宝箱/活动', '较难获取', False
        ease_note = '来自宝箱/礼包/活动等途径（' + ('拾取绑定' if non_ah else '当前拍卖行暂无在售') + '）。'
    elif crafted_by:
        kind, label, ease, easy = 'craft', '跨专业做图', '需跨专业/AH', False
        ease_note = f'由{crafted_by[0]["prof"]}制作图纸，当前拍卖行暂无在售。'
    elif rep_req:
        kind, label, ease, easy = 'rep', '声望图纸', '需声望', False
        ease_note = f'需声望要求（{rep_req}），' + ('拾取绑定。' if non_ah else '当前拍卖行暂无在售。')
    elif opp_vendors > 0:
        kind, label, ease, easy = 'other', '对立阵营店', '对立阵营', False
        ease_note = '仅对立阵营 NPC 商人出售' + ('，且拾取绑定。' if non_ah else '，当前本阵营拍卖行暂无在售。')
    else:
        kind = 'unknown'
        label = '拾取绑定' if non_ah else '未收录来源'
        ease = '较难获取' if non_ah else '未知'
        easy = False
        ease_note = ('图纸拾取绑定，本地资料暂未收录具体掉落/兑换点。' if non_ah
                     else '本地资料暂未收录该配方的具体获取途径。')

    if spec_req:
        easy = False
        ease_note += f' 另需专业专精：{spec_req}。'

    summary = dict(
        kind=kind, label=label, ease=ease, easy=easy,
        itemId=tid, bind=1 if non_ah else 0,
    )
    if vendor_price is not None:
        summary['vendorPrice'] = vendor_price
        if vendor_limited:
            summary['vendorLimited'] = True
            summary['vendorStock'] = vendor_stock
    if exch_text:
        summary['exchange'] = exch_text
    if ah_price is not None:
        summary['ahPrice'] = ah_price
        summary['ahUnits'] = ah_units
    if buy_cost is not None:
        summary['buyCost'] = buy_cost
    if spec_req:
        summary['specReq'] = spec_req
    if not full:
        return summary

    summary.update(
        itemName=item_name, itemQuality=item_quality, itemIcon=cat.item_icon(tid, book) if tid else 0,
        nonAuctionable=non_ah,
        baseBuyPrice=base_buy, vendorPriceMax=vendor_price_max,
        ahMedian=ah_median, ahLots=ah_lots, easeNote=ease_note,
        trainers=trainers, totalTrainers=total_trainers,
        trainingCost=training_cost,
        trainingPrices=sorted({cost for prices in trainer_services().get(spell, {}).get('npcs', {}).values()
                               for cost in prices.values()}) if trainers else [],
        vendors=vendors[:6], oppVendors=opp_vendors,
        quests=quests[:4], drops=drops, extras=extras, craftedBy=crafted_by,
        repReq=rep_req, station=station, tools=tools,
    )
    return summary


def item_tooltip(cat, iid, faction, book=None, spell=None, watchlist=None, db_items=None):
    """Build standard WoW GameTooltip structured data for an item (and optional crafting spell)."""
    import market
    iid = int(iid)
    book = book or {}
    r = book.get(iid) or {}
    db = (cat.db_items if cat else (db_items or {})).get(iid) or {}
    meta = _as_dict(cat.items_meta.get(iid)) if cat else {}

    name = r.get('name') or (cat.item_name(iid, book) if cat else db.get('name')) or f'物品 #{iid}'
    quality = int(r['quality']) if r.get('quality') is not None else (
        int(meta['quality']) if meta.get('quality') is not None else int(db.get('quality') or 1))
    icon = _icon_id(r.get('icon')) or _icon_id(meta.get('icon'))
    cls_id = int(r['cls']) if r.get('cls') not in (None, -1) else int(db.get('class_id', -1))
    sub_id = int(db.get('subclass_id') or 0)
    inv_type = int(db.get('inventory_type') or 0)
    item_level = int(db.get('item_level') or 0)
    req_level = int(db.get('required_level') or 0)
    max_stack = max(1, int(r.get('maxStack') or db.get('max_stack') or 1))
    delay_ms = int(db.get('item_delay_ms') or 0)
    bind_code = int(db.get('bonding') or meta.get('bindType') or 0)
    bonding = market.BONDINGS.get(bind_code, '')
    if not bonding and meta.get('nonAuctionable'):
        bonding = '拾取后绑定'
    category = r.get('category') or market.CLASSES.get(cls_id, '')
    subclass = r.get('sub') or market.SUBCLASSES.get((cls_id, sub_id), '')
    slot = market.INVENTORY_TYPES.get(inv_type, '')
    if slot and subclass == slot:
        subclass = ''
    desc = (db.get('description') or '').strip()

    sell = _item_sell(iid, r, meta, db)
    blocked = iid in no_vendor_ids()
    sell_source = '物品属性' if blocked else r.get('sellSource') or ('wowdb' if db else '')

    # Determine spell context: explicit craft spell, teaching scroll's spell, or primary crafting recipe.
    spell_id = int(spell) if spell is not None else None
    taught_spell = cat.spell_by_teaching_item.get(iid) if (cat and cls_id == 9) else None
    eff_spell = spell_id if spell_id is not None else taught_spell
    rec = None
    if cat:
        if eff_spell is not None and eff_spell > 0:
            rec = cat.recipes_by_spell.get(eff_spell)
        elif eff_spell is None:
            cand_recs = cat.recipes_by_output.get(iid)
            if cand_recs:
                rec = cand_recs[0]
                eff_spell = rec['spell']

    spell_effect = ''
    if cat and eff_spell and eff_spell > 0:
        se = (cat.loc.get('spell_effect') or {}).get(eff_spell)
        if isinstance(se, str):
            spell_effect = se.strip()

    out = dict(
        id=iid, name=name, quality=quality, icon=icon,
        itemLevel=item_level, reqLevel=req_level, bonding=bonding,
        slot=slot, category=category, subclass=subclass,
        maxStack=max_stack, speed=round(delay_ms / 1000, 2) if (cls_id == 2 and delay_ms > 0) else 0,
        desc=desc, isRecipe=(cls_id == 9),
        sell=sell, sellSource=sell_source, noVendorValue=blocked,
    )
    if spell_effect:
        out['spellEffect'] = spell_effect

    # Live market info from current snapshot.
    if r and r.get('levels'):
        mkt = dict(low=round(r['low']), median=round(r['median']) if r.get('median') else 0,
                   units=int(r.get('units') or 0), lots=int(r.get('lots') or 0),
                   variants=len(r.get('variants') or ()))
        if watchlist and iid in watchlist:
            mkt['dailySold'], mkt['grade'] = watchlist[iid]
        out['market'] = mkt
    elif watchlist and iid in watchlist:
        out['market'] = dict(low=0, units=0, lots=0, dailySold=watchlist[iid][0], grade=watchlist[iid][1])

    # Recipe / Crafting metadata (for crafted items or recipe scrolls).
    if rec:
        prof_name = PROF_BY_SLUG[rec['slug']][1] if rec.get('slug') in PROF_BY_SLUG else ''
        mats = [dict(id=mi, name=cat.item_name(mi, book), qty=mn) for mi, mn in rec.get('mats', ())]
        craft_info = dict(
            spell=rec['spell'], prof=prof_name, skill=rec.get('learnedAt', 0),
            **engine.craft_timing(rec, cat.db_items),
            yieldMin=rec.get('yieldMin', 1), cd=rec.get('cd', 0),
            station=cat.station_name(rec['station']) if rec.get('station') else '',
            specReq=cat.spell_name(rec['spec']) if rec.get('spec') else '',
            tools=[cat.item_name(TOOL_ITEM_BY_KEY[t], book) if t in TOOL_ITEM_BY_KEY else t for t in (rec.get('tools') or ())],
            mats=mats,
        )
        if taught_spell and rec.get('output'):
            oid = rec['output']
            craft_info['outputId'] = oid
            craft_info['outputName'] = cat.item_name(oid, book)
            craft_info['outputQuality'] = cat.item_quality(oid, book)
            if oid in book and book[oid].get('levels'):
                craft_info['outputLow'] = round(book[oid]['low'])
        src = recipe_source(cat, rec['spell'], faction, book, full=False)
        if src:
            craft_info['learn'] = src
        out['craft'] = craft_info
    elif spell_id is not None and spell_id < 0:
        out['craft'] = dict(spell=spell_id, prof='附魔', skill=0, convert=True,
                            **engine.craft_timing(dict(convert=True)),
                            learn=recipe_source(cat, spell_id, faction, book, full=False))
    elif cat and cls_id == 9:
        # Recipe scroll not matched to a live recipe (e.g. enchants/books): still show vendor/drop hint if known.
        vs, _ = _vendor_offers_detail(cat, iid, faction, book)
        if vs:
            v0 = vs[0]
            out['vendorHint'] = dict(name=v0['name'], zone=v0['zone'], coord=v0['coord'],
                                     price=v0['price'], limited=v0['limited'], maxStock=v0['maxStock'],
                                     exchange=_exchange_text(v0) if (v0['currencies'] or v0['costItems']) else '')
    return out


def _tier_allowed(tier, sources):
    if sources == 'easy':
        return tier in ('free', 'trainer', 'vendor')
    if sources == 'ah':
        return tier in ('free', 'trainer', 'vendor', 'ah')
    return True


def rank_milestones(cat, slug, faction, book, start, target):
    rows = _as_list(cat.ranks.get(slug))
    out = []
    for rk in rows:
        if not isinstance(rk, dict):
            continue
        cap = int(rk.get('skillCap') or 0)
        key = str(rk.get('rankKey') or '')
        if cap <= start and key != 'apprentice':
            continue
        if key == 'apprentice' and start > 1:
            continue
        prev_cap = cap - 75
        if prev_cap >= target:
            continue
        method = str(rk.get('method') or 'trainer')
        req_lvl = int(rk.get('reqLevel') or 0)
        req_skill = int(rk.get('reqSkill') or 0)
        remind = int(rk.get('routeReminderSkill') or prev_cap or 1)
        npcs = cat.pick_npcs(_as_list(rk.get('trainers')), faction, limit=3)
        book_id = int(rk.get('bookItemID') or 0)
        book_info = None
        if book_id:
            vo = vendor_offer_for(cat, book_id, faction, allow_unverified=True)
            ah_r = book.get(book_id) if book else None
            ah_p = int(ah_r['low']) if (ah_r and ah_r.get('levels')) else None
            cost = vo[1] if (vo and (ah_p is None or vo[1] <= ah_p)) else (ah_p or 0)
            src_lbl = 'NPC 购买' if (vo and (ah_p is None or vo[1] <= ah_p)) else ('拍卖行' if ah_p else '待查')
            book_info = dict(id=book_id, name=cat.item_name(book_id, book), cost=cost,
                             source=src_lbl, npcs=(vo[4] if vo else npcs))
        qname = ''
        qid = int(rk.get('questID') or 0)
        if qid:
            qv = cat.loc['quest'].get(qid)
            qname = qv if isinstance(qv, str) else (_as_dict(qv).get('name') or f'任务 #{qid}')
        out.append(dict(
            key=key, name=RANK_ZH.get(key, key), cap=cap, prevCap=prev_cap,
            reqLevel=req_lvl, reqSkill=req_skill, remindAt=remind,
            method=method, npcs=npcs, book=book_info, quest=qname,
        ))
    out.sort(key=lambda x: x['cap'])
    return out


def specializations_for(cat, slug):
    out = []
    for sid, sp in cat.specs.items():
        if not isinstance(sp, dict) or sp.get('profession') != slug:
            continue
        out.append(dict(id=int(sid), key=sp.get('specKey', ''), name=cat.spell_name(int(sid)),
                        minSkill=int(sp.get('minSkill') or 0), minLevel=int(sp.get('minLevel') or 0)))
    out.sort(key=lambda x: (x['minSkill'], x['id']))
    return out


def _mat_offers_for(cat, slug, faction, market_offers):
    """Merge verified common offers with profession-needed unlimited vendor supplies
    (e.g. enchanting copper rod/motes, rogue poison reagents, crafting tools)."""
    out = dict(market_offers or {})
    allow_rogue = (slug == 'poisons')
    needed = set(TOOL_ITEM_BY_KEY.values())
    for rec in cat.recipes_by_prof.get(slug, ()):
        for mi, _ in rec['mats']:
            needed.add(mi)
    for iid in needed:
        if iid in out:
            continue
        vo = vendor_offer_for(cat, iid, faction, None, allow_rogue=allow_rogue, allow_unverified=True)
        if vo and not vo[2]:
            out[iid] = (vo[0], vo[1])
    return out


def _unit_mat_price(iid, book, offers, eff_qty=20):
    """Initial smoothed unit price (copper) for DP; returns None if completely unavailable."""
    offer = offers.get(iid)
    r = book.get(iid)
    lvls = r.get('levels', ()) if r else ()
    avail = r.get('units', 0) if r else 0
    if not lvls:
        return (offer[1] / offer[0]) if offer else None
    q = min(eff_qty, max(1, avail))
    pu = engine.buy(lvls, q, offer)
    return (pu[0] / q) if pu else None


def _output_recovery(cat, rec, qty, book, offers, mode, fee=5, share=5):
    """Conservative recovery copper for `qty` leftover output units (after reuse)."""
    if mode == 'gross' or rec['kind'] != 'item' or not rec['output'] or qty <= 0:
        return 0, 'none'
    oid = rec['output']
    sell = cat.item_sell(oid, book)
    v_total = sell * qty
    if mode == 'net_vendor':
        return (v_total, 'vendor') if v_total > 0 else (0, 'none')
    # net_ah: allow AH resale only up to `share%` of visible supply for liquid homogeneous/fixed items,
    # applying fee + 10% undercut discount to avoid assuming we can dump at exact top of book.
    r = book.get(oid)
    if (r and r.get('levels') and r.get('lots', 0) >= 8 and oid not in offers
            and cat.db_items.get(oid, {}).get('bonding', 0) not in (1, 4)
            and (engine.homogeneous(r) or engine.fixed_gear(r, cat.db_items))):
        ask = floor(max(0, engine._undercut(r['low'])) * 0.90)
        ah_unit = floor(ask * (100 - fee) / 100)
        if ah_unit > sell:
            cap_q = max(1, floor(r['units'] * share / 100))
            ah_q = min(qty, cap_q)
            rem_q = qty - ah_q
            return ah_q * ah_unit + rem_q * sell, ('mix' if rem_q and sell else 'ah')
    return (v_total, 'vendor') if v_total > 0 else (0, 'none')


def _unit_recovery_est(cat, rec, book, offers, mode, fee=5):
    if mode == 'gross' or rec['kind'] != 'item' or not rec['output']:
        return 0.0
    oid = rec['output']
    sell = float(cat.item_sell(oid, book))
    if mode == 'net_vendor':
        return sell
    r = book.get(oid)
    if (r and r.get('levels') and r.get('lots', 0) >= 12 and oid not in offers
            and cat.db_items.get(oid, {}).get('bonding', 0) not in (1, 4)
            and engine.homogeneous(r)):
        ask = max(0, engine._undercut(r['low'])) * 0.90 * (100 - fee) / 100
        if ask > sell:
            return ask
    return sell


def _rod_upgrade_cost(cat, tier, unit_prices, learn_map):
    _, _, sid, _, _ = RODS[tier - 1]
    prev_item = RODS[tier - 2][3] if tier > 1 else 0
    rec = cat.recipes_by_spell.get(sid)
    if not rec:
        return None
    c = float(learn_map[sid]['cost']) if sid in learn_map else 0.0
    for mi, mn in rec['mats']:
        if mi == prev_item:
            continue
        up = unit_prices.get(mi)
        if up is None:
            return None
        c += up * mn
    return c


def _run_dp(cat, slug, recipes, learn_map, unit_prices, rec_est,
            start, target, max_color, overtime, reserve, beam=28):
    """Beam DP over skill `s` (and `rod_tier` 0..5 for enchanting).
    Returns list of (seg_kind, from_s, to_s, spell_id, rod_tier)."""
    is_ench = (slug == 'enchanting')
    init_rod = 0
    if is_ench and start > 1:
        for t, _, _, _, req in RODS:
            if start >= req:
                init_rod = t
    # Pre-index eligible recipes and their single-craft objective cost.
    rcost = {}
    for rec in recipes:
        mc = 0.0
        ok = True
        for mi, mn in rec['mats']:
            up = unit_prices.get(mi)
            if up is None:
                ok = False
                break
            mc += up * mn
        if ok:
            rcost[rec['spell']] = mc - rec_est.get(rec['spell'], 0.0) * rec['yieldMin']
    color_limit = {'orange': 0.999, 'yellow': 0.50, 'green': 0.02}[max_color]
    rod_costs = {t: _rod_upgrade_cost(cat, t, unit_prices, learn_map) for t, *_ in RODS} if is_ench else {}
    rod_spells = {r[2] for r in RODS} if is_ench else set()
    by_s = defaultdict(list)
    for rec in recipes:
        sid = rec['spell']
        if sid not in rcost or sid in rod_spells:
            continue
        lo = max(start, rec['learnedAt'])
        hi = min(target, rec['grey'])
        for s in range(lo, hi):
            p = skill_up_prob(rec, s, overtime)
            if p <= 0:
                continue
            by_s[s].append((rec, p))

    # State: (rod_tier, last_spell) -> cost; back[s][(rt, sid)] = (prev_s, prev_rt, prev_sid, kind, sid_used)
    INF = float('inf')
    dp = defaultdict(lambda: INF)
    dp[(init_rod, 0)] = 0.0
    back = [{} for _ in range(target + 1)]

    def allow_rod_up(s):
        if not is_ench:
            return
        # Allow upgrading rod tier t-1 -> t when s >= rod.learn.
        for t in range(1, 6):
            _, _, rsid, _, rlearn = RODS[t - 1]
            rc = rod_costs.get(t)
            if s < rlearn or rc is None:
                continue
            for prev_t in range(0, t):
                # Must step one tier at a time so sequential rod chain stays intact.
                if prev_t != t - 1:
                    continue
                for (rt, lsid), val in list(dp.items()):
                    if rt != prev_t:
                        continue
                    nv = val + rc
                    if nv < dp[(t, 0)]:
                        dp[(t, 0)] = nv
                        back[s][(t, 0)] = (s, prev_t, lsid, 'rod', rsid)

    for s in range(start, target):
        allow_rod_up(s)
        cands = by_s.get(s, [])
        if not cands:
            # Explicit gap (e.g. mining smelting 140->155): keep best state and step +1.
            best_k = min(dp, key=dp.get)
            nxt = defaultdict(lambda: INF)
            nxt[(best_k[0], 0)] = dp[best_k]
            back[s + 1][(best_k[0], 0)] = (s, best_k[0], best_k[1], 'gap', 0)
            dp = nxt
            continue
        # Soft-filter by requested max_color; fall back to all cands if none pass.
        filtered = [(r, p) for r, p in cands if (p >= color_limit if max_color != 'yellow' else s < r['green'])]
        if not filtered:
            filtered = cands
        # Pick top `beam` candidates by expected per-point cost (per rod tier for enchanting).
        nxt = defaultdict(lambda: INF)
        best_by_rt = {}
        for (rt, lsid), val in dp.items():
            if rt not in best_by_rt or val < best_by_rt[rt][0]:
                best_by_rt[rt] = (val, lsid)
        for rt, (bval, blsid) in best_by_rt.items():
            elig = [(r, p) for r, p in filtered if r['rodReq'] <= rt] if is_ench else filtered
            if not elig:
                continue
            scored = []
            for r, p in elig:
                sid = r['spell']
                mult = (1.0 / p) * (1.25 if (reserve == 'safe' and p < 0.85) else 1.0)
                pt_c = rcost[sid] * mult
                # Mild aversion against expensive low-probability green gambles.
                if s >= r['green'] and rcost[sid] > 5000:
                    pt_c += rcost[sid] * (1.0 - p) * 0.35
                scored.append((pt_c, sid, r, p))
            scored.sort(key=lambda x: x[0])
            top_pt = max(0.0, scored[0][0])
            sw_pen = max(400.0, 0.25 * top_pt)
            keep_ids = {x[1] for x in scored[:beam]}
            # Also keep currently active spells so staying on a recipe stays eligible.
            for (r2, lsid) in dp:
                if r2 == rt and lsid:
                    keep_ids.add(lsid)
            for pt_c, sid, r, p in scored:
                if sid not in keep_ids:
                    continue
                # Switch from best state of same rod tier.
                lcost = float(learn_map[sid]['cost'])
                nv_sw = bval + sw_pen + lcost + pt_c
                if nv_sw < nxt[(rt, sid)]:
                    nxt[(rt, sid)] = nv_sw
                    back[s + 1][(rt, sid)] = (s, rt, blsid, 'craft', sid)
                # Continue same recipe without switch penalty or repeat learn cost.
                prev_v = dp.get((rt, sid), INF)
                if prev_v < INF:
                    nv_st = prev_v + pt_c
                    if nv_st < nxt[(rt, sid)]:
                        nxt[(rt, sid)] = nv_st
                        back[s + 1][(rt, sid)] = (s, rt, sid, 'craft', sid)
        if not nxt:
            best_k = min(dp, key=dp.get)
            nxt[(best_k[0], 0)] = dp[best_k]
            back[s + 1][(best_k[0], 0)] = (s, best_k[0], best_k[1], 'gap', 0)
        dp = nxt

    if not dp:
        return [], init_rod
    cur_k = min(dp, key=dp.get)
    cur_s = target
    raw_ops = []
    guard = 0
    while (cur_s > start or cur_k != (init_rod, 0)) and guard < (target - start + 20):
        guard += 1
        step = back[cur_s].get(cur_k)
        if not step:
            break
        ps, prt, psid, kind, used_sid = step
        raw_ops.append((kind, ps, cur_s, used_sid, cur_k[0]))
        cur_s, cur_k = ps, (prt, psid)
    raw_ops.reverse()
    # Merge adjacent identical craft/gap steps.
    merged = []
    for kind, a, b, sid, rt in raw_ops:
        if merged and kind in ('craft', 'gap') and merged[-1][0] == kind and merged[-1][3] == sid and merged[-1][2] == a:
            merged[-1] = (kind, merged[-1][1], b, sid, rt)
        else:
            merged.append((kind, a, b, sid, rt))
    return merged, init_rod


def _buy_depth_or_est(iid, qty, book, offers):
    """Exact depth cost when available; if AH runs short, returns (cost, ah, paid, npc, short)."""
    if qty <= 0:
        return 0, 0, 0, 0, 0
    offer = offers.get(iid)
    r = book.get(iid)
    lvls = r.get('levels', ()) if r else ()
    pu = engine.buy(lvls, qty, offer)
    if pu is not None:
        return pu[0], pu[1], pu[2], pu[3], 0
    # Partial AH stock, no NPC offer: buy everything available and record shortage.
    avail = sum(u for _, u, _, _ in lvls)
    paid = engine.ah_cost(lvls, avail) if avail else 0
    short = qty - avail
    return paid or 0, avail, paid or 0, 0, short


def _step_timing(rec, crafts, cat):
    timing = engine.craft_timing(rec, cat.db_items)
    return dict(**timing, craftSec=round(crafts * timing['castSec'], 3))


def _stage_times(steps, start, target, cat, overtime, ranks):
    """Split each planned batch at profession caps without rounding up twice."""
    names = {r['cap']: r['name'] for r in ranks}
    stages = [dict(start=max(start, cap - 75), end=min(target, cap), name=names.get(cap, ''),
                   crafts=0, craftSec=0, gapPoints=0)
              for cap in range(75, CAP + 1, 75) if start < cap and target > cap - 75 and target > start]
    for step in steps:
        a, b = step['start'], step['end']
        if step['kind'] == 'rod':
            # A tool upgrade consumes one cast even though it grants no skill.
            stage = next((s for s in stages if s['start'] <= a < s['end']), stages[-1])
            stage['crafts'] += step['crafts']
            stage['craftSec'] += step['craftSec']
            continue
        parts = [s for s in stages if s['start'] < b and s['end'] > a]
        if step['kind'] == 'gap':
            for s in parts:
                s['gapPoints'] += min(b, s['end']) - max(a, s['start'])
            continue
        # Each point needs at least one craft. Distribute extra attempts in
        # proportion to expected failures at each skill, including green points.
        extra = step['crafts'] - (b - a)
        failures = []
        if len(parts) > 1 and extra:
            rec = cat.recipes_by_spell[step['spell']]
            failures = [1 / skill_up_prob(rec, skill, overtime) - 1 for skill in range(a, b)]
        total = sum(failures)
        assigned = 0
        for s in parts:
            pts = min(b, s['end']) - a
            cumulative = step['crafts'] if a + pts == b else pts
            if a + pts < b and total:
                cumulative += round(extra * sum(failures[:pts]) / total)
            n = cumulative - assigned
            s['crafts'] += n
            s['craftSec'] += n * step['castSec']
            assigned = cumulative
    for s in stages:
        s['craftSec'] = round(s['craftSec'], 3)
    return stages


def _segment_alts(cat, recipes, learn_map, unit_prices, rec_est, chosen_sid,
                  a, b, max_rod, is_ench, overtime, reserve, limit=3):
    pts = b - a
    if pts <= 0:
        return []
    alts = []
    for rec in recipes:
        sid = rec['spell']
        if sid == chosen_sid or rec['learnedAt'] > a or rec['grey'] < b:
            continue
        if is_ench and rec['rodReq'] > max_rod:
            continue
        mc = 0.0
        ok = True
        for mi, mn in rec['mats']:
            up = unit_prices.get(mi)
            if up is None:
                ok = False
                break
            mc += up * mn
        if not ok:
            continue
        _, exp_c, _, safe_c = segment_crafts(rec, a, b, overtime)
        cnt = safe_c if reserve == 'safe' else exp_c
        if cnt <= 0:
            continue
        net_u = mc - rec_est.get(sid, 0.0) * rec['yieldMin']
        li = learn_map[sid]
        est = round(net_u * cnt + li['cost'])
        alts.append(dict(spell=sid, name=rec['name'], crafts=cnt, expCrafts=exp_c, safeCrafts=safe_c,
                         **_step_timing(rec, cnt, cat),
                         estNet=est, learnLabel=li['label'], learnCost=li['cost'],
                         colorStart=diff_color(rec, a), colorEnd=diff_color(rec, b - 1)))
    alts.sort(key=lambda x: x['estNet'])
    return alts[:limit]


def _materialize_route(cat, slug, ops, recipes, learn_map, unit_prices, rec_est,
                       book, offers, faction, start, target, mode, reserve,
                       overtime, fee=5, init_rod=0, include_alts=True):
    is_ench = (slug == 'enchanting')
    produced = defaultdict(int)
    produced_by_step = defaultdict(list)  # iid -> list of [step_idx, rem_qty]
    if is_ench and init_rod > 0:
        produced[RODS[init_rod - 1][3]] += 1
    total_raw_need = defaultdict(int)
    total_reused = defaultdict(int)
    used_tools = set()
    used_stations = set()
    seen_spells = set()
    steps = []
    gap_points = 0
    for kind, a, b, sid, rt in ops:
        if kind == 'gap':
            gap_points += max(0, b - a)
            steps.append(dict(kind='gap', start=a, end=b, points=b - a))
            continue
        rec = cat.recipes_by_spell.get(sid)
        if not rec:
            continue
        if kind == 'rod':
            exp_f, exp_c, p50, safe_c = 1.0, 1, 1, 1
            crafts = 1
        else:
            exp_f, exp_c, p50, safe_c = segment_crafts(rec, a, b, overtime)
            if exp_c <= 0:
                continue
            crafts = safe_c if reserve == 'safe' else exp_c
        li = learn_map.get(sid) or learn_info(cat, rec, faction, book)
        learn_cost = 0 if sid in seen_spells else li['cost']
        seen_spells.add(sid)
        if rec['station']:
            used_stations.add(rec['station'])
        for tk in rec['tools']:
            if tk not in ROD_TIER:
                used_tools.add(tk)
        step_mats = []
        est_mat_cost = 0.0
        for mi, mn in rec['mats']:
            need = mn * crafts
            reuse = min(produced[mi], need)
            if reuse > 0:
                produced[mi] -= reuse
                total_reused[mi] += reuse
                rem_r = reuse
                for pair in produced_by_step[mi]:
                    take = min(pair[1], rem_r)
                    pair[1] -= take
                    rem_r -= take
                    if rem_r <= 0:
                        break
            buy_q = need - reuse
            if buy_q > 0:
                total_raw_need[mi] += buy_q
            up = unit_prices.get(mi) or 0.0
            est_mat_cost += up * buy_q
            step_mats.append(dict(id=mi, name=cat.item_name(mi, book),
                                  icon=cat.item_icon(mi, book), quality=cat.item_quality(mi, book),
                                  perCraft=mn, need=need, reuse=reuse, buy=buy_q))
        out_id = rec['output'] if rec['kind'] == 'item' else 0
        out_qty = crafts * rec['yieldMin'] if out_id else 0
        idx = len(steps)
        if out_id and out_qty > 0:
            produced[out_id] += out_qty
            produced_by_step[out_id].append([idx, out_qty])
        colors = []
        if kind == 'craft' and b > a:
            colors = [diff_color(rec, a), diff_color(rec, b - 1)]
        alts = (_segment_alts(cat, recipes, learn_map, unit_prices, rec_est, sid, a, b,
                              rt, is_ench, overtime, reserve)
                if include_alts and kind == 'craft' else [])
        steps.append(dict(
            kind=kind, start=a, end=b, points=max(0, b - a),
            spell=sid, name=rec['name'], outputId=out_id,
            outputName=cat.item_name(out_id, book) if out_id else '',
            outputQty=out_qty, icon=cat.item_icon(out_id, book) if out_id else 0,
            quality=cat.item_quality(out_id, book) if out_id else 1,
            crafts=crafts, expCrafts=exp_c, expFloat=round(exp_f, 1), safeCrafts=safe_c,
            **_step_timing(rec, crafts, cat),
            colors=colors, yellow=rec['yellow'], green=rec['green'], grey=rec['grey'],
            learnedAt=rec['learnedAt'],
            station=cat.station_name(rec['station']) if rec['station'] else '',
            stationExotic=rec['station'] in EXOTIC_STATIONS,
            tools=[cat.item_name(TOOL_ITEM_BY_KEY[t], book) for t in rec['tools'] if t in TOOL_ITEM_BY_KEY],
            learn=li, learnCost=learn_cost, isNew=rec['isNew'],
            enchantSlot=rec['enchantSlot'], mats=step_mats,
            estMatCost=round(est_mat_cost), alts=alts,
        ))

    # Re-price aggregated raw materials against exact live AH depth + NPC packs.
    shopping = []
    mat_total = 0
    shortages = 0
    avg_unit = {}
    for iid in sorted(set(total_raw_need) | set(total_reused)):
        buy_q = total_raw_need.get(iid, 0)
        reuse_q = total_reused.get(iid, 0)
        cost, ah_q, paid, npc_q, short = _buy_depth_or_est(iid, buy_q, book, offers)
        mat_total += cost
        if short > 0:
            shortages += 1
        if buy_q - short > 0:
            avg_unit[iid] = cost / (buy_q - short)
        lvls = book.get(iid, {}).get('levels', ())
        vo = vendor_offer_for(cat, iid, faction, None, allow_rogue=(slug == 'poisons'), allow_unverified=True) if npc_q else None
        shopping.append(dict(
            id=iid, name=cat.item_name(iid, book),
            icon=cat.item_icon(iid, book), quality=cat.item_quality(iid, book),
            totalNeed=buy_q + reuse_q, reuse=reuse_q, buy=buy_q,
            ah=ah_q, paid=paid, maxUnit=engine.ah_max_unit(lvls, ah_q) if ah_q else 0,
            npc=npc_q, npcPaid=cost - paid, npcs=(vo[4] if vo else []),
            cost=cost, short=short, offAh=(iid not in book or not lvls),
        ))
    shopping.sort(key=lambda x: (-(x['short'] > 0), -x['cost'], x['id']))

    # Compute leftover output recovery without double-counting reused intermediates.
    rec_total = 0
    outputs_summary = []
    out_rem_map = {}
    for oid, pairs in produced_by_step.items():
        if is_ench and oid in {r[3] for r in RODS}:
            continue
        rem_total = sum(q for _, q in pairs)
        for sidx, rq in pairs:
            out_rem_map[sidx] = rq
        if rem_total <= 0:
            continue
        sample_rec = cat.recipes_by_spell[steps[pairs[0][0]]['spell']]
        val, how = _output_recovery(cat, sample_rec, rem_total, book, offers, mode, fee)
        rec_total += val
        produced_tot = sum(steps[i]['outputQty'] for i, _ in pairs)
        outputs_summary.append(dict(
            id=oid, name=cat.item_name(oid, book),
            icon=cat.item_icon(oid, book), quality=cat.item_quality(oid, book),
            produced=produced_tot, reused=produced_tot - rem_total, leftover=rem_total,
            recovery=val, method=how, sell=cat.item_sell(oid, book),
        ))
    outputs_summary.sort(key=lambda x: (-x['recovery'], x['id']))

    # Backfill per-step accurate cost, recovery, and net (using blended real depth unit cost).
    for i, st in enumerate(steps):
        if st['kind'] == 'gap':
            continue
        mc = sum(round(avg_unit.get(m['id'], unit_prices.get(m['id']) or 0.0) * m['buy']) for m in st['mats'])
        rem_q = out_rem_map.get(i, 0)
        rec = cat.recipes_by_spell[st['spell']]
        rv, rhow = _output_recovery(cat, rec, rem_q, book, offers, mode, fee) if rem_q > 0 else (0, 'none')
        if st['kind'] == 'rod':
            rv, rhow = 0, 'none'
        st['matCost'] = mc
        st['gross'] = mc + st['learnCost']
        st['leftoverQty'] = rem_q
        st['recovery'] = rv
        st['recoveryMethod'] = rhow
        st['net'] = st['gross'] - rv

    # Tools checklist (non-rod tools, plus default gathering/hammer hints).
    tools_list = []
    tools_cost = 0
    for tk in sorted(used_tools):
        tid = TOOL_ITEM_BY_KEY.get(tk)
        if not tid:
            continue
        c, ah_q, paid, npc_q, short = _buy_depth_or_est(tid, 1, book, offers)
        vo = vendor_offer_for(cat, tid, faction, None, allow_unverified=True)
        tools_cost += c
        tools_list.append(dict(
            key=tk, id=tid, name=cat.item_name(tid, book),
            icon=cat.item_icon(tid, book), cost=c, ah=ah_q, npc=npc_q,
            npcs=(vo[4] if vo else []), short=short,
        ))

    # Deduplicated recipes-to-learn summary + rank books.
    recipes_list = []
    learn_total = 0
    seen_l = set()
    for st in steps:
        if st['kind'] == 'gap' or st['spell'] in seen_l:
            continue
        seen_l.add(st['spell'])
        li = st['learn']
        if li['tier'] == 'free':
            continue
        learn_total += li['cost']
        recipes_list.append(dict(
            spell=st['spell'], name=st['name'], at=st['start'],
            castSec=st['castSec'], castEstimated=st['castEstimated'],
            tier=li['tier'], label=li['label'], cost=li['cost'],
            itemId=li.get('itemId', 0), itemName=li.get('itemName', ''),
            npcs=li.get('npcs', []), detail=li.get('detail', ''),
        ))
    ranks = rank_milestones(cat, slug, faction, book, start, target) if target > start else []
    books_cost = sum(r['book']['cost'] for r in ranks if r.get('book'))
    gross_total = mat_total + learn_total + tools_cost + books_cost
    return dict(
        steps=steps, shopping=shopping, outputs=outputs_summary,
        tools=tools_list, stations=sorted(cat.station_name(k) for k in used_stations),
        recipesToLearn=recipes_list, ranks=ranks,
        totals=dict(
            materials=mat_total, learn=learn_total, tools=tools_cost, books=books_cost,
            gross=gross_total, recovery=rec_total, net=gross_total - rec_total,
            crafts=sum(s['crafts'] for s in steps if s['kind'] != 'gap'),
            craftSec=round(sum(s.get('craftSec', 0) for s in steps), 3),
            castEstimated=any(s.get('castEstimated') for s in steps),
            shortages=shortages, gapPoints=gap_points,
        ),
        totalRawNeed=dict(total_raw_need),
    )


def _guide_ops(cat, slug, start, target):
    g = _as_dict(cat.guides.get(slug))
    raw_steps = _as_list(g.get('steps'))
    if not raw_steps:
        return [], ''
    ops = []
    rod_spells = {r[2]: r[0] for r in RODS}
    cur_rod = 0
    for st in raw_steps:
        if not isinstance(st, dict) or st.get('kind') != 'craft':
            continue
        sid = int(st.get('spellID') or 0)
        a = int(st.get('from') or 1)
        b = int(st.get('to') or a)
        if sid not in cat.recipes_by_spell:
            continue
        if sid in rod_spells:
            rt = rod_spells[sid]
            if b <= start:
                cur_rod = max(cur_rod, rt)
                continue
            if a < target:
                ops.append(('rod', max(start, a), max(start, a), sid, rt))
                cur_rod = max(cur_rod, rt)
            continue
        lo = max(start, a)
        hi = min(target, b)
        if hi <= lo:
            continue
        rec = cat.recipes_by_spell[sid]
        if lo < rec['learnedAt'] or hi > rec['grey']:
            hi = min(hi, rec['grey'])
            lo = max(lo, rec['learnedAt'])
            if hi <= lo:
                continue
        ops.append(('craft', lo, hi, sid, cur_rod))
    return ops, str(g.get('sourceUrl') or '')


def plan_gathering(cat, book, watchlist, slug, faction, start=1, target=CAP):
    meta = PROF_BY_SLUG[slug]
    ranks = rank_milestones(cat, slug, faction, book, start, target)
    bands_out = []
    if slug == 'fishing':
        fish_map = _as_dict(cat.fishing.get('fish'))
        # Group by minSkill bracket across top drop-rate zones.
        rows = []
        for fid, fdata in fish_map.items():
            if not isinstance(fid, int) or not isinstance(fdata, dict):
                continue
            areas = _as_list(fdata.get('areas'))
            if not areas:
                continue
            best_a = max(areas, key=lambda x: x.get('dropRatePct') or 0)
            ms = int(best_a.get('minSkill') or 1)
            ng = int(best_a.get('noGetaway') or ms)
            r = book.get(fid)
            low = int(r['low']) if (r and r.get('levels')) else 0
            wl = watchlist.get(fid) if watchlist else None
            zones = []
            for a in sorted(areas, key=lambda x: -(x.get('dropRatePct') or 0))[:4]:
                aid = a.get('areaID')
                zm = _as_dict(cat.zones.get(aid))
                zones.append(dict(
                    id=aid, name=cat.loc['zone'].get(aid) or f'地图 #{aid}',
                    faction=zm.get('faction', 'N'),
                    dropPct=round(float(a.get('dropRatePct') or 0), 1),
                    minSkill=int(a.get('minSkill') or 1),
                    noGetaway=int(a.get('noGetaway') or 0),
                ))
            rows.append(dict(
                id=fid, name=cat.item_name(fid, book),
                icon=cat.item_icon(fid, book), quality=cat.item_quality(fid, book),
                minSkill=ms, noGetaway=ng, low=low,
                units=r.get('units', 0) if r else 0,
                dailySold=wl[0] if wl else None, grade=wl[1] if wl else None,
                zones=zones,
            ))
        rows.sort(key=lambda x: (x['minSkill'], -x['low']))
        brackets = [(1, 75), (75, 150), (150, 225), (225, 300)]
        for lo, hi in brackets:
            if hi <= start or lo >= target:
                continue
            items_in = [x for x in rows if lo <= max(1, x['minSkill']) < hi]
            items_in.sort(key=lambda x: -x['low'])
            bands_out.append(dict(
                minSkill=lo, maxSkill=hi,
                items=items_in[:8],
                zones=[],
            ))
        cook_steps = []
        for cs in _as_list(cat.fishing.get('cookingSteps')):
            sid = int(cs.get('spellID') or 0)
            oid = int(cs.get('outputItemID') or 0)
            r = book.get(oid)
            cook_steps.append(dict(
                spell=sid, name=cat.spell_name(sid),
                learnedAt=int(cs.get('learnedAt') or 1),
                yellow=int(cs.get('yellow') or 1), grey=int(cs.get('grey') or 1),
                outputId=oid, outputLow=int(r['low']) if (r and r.get('levels')) else 0,
                fish=[cat.item_name(int(i), book) for i in _as_list(cs.get('fishReagentIDs'))],
            ))
        return dict(slug=slug, name=meta[1], category=meta[2], start=start, target=target,
                    faction=faction, ranks=ranks, bands=bands_out, cookingSteps=cook_steps)

    gdata = _as_dict(cat.gathering.get(slug))
    for bd in _as_list(gdata.get('bands')):
        lo = int(bd.get('minSkill') or 1)
        hi = int(bd.get('maxSkill') or lo)
        if hi < start or lo > target:
            continue
        it_list = []
        for iid in _as_list(bd.get('itemIDs')):
            iid = int(iid)
            r = book.get(iid)
            wl = watchlist.get(iid) if watchlist else None
            it_list.append(dict(
                id=iid, name=cat.item_name(iid, book),
                icon=cat.item_icon(iid, book), quality=cat.item_quality(iid, book),
                low=int(r['low']) if (r and r.get('levels')) else 0,
                median=int(r['median']) if (r and r.get('levels')) else 0,
                units=r.get('units', 0) if r else 0,
                dailySold=wl[0] if wl else None, grade=wl[1] if wl else None,
            ))
        zones = []
        for z in _as_list(bd.get('zones'))[:8]:
            aid = z.get('areaID')
            zm = _as_dict(cat.zones.get(aid))
            zones.append(dict(
                id=aid, name=cat.loc['zone'].get(aid) or f'地图 #{aid}',
                faction=zm.get('faction', 'N'), count=int(z.get('count') or 0),
            ))
        zones.sort(key=lambda z: (z['faction'] not in (faction, 'N', ''), -z['count']))
        bands_out.append(dict(
            minSkill=lo, maxSkill=hi,
            mobLevelMin=bd.get('mobLevelMin'), mobLevelMax=bd.get('mobLevelMax'),
            items=it_list, zones=zones[:6],
            maxPrice=max((x['low'] for x in it_list), default=0),
        ))
    bands_out.sort(key=lambda x: (x['minSkill'], x['maxSkill']))
    tool_key = 'mining_pick' if slug == 'mining' else ('skinning_knife' if slug == 'skinning' else '')
    tools = [dict(id=TOOL_ITEM_BY_KEY[tool_key], name=cat.item_name(TOOL_ITEM_BY_KEY[tool_key], book))] if tool_key else []
    return dict(slug=slug, name=meta[1], category=meta[2], start=start, target=target,
                faction=faction, ranks=ranks, bands=bands_out, tools=tools)


_Route = namedtuple('_Route', 'result ops prices rod')


def _fits_budget(route, limit):
    # Missing stock is only partially priced. Never count the missing units as free.
    t = route['totals']
    return (t['gross'] <= limit and not t['shortages']
            and not any(tool['short'] for tool in route['tools'])
            and not any(r['book'] and r['book']['source'] == '待查' for r in route['ranks']))


def _budget_prefix(route, start, target, limit, price):
    """Reprice prefixes of a fixed route, including partial segments and rank purchases."""
    lo, hi = start, target
    best = []
    while hi - lo > 1:
        end = (lo + hi) // 2
        prefix = [(kind, a, min(b, end), sid, rt) for kind, a, b, sid, rt in route.ops if a < end]
        if _fits_budget(price(prefix, end, route.prices, route.rod), limit):
            lo, best = end, prefix
        else:
            hi = end
    return lo, best, route.prices, route.rod


def plan_profession(cat, book, market_offers, watchlist, slug, opts=None, include_alts=True):
    if slug not in PROF_BY_SLUG:
        raise ValueError('未知专业')
    meta = PROF_BY_SLUG[slug]
    o = opts or {}
    start = max(1, min(CAP - 1, int(o.get('start', 1))))
    target = max(start + 1, min(CAP, int(o.get('target', CAP))))
    faction = 'H' if str(o.get('faction', 'A')).upper().startswith('H') else 'A'
    if not cat.available:
        return dict(slug=slug, name=meta[1], category=meta[2], available=False,
                    error='未找到 DungeonsForeverProf 本地专业数据目录')
    if meta[2] == 'gather':
        res = plan_gathering(cat, book, watchlist, slug, faction, start, target)
        res['available'] = True
        return res

    mode = str(o.get('mode', 'net_vendor'))
    if mode not in ('net_vendor', 'net_ah', 'gross'):
        mode = 'net_vendor'
    sources = str(o.get('sources', 'ah'))
    if sources not in ('easy', 'ah', 'all'):
        sources = 'easy'
    reserve = 'expected' if str(o.get('reserve', 'safe')) == 'expected' else 'safe'
    max_color = str(o.get('maxColor', 'green'))
    if max_color not in ('orange', 'yellow', 'green'):
        max_color = 'green'
    overtime = max(0, min(5, int(o.get('overtime', 0))))
    spec = int(o.get('spec', 0) or 0)
    allow_exotic = bool(int(o.get('allowExotic', 0) or 0))
    route_mode = 'guide' if str(o.get('routeMode', 'optimal')) == 'guide' else 'optimal'
    limit = max(0, int(o.get('maxGross') or 0))  # copper, 0 = unrestricted
    fee = float(o.get('fee', 5))

    offers = _mat_offers_for(cat, slug, faction, market_offers)
    all_recs = cat.recipes_by_prof.get(slug, [])
    learn_map = {r['spell']: learn_info(cat, r, faction, book) for r in all_recs}
    eligible = []
    for r in all_recs:
        if r['cd'] > 0 or r['grey'] <= start or r['learnedAt'] >= target:
            continue
        if r['spec'] and r['spec'] != spec:
            continue
        if not allow_exotic and r['station'] in EXOTIC_STATIONS:
            continue
        if not _tier_allowed(learn_map[r['spell']]['tier'], sources):
            continue
        eligible.append(r)

    # Initial depth-smoothed material unit prices; refine via up to 3 depth-feedback passes.
    all_mats = {mi for r in all_recs for mi, _ in r['mats']}
    unit_prices = {mi: _unit_mat_price(mi, book, offers, 20) for mi in all_mats}
    initial_prices = {k: v for k, v in unit_prices.items() if v is not None}
    rec_est = {r['spell']: _unit_recovery_est(cat, r, book, offers, mode, fee) for r in all_recs}

    def price(ops, end, prices, rod, alts=False):
        return _materialize_route(cat, slug, ops, eligible, learn_map, prices, rec_est,
                                  book, offers, faction, start, end, mode, reserve,
                                  overtime, fee, init_rod=rod, include_alts=alts)

    def solve(weight):
        # Weight only the search objective. Always value actual proceeds in the selected mode.
        objective = rec_est if weight == 1 else {sid: value * weight for sid, value in rec_est.items()}
        unit_prices = initial_prices.copy()
        for _ in range(4):
            ops, init_rod = _run_dp(cat, slug, eligible, learn_map, unit_prices, objective,
                                    start, target, max_color, overtime, reserve)
            trial = price(ops, target, unit_prices, init_rod)
            changed = False
            for mi, need_q in trial['totalRawNeed'].items():
                if need_q <= 0:
                    continue
                offer = offers.get(mi)
                lvls = book.get(mi, {}).get('levels', ())
                pu = engine.buy(lvls, need_q, offer)
                if pu is None:
                    # Insufficient stock on AH: heavily penalize this material so DP routes around it.
                    old = unit_prices.get(mi, 1000.0)
                    if old < 1e9:
                        unit_prices[mi] = max(old * 5.0, 1e9)
                        changed = True
                else:
                    real_u = pu[0] / need_q
                    old = unit_prices.get(mi, real_u)
                    if abs(real_u - old) > max(5.0, old * 0.20):
                        unit_prices[mi] = real_u
                        changed = True
            if not changed:
                break
        return _Route(trial, ops, unit_prices, init_rod)

    g_ops, g_url = _guide_ops(cat, slug, start, target)
    baseline = price(g_ops, target, initial_prices, 0) if g_ops else None
    use_guide = route_mode == 'guide' and baseline is not None
    plan = _Route(baseline, g_ops, initial_prices, 0) if use_guide else solve(1)
    adjusted = bool(limit and not _fits_budget(plan.result, limit))
    requested = target
    candidates = [plan]
    if adjusted and not use_guide and mode != 'gross':
        # Try low capital first, then sample intermediate tradeoffs for lower net cost.
        cheap = solve(0)
        if _fits_budget(cheap.result, limit):
            plan = cheap
            low, high = 0.0, 1.0
            for _ in range(4):
                weight = (low + high) / 2
                candidate = solve(weight)
                if _fits_budget(candidate.result, limit):
                    low = weight
                    if candidate.result['totals']['net'] < plan.result['totals']['net']:
                        plan = candidate
                else:
                    high = weight
        else:
            candidates.append(cheap)

    full, ops, prices, init_rod = plan
    if adjusted and not _fits_budget(full, limit):
        prefixes = (_budget_prefix(c, start, requested, limit, price) for c in candidates)
        target, ops, prices, init_rod = max(prefixes, key=lambda p: p[0])
    if target == requested and (use_guide or not include_alts):
        chosen = full
    else:
        chosen = price(ops, target, prices, init_rod, include_alts and not use_guide)

    chosen.pop('totalRawNeed', None)
    chosen['stageTimes'] = _stage_times(chosen['steps'], start, target, cat, overtime, chosen['ranks'])
    compare = None
    if target == requested and baseline and baseline['totals']['gapPoints'] == 0 and chosen['totals']['gapPoints'] == 0:
        b_net = baseline['totals']['net']
        c_net = chosen['totals']['net']
        save = b_net - c_net
        compare = dict(
            guideNet=b_net, guideGross=baseline['totals']['gross'],
            guideShortages=baseline['totals']['shortages'],
            save=save, savePct=round(save * 100 / b_net, 1) if b_net > 0 else 0.0,
            sourceUrl=g_url,
        )
    out = dict(
        available=True, slug=slug, name=meta[1], category=meta[2],
        start=start, target=target, faction=faction, mode=mode, sources=sources,
        requestedTarget=requested, maxGross=limit, budgetAdjusted=adjusted,
        reserve=reserve, maxColor=max_color, overtime=overtime, spec=spec,
        allowExotic=allow_exotic, routeMode=route_mode, hasGuide=bool(g_ops),
        initRod=init_rod, initRodName=(cat.item_name(RODS[init_rod - 1][3], book) if init_rod > 0 else ''),
        specializations=specializations_for(cat, slug),
        compare=compare, **chosen,
    )
    if slug == 'mining':
        out['gathering'] = plan_gathering(cat, book, watchlist, 'mining', faction, start, target)
    if slug == 'cooking':
        fg = plan_gathering(cat, book, watchlist, 'fishing', faction, 1, CAP)
        out['cookingSteps'] = fg.get('cookingSteps', [])
    return out


def overview(cat, book, market_offers, watchlist, opts=None):
    o = opts or {}
    faction = 'H' if str(o.get('faction', 'A')).upper().startswith('H') else 'A'
    start = max(1, min(CAP - 1, int(o.get('start', 1))))
    target = max(start + 1, min(CAP, int(o.get('target', CAP))))
    if not cat.available:
        return dict(available=False, error='未找到 DungeonsForeverProf 本地专业数据目录', items=[])
    cards = []
    for slug, name, category, _, _ in PROF_META:
        if category == 'gather':
            g = plan_gathering(cat, book, watchlist, slug, faction, start, target)
            top_item = None
            for bd in g['bands']:
                for it in bd['items']:
                    if top_item is None or it['low'] > top_item['low']:
                        top_item = it
            cards.append(dict(
                slug=slug, name=name, category=category,
                bands=len(g['bands']),
                topItem=(top_item['name'] if top_item else ''),
                topPrice=(top_item['low'] if top_item else 0),
                topIcon=(top_item['icon'] if top_item else 0),
            ))
        else:
            p = plan_profession(cat, book, market_offers, watchlist, slug,
                                dict(o, start=start, target=target, faction=faction, routeMode='optimal'),
                                include_alts=False)
            t = p['totals']
            cards.append(dict(
                slug=slug, name=name, category=category,
                target=p['target'],
                net=t['net'], gross=t['gross'], recovery=t['recovery'],
                crafts=t['crafts'], shortages=t['shortages'], gapPoints=t['gapPoints'],
                craftSec=t['craftSec'], castEstimated=t['castEstimated'],
                save=(p['compare']['save'] if p.get('compare') else None),
                savePct=(p['compare']['savePct'] if p.get('compare') else None),
                steps=sum(1 for s in p['steps'] if s['kind'] != 'gap'),
                hasGuide=p['hasGuide'],
            ))
    return dict(available=True, faction=faction, start=start, target=target,
                mode=o.get('mode', 'net_vendor'), sources=o.get('sources', 'ah'), items=cards)
