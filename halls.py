"""Gear Hall (配装大厅) & Talent Hall (天赋大厅) engine for WoW Infinite (1.60.1).

Fuses local read-only Infinite client addon datasets (`GearInsight_Forever*`,
`DungeonsForeverGear`, `DungeonsForeverClass`) with `wow_encyclopedia.sqlite`
and CASC `SpellMisc.db2` icons into a fast cached index (`data/wow_halls.json`).
Supports native in-game `GIGP1` (gear plan) and `GIF2` (talent build) codecs.
"""
from __future__ import annotations

import base64
from collections import Counter, defaultdict
from contextlib import closing
from itertools import chain
import json
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import threading
import time
from typing import NamedTuple
import zlib

import enchants
import encyclopedia as enc
import engine
import leveling
import market
from paths import BASE, CLIENT, ROOT

HALLS_CACHE = BASE / 'data' / 'wow_halls.json'
HALLS_SCHEMA_VER = 10
ADDONS = CLIENT / 'Interface' / 'AddOns'
GEAR_SCORE_DATA = ADDONS / 'DungeonsForeverGear' / 'Core' / 'Data' / 'Data_GearScore.lua'
PVP_DIR = ADDONS / 'DungeonsForeverPvP' / 'Core'
PVP_SETS = PVP_DIR / 'Data' / 'Data_PvPSets.lua'
PVP_RANKS = PVP_DIR / 'Data' / 'Data_PvPRanks.lua'

# Exact 17-slot order matching GearInsight_Forever_GearPlan (GIGP1)
GIGP_SLOTS = [
    'head', 'neck', 'shoulder', 'chest', 'waist', 'legs', 'feet',
    'wrist', 'hands', 'finger1', 'finger2', 'trinket1', 'trinket2',
    'back', 'main', 'off', 'ranged',
]
SLOT_LABELS = {
    'head': '头部', 'neck': '颈部', 'shoulder': '肩部', 'back': '背部',
    'chest': '胸部', 'wrist': '手腕', 'hands': '手部', 'waist': '腰部',
    'legs': '腿部', 'feet': '脚部', 'finger1': '手指 1', 'finger2': '手指 2',
    'trinket1': '饰品 1', 'trinket2': '饰品 2',
    'main': '主手 / 双手', 'off': '副手 / 盾牌', 'ranged': '远程 / 圣物',
}
# Display order for Gear Hall paperdoll & Top-10 browser
DISPLAY_SLOTS = [
    'head', 'neck', 'shoulder', 'back', 'chest', 'wrist',
    'hands', 'waist', 'legs', 'feet', 'finger1', 'finger2',
    'trinket1', 'trinket2', 'main', 'off', 'ranged',
]
# Base pool key for slots sharing the same item pool
POOL_SLOT = {
    'finger1': 'finger', 'finger2': 'finger',
    'trinket1': 'trinket', 'trinket2': 'trinket',
}

STAGES = [
    dict(id='p1', name='P1 团本毕业', short='P1 团本', lv=60,
         desc='60 级当前阶段毕业：海加尔峰、兽穴深处、奥妮克希亚、世界首领与顶级制造/声望'),
    dict(id='pre', name='60级 团本前', short='团本前', lv=60,
         desc='60 级进本前配装：5 人地下城、任务链奖励、专业制造、声望军需官与 PvP'),
    dict(id='lv50', name='50级 升级后期', short='50级', lv=50,
         desc='45–52 级阶段精选：沉没的神庙、玛拉顿、祖尔法拉克、任务与制造'),
    dict(id='lv40', name='40级 升级中后期', short='40级', lv=40,
         desc='35–42 级阶段精选：血色修道院、剃刀高地、奥达曼、任务与制造'),
    dict(id='lv30', name='30级 升级中期', short='30级', lv=30,
         desc='25–32 级阶段精选：诺莫瑞根、剃刀沼泽、暴风城监狱与血色初期'),
    dict(id='lv20', name='20级 升级初期', short='20级', lv=20,
         desc='15–22 级阶段精选：死亡矿井、哀嚎洞穴、影牙城堡与黑暗深渊'),
]
STAGE_IDS = [s['id'] for s in STAGES]

# Faction rewards are Gear Hall choices, not dungeon or character upgrade rankings.
PVP_STAGES = [
    dict(id=key, faction=side, name=f'60级 PvP · {name}', short=f'PvP {name}', lv=60,
         desc='优先本专精军装和军衔奖励，再按专精属性与耐力推荐战场声望装备。没有对应奖励的部位留空，可从全库补选。')
    for key, side, name in [('pvp', 'A', '联盟'), ('pvp_h', 'H', '部落')]
]
GEAR_STAGES = STAGES[:2] + PVP_STAGES + STAGES[2:]

CLASS_DEFS = [
    dict(id='WARRIOR', gi='Warrior', slug='warrior', name='战士', color='#c69b6d', bit=1,
         armorMax=4, armorPre40=3,
         mainSubs={0, 1, 4, 5, 6, 7, 8, 10, 13, 15},
         offSubs={0, 4, 7, 13, 15}, shield=True, heldOff=False, dw=True,
         rangedSubs={2, 3, 16, 18}, relicSub=0),
    dict(id='PALADIN', gi='Paladin', slug='paladin', name='圣骑士', color='#f48cba', bit=2,
         armorMax=4, armorPre40=3,
         mainSubs={0, 1, 4, 5, 6, 7, 8},
         offSubs=set(), shield=True, heldOff=True, dw=False,
         rangedSubs=set(), relicSub=7),
    dict(id='HUNTER', gi='Hunter', slug='hunter', name='猎人', color='#aad372', bit=4,
         armorMax=3, armorPre40=2,
         mainSubs={0, 1, 6, 7, 8, 10, 13, 15},
         offSubs={0, 7, 13, 15}, shield=False, heldOff=False, dw=True,
         rangedSubs={2, 3, 18}, relicSub=0),
    dict(id='ROGUE', gi='Rogue', slug='rogue', name='潜行者', color='#fff468', bit=8,
         armorMax=2, armorPre40=2,
         mainSubs={4, 7, 13, 15},
         offSubs={4, 7, 13, 15}, shield=False, heldOff=False, dw=True,
         rangedSubs={2, 3, 16, 18}, relicSub=0),
    dict(id='PRIEST', gi='Priest', slug='priest', name='牧师', color='#f0f4fa', bit=16,
         armorMax=1, armorPre40=1,
         mainSubs={4, 10, 15},
         offSubs=set(), shield=False, heldOff=True, dw=False,
         rangedSubs={19}, relicSub=0),
    dict(id='SHAMAN', gi='Shaman', slug='shaman', name='萨满祭司', color='#3b9eff', bit=64,
         armorMax=3, armorPre40=2,
         mainSubs={0, 1, 4, 5, 10, 13, 15},
         offSubs=set(), shield=True, heldOff=True, dw=False,
         rangedSubs=set(), relicSub=9),
    dict(id='MAGE', gi='Mage', slug='mage', name='法师', color='#3fc7eb', bit=128,
         armorMax=1, armorPre40=1,
         mainSubs={7, 10, 15},
         offSubs=set(), shield=False, heldOff=True, dw=False,
         rangedSubs={19}, relicSub=0),
    dict(id='WARLOCK', gi='Warlock', slug='warlock', name='术士', color='#9b8cff', bit=256,
         armorMax=1, armorPre40=1,
         mainSubs={7, 10, 15},
         offSubs=set(), shield=False, heldOff=True, dw=False,
         rangedSubs={19}, relicSub=0),
    dict(id='DRUID', gi='Druid', slug='druid', name='德鲁伊', color='#ff7c0a', bit=1024,
         armorMax=2, armorPre40=2,
         mainSubs={4, 5, 6, 10, 13, 15},
         offSubs=set(), shield=False, heldOff=True, dw=False,
         rangedSubs=set(), relicSub=8),
]
CLASS_BY_ID = {c['id']: c for c in CLASS_DEFS}
CLASS_BY_GI = {c['gi']: c for c in CLASS_DEFS}
CLASS_BY_SLUG = {c['slug']: c for c in CLASS_DEFS}

# Canonical 28 specs across all 9 classes
SPEC_DEFS: dict[str, list[dict]] = {
    'WARRIOR': [
        dict(id='Arms', name='武器', role='dps', tree=0, sg='arms', df='arms', dfLow=['warrior'], style='2h'),
        dict(id='Fury', name='狂怒', role='dps', tree=1, sg='fury', df='fury', dfLow=['warrior/pvp'], style='dw'),
        dict(id='Protection', name='防护', role='tank', tree=2, sg='tank', df='prot', dfLow=['warrior/tank'], style='shield'),
    ],
    'PALADIN': [
        dict(id='Holy', name='神圣', role='heal', tree=0, sg='holy', df='holy', dfLow=['paladin/holy'], style='caster_shield'),
        dict(id='Protection', name='防护', role='tank', tree=1, sg='prot', df='prot', dfLow=['paladin/tank'], style='shield'),
        dict(id='Retribution', name='惩戒', role='dps', tree=2, sg='ret', df='ret', dfLow=['paladin'], style='2h'),
    ],
    'HUNTER': [
        dict(id='BeastMastery', name='野兽控制', role='dps', tree=0, sg='bm', df='bm', dfLow=['hunter', 'hunter/bm'], style='2h_or_dw'),
        dict(id='Marksmanship', name='射击', role='dps', tree=1, sg='mm', df='mm', dfLow=['hunter', 'hunter/mm'], style='2h_or_dw'),
        dict(id='Survival', name='生存', role='dps', tree=2, sg='sv', df='surv', dfLow=['hunter/pvp', 'hunter'], style='2h_or_dw'),
    ],
    'ROGUE': [
        dict(id='Assassination', name='奇袭 / 刺杀', role='dps', tree=0, sg='assa', df='assa', dfLow=['rogue'], style='dw'),
        dict(id='Combat', name='战斗', role='dps', tree=1, sg='combat', df='combat', dfLow=['rogue'], style='dw'),
        dict(id='Subtlety', name='敏锐', role='dps', tree=2, sg='sub', df='sub', dfLow=['rogue/pvp', 'rogue'], style='dw'),
    ],
    'PRIEST': [
        dict(id='Discipline', name='戒律', role='heal', tree=0, sg='heal', df='disc', dfLow=['priest/heal', 'priest'], style='caster'),
        dict(id='Holy', name='神圣', role='heal', tree=1, sg='heal', df='holy', dfLow=['priest/heal', 'priest'], style='caster'),
        dict(id='Shadow', name='暗影', role='dps', tree=2, sg='shadow', df='shadow', dfLow=['priest', 'priest/shadow'], style='caster'),
    ],
    'SHAMAN': [
        dict(id='Elemental', name='元素', role='dps', tree=0, sg='ele', df='ele', dfLow=['shaman/ele', 'shaman'], style='caster_shield'),
        dict(id='Enhancement', name='增强', role='dps', tree=1, sg='enh', df='enh', dfLow=['shaman', 'shaman/enh'], style='2h'),
        dict(id='Restoration', name='恢复', role='heal', tree=2, sg='resto', df='resto', dfLow=['shaman/resto', 'shaman'], style='caster_shield'),
    ],
    'MAGE': [
        dict(id='Arcane', name='奥术', role='dps', tree=0, sg='arcane', df='arcane', dfLow=['mage'], style='caster'),
        dict(id='Fire', name='火焰', role='dps', tree=1, sg='fire', df='fire', dfLow=['mage'], style='caster'),
        dict(id='Frost', name='冰霜', role='dps', tree=2, sg='frost', df='frost', dfLow=['mage'], style='caster'),
    ],
    'WARLOCK': [
        dict(id='Affliction', name='痛苦', role='dps', tree=0, sg='aff', df='affli', dfLow=['warlock'], style='caster'),
        dict(id='Demonology', name='恶魔学识', role='dps', tree=1, sg='demo', df='demo', dfLow=['warlock'], style='caster'),
        dict(id='Destruction', name='毁灭', role='dps', tree=2, sg='destro', df='destro', dfLow=['warlock'], style='caster'),
    ],
    'DRUID': [
        dict(id='Balance', name='平衡', role='dps', tree=0, sg='balance', df='balance', dfLow=['druid/balance', 'druid'], style='caster'),
        dict(id='Feral', name='野性（猫）', role='dps', tree=1, sg='cat', df='cat', dfLow=['druid', 'druid/feral'], style='2h'),
        dict(id='Guardian', name='守护（熊）', role='tank', tree=1, sg='bear', df='bear', dfLow=['druid/tank', 'druid'], style='2h'),
        dict(id='Restoration', name='恢复', role='heal', tree=2, sg='resto', df='resto', dfLow=['druid/resto', 'druid'], style='caster'),
    ],
}

# Slot inventory_type mapping in ItemSparse/Item.db2
SLOT_INV_TYPES = {
    'head': {1},
    'neck': {2},
    'shoulder': {3},
    'back': {16},
    'chest': {5, 20},
    'wrist': {9},
    'hands': {10},
    'waist': {6},
    'legs': {7},
    'feet': {8},
    'finger': {11},
    'finger1': {11},
    'finger2': {11},
    'trinket': {12},
    'trinket1': {12},
    'trinket2': {12},
    'main': {13, 17, 21},
    'off': {13, 14, 22, 23},
    'ranged': {15, 25, 26, 28},
}

# Stat ID -> SpecGearData weight key(s)
STAT_ID_TO_KEY = {
    1: 'hp', 3: 'agi', 4: 'str', 5: 'int', 6: 'spi', 7: 'sta',
    12: 'def', 13: 'dodge', 14: 'parry', 15: 'block',
    16: 'hit', 17: 'hit', 18: 'shit',
    19: 'crit', 20: 'crit', 21: 'scrit',
    28: 'haste', 29: 'haste', 30: 'haste',
    31: 'hit', 32: 'crit', 36: 'haste', 37: 'expertise',
    38: 'ap', 39: 'rap', 41: 'heal', 42: 'spdmg',
    43: 'mp5', 45: 'sp', 46: 'hp5', 47: 'pen', 48: 'blockv', 50: 'armor',
    84: 'sd_holy', 85: 'sd_fire', 86: 'sd_nature',
    87: 'sd_frost', 88: 'sd_shadow', 89: 'sd_arcane',
}
# Rating stat IDs converted to % for scoring (matching Infinite 1.60.1 CombatRatings.txt fid=1391669)
RATING_DIVISORS = {
    12: 1.0, 13: 12.0, 14: 15.0, 15: 5.0,
    16: 10.0, 17: 10.0, 18: 10.0, 19: 14.0, 20: 14.0, 21: 14.0,
    28: 10.0, 29: 10.0, 30: 10.0, 31: 10.0, 32: 14.0, 36: 10.0, 37: 10.0,
}

# Raid keywords in gear_src indicating P1/raid-only drops (excluded from Pre-Raid & leveling)
RAID_SRC_KW = ('海加尔峰', '兽穴深处', '奥妮克希亚', '熔火之心', '黑翼之巢', '纳克萨玛斯', '安其拉', '祖尔格拉布', '团本', 'T1')
_PLACEHOLDER = re.compile(r'\b(?:qa|test|ph|dep|deprecated|placeholder)\b|测试|未使用|废弃|^物品 #', re.I)

# ---------- Native GearInsight GIGP1 & GIF2 Codecs ----------

_B36 = '0123456789abcdefghijklmnopqrstuvwxyz'


def _to_b36(n: int) -> str:
    n = max(0, int(n or 0))
    if n == 0:
        return '0'
    out = []
    while n:
        n, rem = divmod(n, 36)
        out.append(_B36[rem])
    return ''.join(reversed(out))


def _from_b36(s: str) -> int:
    s = (s or '').strip().lower()
    if not s or not re.fullmatch(r'[0-9a-z]+', s):
        return 0
    return int(s, 36)


def gigp_checksum(s: str) -> str:
    h = 5381
    for b in s.encode('utf-8'):
        h = (h * 33 + b) % 16777216
    return f'{h:06x}'


def _clean_plan_name(name: str) -> str:
    s = re.sub(r'[\x00-\x1f<>.\|\\]', '', str(name or '')).strip()
    return s[:24]


def encode_gigp1(cls: str, spec: str, slots: dict[str, int | dict], name: str = '') -> str:
    """Encode a 17-slot loadout into native GearInsight_Forever `GIGP1` plan code."""
    cls_u = str(cls or 'WARRIOR').upper()
    spec_s = str(spec or '')
    toks = []
    for sk in GIGP_SLOTS:
        v = slots.get(sk)
        if isinstance(v, dict):
            iid = int(v.get('itemId') or v.get('id') or 0)
            enc_id = int(v.get('enchantId') or 0)
        else:
            iid = int(v or 0)
            enc_id = 0
        if iid > 0:
            toks.append(_to_b36(iid) + (f'_{_to_b36(enc_id)}' if enc_id > 0 else ''))
        else:
            toks.append('')
    nm = _clean_plan_name(name)
    nm_b64 = base64.urlsafe_b64encode(nm.encode('utf-8')).decode('ascii').rstrip('=') if nm else ''
    body = f"GIGP1.{cls_u}.{spec_s}.{'-'.join(toks)}.{nm_b64}"
    return f'{body}.{gigp_checksum(body)}'


def decode_gigp1(code: str) -> dict:
    """Decode `GIGP1` plan code or GearInsight share URL into structured loadout."""
    s = (code or '').strip()
    if not s:
        raise ValueError('配装码不能为空')
    # Support GearInsight share URL (`?d=...&s=...`)
    m_url = re.search(r'[?&]d=([A-Za-z0-9_-]+).*?[?&]s=([0-9a-zA-Z._-]+)', s)
    if m_url:
        d_b64, s_part = m_url.group(1), m_url.group(2)
        pad = '=' * ((4 - len(d_b64) % 4) % 4)
        ident = json.loads(base64.urlsafe_b64decode(d_b64 + pad).decode('utf-8'))
        segs = s_part.split('.')
        if len(segs) < 5:
            raise ValueError('分享链接格式无效')
        gear_seg = segs[1]
        slots = _parse_gear_seg(gear_seg)
        return dict(
            format='url',
            cls=str(ident.get('cls') or 'WARRIOR').upper(),
            spec='',
            name=_clean_plan_name(ident.get('n') or '导入配装'),
            slots=slots,
        )
    if not s.startswith('GIGP1.'):
        raise ValueError('配装码应以 GIGP1. 开头（或为有效 JSON / 分享链接）')
    parts = s.split('.')
    if len(parts) != 6:
        raise ValueError('GIGP1 配装码段数错误（应为 6 段）')
    head = '.'.join(parts[:5])
    if gigp_checksum(head) != parts[5].lower():
        raise ValueError('GIGP1 配装码校验失败，请检查是否复制完整')
    cls_u = parts[1].upper()
    if cls_u not in CLASS_BY_ID:
        raise ValueError(f'未知职业: {cls_u}')
    spec_s = parts[2]
    slots = _parse_gear_seg(parts[3])
    nm = ''
    if parts[4]:
        pad = '=' * ((4 - len(parts[4]) % 4) % 4)
        try:
            nm = _clean_plan_name(base64.urlsafe_b64decode(parts[4] + pad).decode('utf-8', errors='replace'))
        except Exception:
            nm = ''
    return dict(format='GIGP1', cls=cls_u, spec=spec_s, name=nm or '导入配装', slots=slots)


def _parse_gear_seg(seg: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    toks = seg.split('-')
    for idx, sk in enumerate(GIGP_SLOTS):
        if idx >= len(toks) or not toks[idx]:
            continue
        raw = toks[idx]
        if '_' in raw:
            a, b = raw.split('_', 1)
            iid, eid = _from_b36(a), _from_b36(b)
        else:
            iid, eid = _from_b36(raw), 0
        if iid > 0:
            out[sk] = dict(itemId=iid, enchantId=eid)
    return out


def encode_gif2(cls_id: str, tree_ranks: list[list[int]]) -> str:
    c = CLASS_BY_ID.get(cls_id.upper())
    gi = c['gi'] if c else cls_id
    parts = [''.join(str(min(9, max(0, int(v)))) for v in tr) for tr in tree_ranks]
    return f"GIF2.{gi}.{'-'.join(parts)}"


def decode_gif2(code: str, fallback_cls: str = '') -> tuple[str, list[list[int]]]:
    s = re.sub(r'\s+', '', str(code or ''))
    if s.startswith('GIF2.'):
        parts = s.split('.', 2)
        if len(parts) != 3:
            raise ValueError('GIF2 配点码格式无效')
        c = CLASS_BY_GI.get(parts[1]) or CLASS_BY_ID.get(parts[1].upper())
        if not c:
            raise ValueError(f'未知职业: {parts[1]}')
        cls_id = c['id']
        body = parts[2]
    else:
        if not fallback_cls or fallback_cls.upper() not in CLASS_BY_ID:
            raise ValueError('请使用 GIF2.<职业>.<树1>-<树2>-<树3> 格式')
        cls_id = fallback_cls.upper()
        body = s
    trees = body.split('-')
    if len(trees) != 3 or not all(re.fullmatch(r'\d*', t) for t in trees):
        raise ValueError('天赋数字段格式无效（应为三系以 - 连接）')
    return cls_id, [[int(ch) for ch in t] for t in trees]


# ---------- Local Addon Data Parsers ----------

def _decode_df_cbor_lua(path: Path) -> dict:
    """Decode base64+zlib+CBOR entries inside DungeonsForeverGear Data_*.lua files."""
    out = {}
    if not path.is_file():
        return out
    txt = path.read_text(encoding='utf-8-sig', errors='replace')
    for k, b64 in re.findall(r'\["([^"]+)"\]\s*=\s*"([^"]+)"', txt):
        try:
            out[k] = enc._cbor_loads(zlib.decompress(base64.b64decode(b64)))
        except Exception:
            pass
    return out


def _parse_gi_bis_data() -> tuple[dict, dict, dict]:
    """Parse GearInsight_Forever/BisData.lua -> (curated[stage][cls][spec][slot], item_src, src_rows)."""
    curated: dict[str, dict] = {'p1': defaultdict(lambda: defaultdict(dict)),
                                'pre': defaultdict(lambda: defaultdict(dict))}
    item_src: dict[int, tuple[int, int, str]] = {}  # iid -> (src_idx, qty, flags)
    src_rows: dict[int, tuple[str, str]] = {}       # src_idx -> (how, zh_label)
    p = ADDONS / 'GearInsight_Forever' / 'BisData.lua'
    if not p.is_file():
        return curated, item_src, src_rows
    txt = p.read_text(encoding='utf-8-sig', errors='replace')
    _, sep, body = txt.partition('d = [==[')
    if not sep:
        return curated, item_src, src_rows
    body = body.partition(']==]')[0]
    for line in body.splitlines():
        if not line:
            continue
        c0 = line[0]
        if c0 in ('S', 'P') and len(line) > 2 and line[1] == '\t':
            cols = line.split('\t')
            if len(cols) < 5 or '/' not in cols[1]:
                continue
            gi_cls, spec_id = cols[1].split('/', 1)
            cdef = CLASS_BY_GI.get(gi_cls)
            if not cdef:
                continue
            stage = 'p1' if c0 == 'S' else 'pre'
            slot_map = curated[stage][cdef['id']][spec_id]
            for seg in cols[4:]:
                if '=' not in seg:
                    continue
                sk, vals = seg.split('=', 1)
                iids = []
                for tok in re.split(r'[;~]', vals):
                    tok = tok.strip()
                    if not tok:
                        continue
                    m = re.match(r'^(\d+)', tok)
                    if m:
                        iid = int(m.group(1))
                        if iid not in iids:
                            iids.append(iid)
                    # Also collect opposite-faction equivalent `:ID` so both factions have coverage
                    m2 = re.search(r':(\d+)', tok)
                    if m2:
                        iid2 = int(m2.group(1))
                        if iid2 not in iids:
                            iids.append(iid2)
                if iids:
                    slot_map[sk] = iids
        elif c0 == 'I':
            cols = line.split('\t')
            if len(cols) >= 2 and cols[0][1:].isdigit():
                iid = int(cols[0][1:])
                sr = cols[1]
                qty = 0
                if 'x' in sr:
                    sr_a, sr_b = sr.split('x', 1)
                    sidx = int(sr_a) if sr_a.isdigit() else 0
                    qty = int(sr_b) if sr_b.isdigit() else 0
                else:
                    sidx = int(sr) if sr.isdigit() else 0
                flags = cols[2] if len(cols) > 2 else ''
                item_src[iid] = (sidx, qty, flags)
        elif c0 == 'R':
            cols = line.split('\t')
            if len(cols) >= 3 and cols[0][1:].isdigit():
                src_rows[int(cols[0][1:])] = (cols[1], cols[2])
    return curated, item_src, src_rows


def _class_enchants(con, enchants):
    """Resolve class-guide spells, scrolls, teaching formulas and quest turn-ins."""
    path = ADDONS / 'DungeonsForeverClass' / 'Core' / 'Data' / 'Data_ClassEnchant.lua'
    slots = enc._parse_lua_var(path, 'ns.ClassEnchantSlot =')
    guide = enc._parse_lua_var(path, 'ns.ClassEnchantGuide =')
    if not isinstance(slots, dict):
        return {}
    # Infinite 1.60.1 ItemEffect + SpellEffect (effect 53) applications missing
    # from the WCL top-three table. Keep these out of WCL adoption statistics.
    for sid, eid, iid, formula, effect in (
        (1219577, 7659, 273598, 274391, '智力 +9'),
        (1219578, 7660, 273599, 274392, '精神 +12'),
        (1219581, 7663, 273602, 274395, '耐力 +12'),
        (1248459, 8208, 273612, 249475, '治疗法术 +8，伤害法术 +3'),
        (1248599, 7656, 273620, 249524, '敏捷 +9'),
        (1248640, 2563, 273623, 274398, '力量 +15'),
        (1254742, 8482, 252436, 0, '法术强度 +2，护甲 +16'),
    ):
        item = con.execute('SELECT name FROM items WHERE id=?', (iid,)).fetchone()
        if item:
            enchants.setdefault(sid, dict(spellId=sid, enchantId=eid, effect=effect, name=item['name'],
                                          itemId=iid, scrollId=iid if formula else 0, formulaId=formula))
    by_item = {iid: sid for sid, ed in enchants.items() for iid in (ed['itemId'], ed['formulaId']) if iid}
    guide = leveling._as_dict(guide)
    for group in guide.get('groups', []):
        for req in group.get('items', []):
            for iid in req.get('mids', []):
                if iid not in by_item:
                    continue
                mats = []
                for mid, qty in [[req['sid'], 1], *req['mats']]:
                    m = con.execute('SELECT name,bonding FROM items WHERE id=?', (mid,)).fetchone()
                    mats.append(dict(id=mid, name=m['name'] if m else f'物品 #{mid}', qty=qty,
                                     bound=bool(m and m['bonding'] in (1, 4)),
                                     source=guide.get('mats', {}).get(mid, {}).get('src', '')))
                enchants[by_item[iid]].update(questMats=mats, questFee=req.get('fee', 0))
    recommendations = {}
    for key, by_slot in slots.items():
        picks = {}
        for slot, entry in by_slot.items():
            sid = entry.get('spell') or by_item.get(entry.get('item'))
            if sid == 1254966:  # Crafting spell for the kit, not the on-use spell.
                sid = by_item.get(252487)
            if sid in enchants:
                picks[slot] = sid
        recommendations[key] = picks
    return recommendations


def _parse_gi_enchants() -> tuple[dict, dict]:
    """Parse GearInsight_Forever_Bis/EnchantData.lua -> (by_spec[cls][spec][slot], ench_dict)."""
    by_spec: dict = defaultdict(lambda: defaultdict(dict))
    ench_dict: dict[int, dict] = {}
    guides: dict[int, list[str]] = {}
    p = ADDONS / 'GearInsight_Forever_Bis' / 'EnchantData.lua'
    if not p.is_file():
        return by_spec, ench_dict
    txt = p.read_text(encoding='utf-8-sig', errors='replace')
    _, sep, body = txt.partition('d = [==[')
    if not sep:
        return by_spec, ench_dict
    body = body.partition(']==]')[0]
    for line in body.splitlines():
        if not line:
            continue
        if line.startswith('N\t'):
            cols = line.split('\t')
            if len(cols) < 6 or '/' not in cols[1]:
                continue
            gi_cls, spec_id = cols[1].split('/', 1)
            cdef = CLASS_BY_GI.get(gi_cls)
            if not cdef:
                continue
            smap = by_spec[cdef['id']][spec_id]
            for seg in cols[5:]:
                if '=' not in seg or ':' not in seg:
                    continue
                sk, rest = seg.split('=', 1)
                tot_s, _, pairs_s = rest.partition(':')
                tot = int(tot_s) if tot_s.isdigit() else 0
                entries = []
                for tok in pairs_s.split(';'):
                    if ',' not in tok:
                        continue
                    sp_s, cnt_s = tok.split(',', 1)
                    if sp_s.isdigit() and cnt_s.isdigit():
                        cnt = int(cnt_s)
                        pct = round(cnt * 100.0 / tot, 1) if tot > 0 else 0.0
                        entries.append([int(sp_s), cnt, pct])
                if entries:
                    smap[sk] = entries
        elif line.startswith('P') and len(line) > 2 and line[1].isdigit():
            cols = line.split('\t')
            if len(cols) >= 5 and cols[0][1:].isdigit():
                sp_id = int(cols[0][1:])
                enc_id = int(cols[1]) if cols[1].isdigit() else 0
                eff = cols[3].strip()
                nm = cols[4].strip()
                # A teaching formula, an applied scroll and a kit are separate
                # products. Never quote the formula as a single application.
                formula, scroll, kit = (int(cols[i]) if len(cols) > i and cols[i].isdigit() else 0
                                        for i in (5, 6, 7))
                prof = cols[8].strip() if len(cols) > 8 else ''
                ench_dict[sp_id] = dict(
                    spellId=sp_id, enchantId=enc_id, effect=eff, name=nm,
                    itemId=scroll or kit, formulaId=formula, scrollId=scroll, prof=prof,
                )
        elif line.startswith('G') and len(line) > 2 and line[1].isdigit():
            cols = line.split('\t')
            if len(cols) >= 3 and cols[0][1:].isdigit():
                sp_id = int(cols[0][1:])
                # Alternating zh, en pairs starting at col 2
                steps = [cols[i].strip() for i in range(2, len(cols), 2) if cols[i].strip()]
                if steps:
                    guides[sp_id] = steps
    for sp_id, steps in guides.items():
        if sp_id in ench_dict:
            ench_dict[sp_id]['guide'] = steps
    return by_spec, ench_dict


def _parse_spec_gear_data() -> tuple[dict, dict]:
    """Parse GearInsight_Forever/SpecGearData.lua -> (weights[cls][sg_key], item_stats[iid])."""
    weights: dict[str, dict[str, dict[str, float]]] = defaultdict(dict)
    st_map: dict[int, dict[str, float]] = {}
    p = ADDONS / 'GearInsight_Forever' / 'SpecGearData.lua'
    if not p.is_file():
        return weights, st_map
    raw = enc._parse_lua_var(p, 'ns.SpecGearData =')
    if not isinstance(raw, dict):
        return weights, st_map
    specs_tbl = raw.get('specs')
    if isinstance(specs_tbl, dict):
        for gi_cls, slist in specs_tbl.items():
            cdef = CLASS_BY_GI.get(gi_cls)
            if not cdef:
                continue
            for sp in leveling._as_list(slist):
                if isinstance(sp, dict) and sp.get('k') and isinstance(sp.get('w'), dict):
                    weights[cdef['id']][str(sp['k'])] = {
                        str(k): float(v) for k, v in sp['w'].items() if isinstance(v, (int, float))
                    }
    st_tbl = raw.get('st')
    if isinstance(st_tbl, dict):
        for iid, sm in st_tbl.items():
            if isinstance(iid, int) and isinstance(sm, dict):
                st_map[iid] = {str(k): float(v) for k, v in sm.items() if isinstance(v, (int, float))}
    return weights, st_map


def _parse_gi_stat_thr() -> dict:
    """Parse GearInsight_Forever_StatThr/StatThrData.lua -> WCL top-10 gear stat thresholds per spec."""
    p = ADDONS / 'GearInsight_Forever_StatThr' / 'StatThrData.lua'
    if not p.is_file():
        return {}
    raw = enc._parse_lua_var(p, 'ns.StatThrData =')
    if not isinstance(raw, dict):
        return {}
    specs_out: dict[str, dict[str, dict]] = {}
    specs_tbl = raw.get('specs')
    if isinstance(specs_tbl, dict):
        for gi_cls, slist in specs_tbl.items():
            cdef = CLASS_BY_GI.get(gi_cls)
            if not cdef:
                continue
            cls_map: dict[str, dict] = {}
            for sp in leveling._as_list(slist):
                if not isinstance(sp, dict) or not sp.get('s'):
                    continue
                sid = str(sp['s'])
                stats = []
                for m in re.finditer(r'(\w+):([\d.]+):([\d.]+):([\d.]+)', str(sp.get('st') or '')):
                    stats.append(dict(
                        k=m.group(1),
                        avg=float(m.group(2)),
                        lo=float(m.group(3)),
                        hi=float(m.group(4)),
                    ))
                schools = [x.strip() for x in str(sp.get('sc') or '').split(',') if x.strip()]
                cls_map[sid] = dict(
                    n=int(sp.get('n') or 0),
                    top=int(sp.get('top') or 10),
                    caster=bool(sp.get('c')),
                    schools=schools,
                    stats=stats,
                )
            if cls_map:
                specs_out[cdef['id']] = cls_map
    return dict(
        meta={k: raw.get(k) for k in ('from', 'to', 'reports', 'players', 'kind') if k in raw},
        specs=specs_out,
    )


def _parse_df_bis_extras():
    """Parse DungeonsForeverGear presets, ranks, blocklist, era exclusions, class locks, and Lv20/30 BiS."""
    d_pre = _decode_df_cbor_lua(ADDONS / 'DungeonsForeverGear' / 'Core' / 'Data' / 'Data_BisPreset.lua')
    d_rk = _decode_df_cbor_lua(ADDONS / 'DungeonsForeverGear' / 'Core' / 'Data' / 'Data_BisRank.lua')
    d_cls = _decode_df_cbor_lua(ADDONS / 'DungeonsForeverGear' / 'Core' / 'Data' / 'Data_GearCls.lua')

    bis_block = {int(k) for k, v in (d_pre.get('BisBlock') or {}).items() if v}
    bis_src_fix = {int(k): str(v) for k, v in (d_pre.get('BisSrcFix') or {}).items() if v}
    bis_presets = d_pre.get('BisPreset') or []
    bis_rank = d_rk.get('BisRank') or {}
    gear_cls = {int(k): int(v) for k, v in (d_cls.get('GearCls') or {}).items() if isinstance(v, int)}
    gear_uni = {int(k) for k, v in (d_cls.get('GearUni') or {}).items() if v}

    gmeta = enc._load_toc_meta(ADDONS / 'DungeonsForeverGear' / 'DungeonsForeverGear.toc')
    bis_era = enc._toc_cbor(gmeta, 'X-DFG-BISERA-ALL', compressed=True) or {}
    unavail_ids = {int(k) for k, v in bis_era.items()
                   if str(v) in ('aq40', 'naxx', 'bwl', 'zg', 'aq20', 'unavail')}
    bis_quest_cls = enc._toc_cbor(gmeta, 'X-DFG-BISQUEST-ALL', compressed=True) or {}
    for k, v in bis_quest_cls.items():
        if isinstance(v, int) and v > 0:
            gear_cls.setdefault(int(k), v)

    # Parse X-DFG-BISLO (Pre-Raid curated BiS per class/spec/slot)
    bis_pre_slots: dict[str, dict[str, dict[str, list[int]]]] = defaultdict(lambda: defaultdict(dict))
    raw_lo = enc._toc_stored(gmeta, 'X-DFG-BISLO')
    if raw_lo:
        try:
            txt = zlib.decompress(base64.b64decode(raw_lo)).decode('utf-8', 'replace')
            _, sep, rest = txt.partition('ns.BisPre =')
            if sep:
                idx = rest.find('{')
                if idx >= 0:
                    bp = leveling.parse_lua(rest, idx)[0]
                    for cl in leveling._as_list(bp.get('classes') if isinstance(bp, dict) else []):
                        cdef = CLASS_BY_SLUG.get(str(cl.get('slug', '')).lower())
                        if not cdef:
                            continue
                        for sp in leveling._as_list(cl.get('specs')):
                            dfk = str(sp.get('key', ''))
                            sl_tbl = sp.get('slots')
                            if isinstance(sl_tbl, dict):
                                for sk, entries in sl_tbl.items():
                                    ids = []
                                    for e in leveling._as_list(entries):
                                        iid = e[0] if isinstance(e, list) and e else e
                                        if isinstance(iid, int) and iid > 0 and iid not in ids:
                                            ids.append(iid)
                                    if ids:
                                        bis_pre_slots[cdef['id']][dfk][str(sk)] = ids
        except Exception:
            pass

    # Parse Lv 20 & Lv 30 curated BiS from DungeonsForeverGear.toc
    low_bis: dict[str, dict[str, dict[str, dict[str, list[int]]]]] = {
        'lv20': defaultdict(lambda: defaultdict(lambda: defaultdict(list))),
        'lv30': defaultdict(lambda: defaultdict(lambda: defaultdict(list))),
    }
    skel = enc._toc_cbor(gmeta, 'X-DFG-BISD-SKELETON', compressed=True)
    if isinstance(skel, dict) and isinstance(skel.get('levels'), dict):
        slot_norm = {'two-hand': 'main', 'main-hand': 'main', 'one-hand': 'main',
                     'off-hand': 'off', 'shield': 'off', 'relic': 'ranged',
                     'finger2': 'finger', 'trinket2': 'trinket'}
        for lv_str, st_key in (('20', 'lv20'), ('30', 'lv30')):
            for c_ent in skel['levels'].get(lv_str) or []:
                cdef = CLASS_BY_SLUG.get(str(c_ent.get('slug', '')).lower())
                if not cdef:
                    continue
                for sp in c_ent.get('specs') or []:
                    skey = str(sp.get('key', ''))
                    pref = f"X-DFG-BISD-X-DFG-BISS-{sp.get('__lv')}-{sp.get('__cls')}-{sp.get('__specKey')}-"
                    for tk in gmeta:
                        if tk.startswith(pref) and not re.search(r'-\d+$', tk):
                            raw_sk = tk[len(pref):]
                            nsk = slot_norm.get(raw_sk, raw_sk)
                            val = enc._toc_cbor(gmeta, tk, compressed=True)
                            if isinstance(val, list):
                                for ent in val:
                                    iid = ent[0] if isinstance(ent, list) and ent else ent
                                    if isinstance(iid, int) and iid > 0:
                                        lst = low_bis[st_key][cdef['id']][skey][nsk]
                                        if iid not in lst:
                                            lst.append(iid)

    return dict(
        bis_block=bis_block, bis_src_fix=bis_src_fix, bis_presets=bis_presets,
        bis_rank=bis_rank, gear_cls=gear_cls, gear_uni=gear_uni,
        unavail_ids=unavail_ids, bis_pre_slots=bis_pre_slots, low_bis=low_bis,
    )


def _extract_spell_icons_from_casc() -> dict[int, int]:
    """Read SpellMisc.db2 (FID 1003144) -> {spell_id: icon_fid} for all talent icons."""
    sp_icons: dict[int, int] = {}
    wowdb_dir = BASE / 'vendor' / 'wowdb'
    if not (ROOT / 'Data').is_dir() or not wowdb_dir.is_dir():
        return sp_icons
    try:
        if str(wowdb_dir) not in sys.path:
            sys.path.insert(0, str(wowdb_dir))
        from backend.casc_reader import CASCStorage
        from backend.db2_parser import parse_wdc_db2
        from backend.schema import DB2_FILE_DATA_IDS
        DB2_FILE_DATA_IDS['SpellMisc.db2'] = 1003144
        casc = CASCStorage(ROOT / 'Data', ROOT, product='wowf', logger=lambda *a: None)
        casc.open()
        raw = casc.extract_db2_by_fid(1003144)
        if raw:
            tbl = parse_wdc_db2(raw)
            for rid, flds in tbl.records:
                sid = tbl.relationships.get(rid)
                if sid and len(flds) > 10 and isinstance(flds[10], int) and flds[10] > 0:
                    sp_icons[int(sid)] = int(flds[10])
    except Exception:
        pass
    return sp_icons


def _parse_effect_stats(effects: list) -> dict[str, float]:
    """Extract numeric combat stats from resolved Chinese green item effect strings."""
    out: dict[str, float] = defaultdict(float)
    for ef in effects:
        txt = ef[1] if isinstance(ef, list) and len(ef) >= 2 else str(ef)
        if not txt:
            continue
        m = re.search(r'伤害和治疗效果[，,]?最多(\d+)', txt)
        if m:
            out['sp'] += float(m.group(1))
        m = re.search(r'造成的治疗效果提高最多(\d+)点(?:[，,]?伤害提高最多(\d+)点)?', txt)
        if m:
            out['heal'] += float(m.group(1))
            if m.group(2):
                out['spdmg'] += float(m.group(2))
        else:
            m = re.search(r'法术和魔法效果(?:所造成的|的)治疗效果(?:提高)?[，,]?最多(\d+)', txt)
            if m:
                out['heal'] += float(m.group(1))
            m2 = re.search(r'法术和魔法效果所造成的伤害提高最多(\d+)', txt)
            if m2:
                out['spdmg'] += float(m2.group(1))
        for sch, key in (('暗影', 'sd_shadow'), ('火焰', 'sd_fire'), ('冰霜', 'sd_frost'),
                         ('奥术', 'sd_arcane'), ('自然', 'sd_nature'), ('神圣', 'sd_holy')):
            m = re.search(rf'{sch}法术和效果所造成的伤害(?:提高)?[，,]?最多(\d+)', txt)
            if m:
                out[key] += float(m.group(1))
        m = re.search(r'\+?(\d+)\s*点?(?:近战)?攻击强度', txt)
        if m and '远程' not in txt[:m.start()]:
            out['ap'] += float(m.group(1))
        m = re.search(r'远程攻击强度提高(\d+)', txt)
        if m:
            out['rap'] += float(m.group(1))
        m = re.search(r'每5秒(?:回复|恢复)(\d+)点?法力', txt)
        if m:
            out['mp5'] += float(m.group(1))
        m = re.search(r'法术(?:造成)?爆击的?几率提高(\d+(?:\.\d+)?)%', txt)
        if m:
            out['scrit'] += float(m.group(1))
        else:
            m = re.search(r'(?:近战|远程|所有攻击)?(?:造成)?爆击的?几率提高(\d+(?:\.\d+)?)%', txt)
            if m:
                out['crit'] += float(m.group(1))
        m = re.search(r'法术命中(?:敌人的)?几率提高(\d+(?:\.\d+)?)%', txt)
        if m:
            out['shit'] += float(m.group(1))
        else:
            m = re.search(r'命中(?:几率|率)提高(\d+(?:\.\d+)?)%', txt)
            if m:
                out['hit'] += float(m.group(1))
        m = re.search(r'防御(?:技能)?提高(\d+)', txt)
        if m:
            out['def'] += float(m.group(1))
        m = re.search(r'躲闪(?:攻击的)?几率提高(\d+(?:\.\d+)?)%', txt)
        if m:
            out['dodge'] += float(m.group(1))
        m = re.search(r'招架(?:攻击的)?几率提高(\d+(?:\.\d+)?)%', txt)
        if m:
            out['parry'] += float(m.group(1))
        m = re.search(r'格挡(?:攻击的)?几率提高(\d+(?:\.\d+)?)%', txt)
        if m:
            out['block'] += float(m.group(1))
        m = re.search(r'盾牌的?格挡值提高(\d+)', txt)
        if m:
            out['blockv'] += float(m.group(1))
        m = re.search(r'(?:猎豹|熊|枭兽).*?攻击强度提高(\d+)', txt)
        if m:
            out['fap'] += float(m.group(1))
    return out


def _stat_key(key, w):
    if key in ('crit', 'hit') and key not in w and 's' + key in w:
        return 's' + key
    return key


def _passive_stats(effects):
    # Temporary and conditional bonuses use their spec equivalents instead.
    conditional = ('击中时', '被击中', '有几率', '可能', '有时', '持续', '对亡灵', '对恶魔',
                   '副手攻击', '宠物的', '在废土区域', '闪电箭的')
    return _parse_effect_stats([ef for ef in effects if ef[0] == '装备'
                                and not any(kw in ef[1] for kw in conditional)])


def _item_points(item, w, sg_st, cdef, sdef, slot, *, pvp=False):
    """Return uncapped points and the hit percentage already included in them."""
    sc = 0.0
    hit = 0.0
    dk = 'dps_r' if slot == 'ranged' or item['inv_type'] in (15, 25, 26) else 'dps_m'
    if item['stats'] or item['eff_stats'] or item['armor'] or item['dps']:
        sc = item['armor'] * w.get('armor', 0) + item['dps'] * w.get(dk, 0)
        numeric = ((STAT_ID_TO_KEY.get(k), v / RATING_DIVISORS.get(k, 1)) for k, v in item['stats'])
        stats = chain(numeric, item['eff_stats'].items())
    else:
        stats = (sg_st or {}).items()
    for key, value in stats:
        key = dk if key == 'dps' else _stat_key(key, w)
        if key in ('hit', 'shit') and key in w:
            hit += value
        else:
            sc += value * w.get(key, 0)
    # Slight preference for weapon style matching spec (e.g. 2H for Arms/Ret/Enh, slow 1H for Combat)
    if slot == 'main':
        style = sdef['style']
        if style == '2h' and item['inv_type'] == 17:
            sc *= 1.18
        elif style in ('dw', 'shield') and item['inv_type'] in (13, 21):
            sc *= 1.15
    # Slight penalty for wearing lower armor class on tanks/melee (plate/mail)
    if slot in ('head', 'shoulder', 'chest', 'wrist', 'hands', 'waist', 'legs', 'feet'):
        if sdef['role'] == 'tank' and item['class_id'] == 4 and item['subclass_id'] < cdef['armorMax']:
            sc *= 0.82
    # Keep hit separate from style multipliers so a capped point is worth zero.
    sc += hit * (w.get('hit') or w.get('shit', 0))
    # Preserve the PvP utility fallback for insignias. In PvE an unvalued
    # effect must not outscore real stats just because it has tooltip text.
    if pvp and sc <= 0 and slot in ('trinket', 'ranged'):
        sc = item['ilvl'] * 0.4 + item['quality'] * 3.0 + (8.0 if item['effects'] else 0.0)
    else:
        sc += item['ilvl'] * 0.12 + item['quality'] * 0.8
    return sc, hit


_DF_STATS = {
    'STAMINA': 'sta', 'STRENGTH': 'str', 'AGILITY': 'agi', 'INTELLECT': 'int', 'SPIRIT': 'spi',
    'ATTACK_POWER': 'ap', 'RANGED_ATTACK_POWER': 'rap', 'SPELL_POWER': 'sp',
    'SPELL_DAMAGE_DONE': 'spdmg', 'SPELL_HEALING_DONE': 'heal', 'HOLY_SPELL_POWER': 'sd_holy',
    'MANA_REGENERATION': 'mp5', 'HIT_PCT': 'hit', 'CRIT_PCT': 'crit', 'BLOCK_PCT': 'block',
    'DEFENSE_SKILL_RATING': 'def', 'ARMOR_BONUS': 'armor', 'EXPERTISE_PCT': 'expertise',
}


def _bonus_points(stats, w):
    return sum(v * w.get(_stat_key(_DF_STATS.get(k), w), 0) for k, v in stats.items())


def _hit_caps(cdef, spec, w, data):
    """Level 60 DungeonsForeverGear caps minus the spec's assumed talent hit."""
    key = cdef['slug'] + ':' + spec['df']
    talent = data.get('talentHit', {}).get(key, {})
    if w.get('shit'):
        return (17 - talent.get('spell', 0),)
    if not w.get('hit'):
        return ()
    if cdef['id'] == 'HUNTER':
        return (8 - talent.get('ranged', 0),)
    melee = 8 - talent.get('melee', 0)
    if spec['style'] == 'dw':
        return melee, 27 - talent.get('white', 0)
    if cdef['id'] in ('PALADIN', 'SHAMAN'):
        return melee, 17 - talent.get('spell', 0)
    return (melee,)


class _Candidate(NamedTuple):
    iid: int
    ilvl: int
    inv: int
    tag: str
    points: float
    hit: float
    proc: float
    set_id: int


class _BisScoring:
    def __init__(self, cdef, spec, w, data, unique):
        self.weight = w.get('hit') or w.get('shit', 0)
        self.caps = _hit_caps(cdef, spec, w, data)
        self.set_of = data.get('setOf', {})
        self.unique = unique
        self.effects = {}
        self.sets = {}
        for iid, row in data.get('effects', {}).items():
            effect = row.get(cdef['id'], {}).get(spec['df'])
            if effect:
                self.effects[iid] = {hand: _bonus_points(stats, w) for hand, stats in effect.items()}
        for sid, row in data.get('sets', {}).items():
            tiers = row.get(cdef['id'], {}).get(spec['df'])
            if tiers:
                # Each tier already includes all earlier bonuses.
                self.sets[sid] = [(n, _bonus_points(st, w), st.get('HIT_PCT', 0))
                                  for n, st in sorted(tiers.items(), reverse=True)]

    def candidate(self, it, slot, tag, points, hit):
        effects = self.effects.get(it['id'], {})
        proc = effects.get('o') if slot == 'off' else None
        if proc is None:
            proc = effects.get('s', 0)
        return _Candidate(it['id'], it['ilvl'], it['inv_type'], tag, points, hit, proc,
                          self.set_of.get(it['id'], it['set_id']))

    def tier(self, sid, count):
        for n, points, hit in self.sets.get(sid, ()):
            if count >= n:
                return points, hit
        return 0, 0

    def context(self, others):
        counts = Counter(it.set_id for it in others if it.set_id in self.sets)
        hit = sum(it.hit for it in others)
        hit += sum(self.tier(sid, n)[1] for sid, n in counts.items())
        return counts, hit

    def score(self, item, ctx):
        if ctx is None:
            return round(item.points + item.proc, 2), 0, 0
        counts, hit = ctx
        bonus = extra_hit = 0
        if item.set_id in self.sets:
            n = counts[item.set_id]
            before, old_hit = self.tier(item.set_id, n)
            after, new_hit = self.tier(item.set_id, n + 1)
            bonus, extra_hit = after - before, new_hit - old_hit
        # Dual wield and hybrid specs retain half weight until their second cap.
        lost = 0
        if self.caps and (item.hit or extra_hit):
            lost = self.weight * sum(max(0, item.hit + extra_hit - max(0, cap - hit))
                                     for cap in self.caps) / len(self.caps)
        return round(item.points + item.proc + bonus - lost, 2), bonus, lost

    def rank(self, pools, stage):
        """Re-evaluate each slot against the other default picks until stable."""
        picks = {}
        ranked = {}
        at_cap = stage in ('p1', 'pre')
        for _ in range(12 if at_cap else 1):
            previous = picks.copy()
            for slot, candidates in pools.items():
                paired = slot in ('finger', 'trinket')
                others = [it for key, group in picks.items() if key != slot for it in group]
                ctx = two_hand_ctx = self.context(others) if at_cap else None
                if at_cap and slot == 'main' and picks.get('off'):
                    two_hand_ctx = self.context([it for key, group in picks.items()
                                                if key not in ('main', 'off') for it in group])
                partners = picks.get(slot, ()) if paired else ()
                # Rings and trinkets share a list. Keep the best other item
                # equipped without ever evaluating a candidate against itself.
                with_partner = [self.context(others + [it]) for it in partners]
                rows = []
                for it in candidates:
                    ref = two_hand_ctx if it.inv == 17 else ctx
                    if with_partner:
                        idx = int(it.iid == partners[0].iid)
                        if idx < len(with_partner):
                            ref = with_partner[idx]
                    score, bonus, lost = self.score(it, ref)
                    rows.append((score, it, bonus, lost))
                rows.sort(key=lambda row: (-row[0], -row[1].ilvl, row[1].iid))
                ranked[slot] = rows
                picks[slot] = tuple(row[1] for row in rows[:2 if paired else 1])
                if slot == 'off' and picks.get('main'):
                    main = picks['main'][0]
                    if main.inv == 17:
                        picks[slot] = ()
                    elif main.iid in self.unique:
                        picks[slot] = tuple(row[1] for row in rows if row[1].iid != main.iid)[:1]
            if picks == previous:
                break
        return ranked


def _item_eligible(item: dict, cdef: dict, sdef: dict, slot: str, stage: str,
                   gear_cls: dict[int, int], set_class_lock: dict[int, str],
                   block_ids: set[int], unavail_ids: set[int], raid_item_ids: set[int]) -> bool:
    iid = item['id']
    if iid in block_ids or iid in unavail_ids:
        return False
    nm = item['name']
    if not nm or _PLACEHOLDER.search(nm):
        return False

    # Class lock check (GearCls bitmask + item set class ownership)
    cmask = gear_cls.get(iid, 0)
    if cmask > 0 and not (cmask & cdef['bit']):
        return False
    scls = set_class_lock.get(item['set_id'], '')
    if scls and scls != cdef['id']:
        return False

    # Slot inventory_type check
    inv = item['inv_type']
    if inv not in SLOT_INV_TYPES.get(slot, set()):
        return False

    # Armor / Weapon proficiency check
    cls_id, sub_id = item['class_id'], item['subclass_id']
    pre40 = stage in ('lv20', 'lv30') or (stage == 'dungeon' and (item['req_lv'] or item['ilvl']) < 40)
    max_armor = cdef['armorPre40'] if pre40 else cdef['armorMax']
    if slot in ('head', 'shoulder', 'chest', 'wrist', 'hands', 'waist', 'legs', 'feet'):
        if cls_id != 4 or sub_id not in (1, 2, 3, 4) or sub_id > max_armor:
            return False
        # Pure cloth users only cloth; melee DPS/tanks shouldn't auto-pick cloth unless caster/healer
        if sdef['role'] in ('tank',) and sub_id < max_armor:
            return False
        if sdef['style'] in ('2h', 'dw', '2h_or_dw') and cdef['id'] in ('WARRIOR', 'PALADIN', 'HUNTER', 'ROGUE', 'SHAMAN') and sub_id == 1:
            return False
    elif slot == 'back':
        if cls_id != 4 or inv != 16:
            return False
    elif slot in ('neck', 'finger', 'trinket'):
        if cls_id != 4:
            return False
    elif slot == 'main':
        if cls_id != 2 or sub_id not in cdef['mainSubs']:
            return False
        style = sdef['style']
        if style == '2h' and inv != 17:
            return False
        if style in ('dw', 'shield') and inv == 17:
            return False
    elif slot == 'off':
        style = sdef['style']
        if stage in ('dungeon', 'pvp') and style == '2h':
            return False
        if style == 'shield':
            if not (cls_id == 4 and sub_id == 6):
                return False
        elif style == 'dw' or (style == '2h_or_dw' and cdef['dw']):
            if not (cls_id == 2 and inv in (13, 22) and sub_id in cdef['offSubs']):
                return False
        elif style == 'caster_shield':
            if not (cls_id == 4 and (sub_id == 6 or inv == 23)):
                return False
        elif style == 'caster':
            if not (cls_id == 4 and inv == 23):
                return False
        else:
            # 2H specs (Arms/Ret/Enh/Feral/Guardian) only allow shield/held-offhand if class supports it
            if cdef['shield'] and cls_id == 4 and sub_id == 6:
                pass
            elif cdef['heldOff'] and cls_id == 4 and inv == 23:
                pass
            else:
                return False
    elif slot == 'ranged':
        if cdef['relicSub']:
            if not (cls_id == 4 and inv == 28 and sub_id == cdef['relicSub']):
                return False
        else:
            if not (cls_id == 2 and sub_id in cdef['rangedSubs']):
                return False

    # Stage level & raid gating
    ilvl = item['ilvl']
    req = item['req_lv']
    is_raid_drop = (iid in raid_item_ids) or any(kw in item['gear_src'] for kw in RAID_SRC_KW)
    if stage == 'pvp':
        # The rank 2 control-break trinket has item level 1.
        if req > 60 or (ilvl < 60 and slot != 'trinket'):
            return False
    elif stage == 'p1':
        if ilvl < 45 and slot not in ('trinket', 'ranged'):
            return False
        if req > 60 or ilvl > 85:
            return False
    elif stage == 'pre':
        if is_raid_drop:
            return False
        if ilvl >= 68 or req > 60:
            return False
        if ilvl < 45 and slot not in ('trinket', 'ranged'):
            return False
    elif stage == 'lv50':
        if is_raid_drop or req > 50 or req <= 10 or ilvl > 56 or ilvl < 38:
            return False
    elif stage == 'lv40':
        if is_raid_drop or req > 40 or req <= 10 or ilvl > 46 or ilvl < 28:
            return False
    elif stage == 'lv30':
        if is_raid_drop or item['quality'] >= 4 or req > 30 or req <= 5 or ilvl > 36 or ilvl < 20:
            return False
    elif stage == 'lv20':
        if is_raid_drop or item['quality'] >= 4 or req > 20 or ilvl > 26 or ilvl < 12:
            return False
        if req <= 1 and item['quality'] >= 3:
            return False
    # Exclude Infinite Lv-1 transmog/placeholder epic copies from all auto-scoring
    if item['quality'] >= 4 and req <= 5 and slot not in ('trinket', 'ranged'):
        return False
    # Require obtainable source or reasonable quality (>=2) for non-curated auto-scoring
    if item['quality'] < 2:
        return False
    if stage in ('p1', 'pre') and not (item['has_src'] or item['gear_src'] or item['quality'] >= 3):
        return False
    return True


def _pvp_slots(candidates, gear, df, set_locks, cdef, spec, weights, item_stats):
    w = dict(weights.get(cdef['id'], {}).get(spec['sg'], {}))
    w['sta'] = max(1.0, w.get('sta', 0))
    pools = defaultdict(list)
    for iid, (priority, tag) in candidates.items():
        it = gear.get(iid)
        if not it:
            continue
        for slot, types in SLOT_INV_TYPES.items():
            if slot in POOL_SLOT or it['inv_type'] not in types:
                continue
            # The PvE BiS blocklist excludes entire epic military sets.
            if not _item_eligible(it, cdef, spec, slot, 'pvp', df['gear_cls'],
                                  set_locks, set(), df['unavail_ids'], set()):
                continue
            fallback = item_stats.get(iid)
            if (priority == 2 and slot != 'trinket') or (slot in ('main', 'off') and it['inv_type'] != 14):
                if not _loot_reason(it, spec, w, fallback):
                    continue
            score = round(_item_points(it, w, fallback, cdef, spec, slot, pvp=True)[0], 2)
            # Prefer the faster off-hand when military weapons have identical stats.
            delay = it['delay_ms'] if slot == 'off' and spec['style'] == 'dw' else 0
            pools[slot].append((priority, -score, -it['ilvl'], delay, iid, tag))
    result = {}
    for slot, rows in pools.items():
        # Several battleground trinkets have a separate ID for each level bracket.
        best = {}
        for _, sc, _, _, iid, tag in sorted(rows):
            best.setdefault(gear[iid]['name'], [iid, tag, -sc])
        result[slot] = list(best.values())[:10]
    return result


def _pvp_index(con, gear, df, set_locks, weights, item_stats):
    """Rank only rewards listed for this faction in DungeonsForeverPvP."""
    sets = enc._parse_lua_var(PVP_SETS, 'ns.PvPSetData =')
    ranks = enc._parse_lua_var(PVP_RANKS, 'ns.PvPRankData =')
    blue_cost = enc._parse_lua_var(PVP_DIR / 'PvPUI.lua', 'PV.BLUE_COST =')
    marks = {m['slot']: m for m in leveling._as_list(ranks.get('marks'))}
    rewards = {(s['class'], s['spec']): s for s in leveling._as_list(sets.get('sets'))}
    # Protection paladins share the physical plate set. Both feral forms share a set.
    specs = {
        'PALADIN': dict(Holy='holy', Protection='retri', Retribution='retri'),
        'PRIEST': dict(Discipline='holydisc', Holy='holydisc', Shadow='shadow'),
        'SHAMAN': dict(Elemental='ele', Enhancement='enhance', Restoration='resto'),
        'DRUID': dict(Balance='balance', Feral='feral', Guardian='feral', Restoration='resto'),
    }
    battlegrounds = dict(ab='阿拉希盆地', wsg='战歌峡谷', av='奥特兰克山谷', spear='暗矛群岛')
    standings = dict(friendly='友善', honored='尊敬', revered='崇敬', exalted='崇拜')
    sources, index = {}, {}

    mark_names = {}

    def item_name(iid):
        if iid not in mark_names:
            row = con.execute('SELECT name FROM items WHERE id=?', (iid,)).fetchone()
            mark_names[iid] = row[0] if row else f'物品 #{iid}'
        return mark_names[iid]

    def cost(honor=0, mark=0, markN=0):
        text = f'{honor} 荣誉' if honor else ''
        if mark and markN:
            text += f' + {markN} 枚{item_name(mark)}'
        return text

    def suit_source(iid, tier):
        slot = next((k for k, types in SLOT_INV_TYPES.items() if gear[iid]['inv_type'] in types), '')
        if tier == 'blue':
            return cost(*blue_cost[slot]) if slot in blue_cost else '荣誉兑换'
        if slot in marks:
            mark = marks[slot]
            base = '同部位精良军装 + ' if tier == 'epic' else ''
            return f"军衔 R{mark['rank']} · {base}{item_name(mark['id'])}"
        return 'PvP 军需官'

    for stage in PVP_STAGES:
        side = stage['faction']
        common = {}
        for rank, row in (ranks.get('ranks') or {}).items():
            for iid in row.get(side.lower(), []):
                if iid in gear:
                    common[iid] = (0, f'军衔 R{rank}')
                    price = ranks.get('costs', {}).get(iid, {})
                    fee = cost(price.get('honor'), price.get('mark'), price.get('markN'))
                    sources[iid] = f'军衔 R{rank}' + (' · ' + fee if fee else '')
        for bg, label in battlegrounds.items():
            tiers = sets.get('spear', {}) if bg == 'spear' else sets.get('battle', {}).get(bg, {})
            for tier, row in tiers.items():
                for iid in row.get(side, []):
                    if iid in gear:
                        common[iid] = (2, '战场声望')
                        sources[iid] = f'{label} · {standings.get(tier, tier)}'

        suits = {}
        for key, suit in rewards.items():
            pieces = suits[key] = {}
            for tier, priority, tag in [('epic', 0, '史诗军装'), ('blue', 1, '荣誉军装'), ('extra', 0, '军衔散件')]:
                ids = suit.get(tier, {}).get(side, {})
                for iid in ids.values() if tier == 'extra' else ids:
                    if iid in gear:
                        pieces[iid] = (priority, tag)
                        sources[iid] = suit_source(iid, tier)
        stage_index = index[stage['id']] = {}
        for cid, definitions in SPEC_DEFS.items():
            stage_index[cid] = {}
            for spec in definitions:
                sid = spec['id']
                group = specs.get(cid, {}).get(sid, 'all')
                candidates = common | suits.get((cid, group), {})
                stage_index[cid][sid] = _pvp_slots(
                    candidates, gear, df, set_locks, CLASS_BY_ID[cid], spec, weights, item_stats)
    return index, sources


_LOOT_STATS = {
    'str': '力量', 'agi': '敏捷', 'int': '智力', 'spi': '精神', 'sta': '耐力',
    'hit': '命中', 'crit': '暴击', 'haste': '急速', 'ap': '攻击强度', 'rap': '远程攻击强度',
    'fap': '野性攻击强度', 'sp': '法术强度', 'spdmg': '法术伤害', 'heal': '治疗效果',
    'mp5': '法力回复', 'scrit': '法术暴击', 'shit': '法术命中', 'pen': '法术穿透',
    'sd_shadow': '暗影伤害', 'sd_fire': '火焰伤害', 'sd_frost': '冰霜伤害',
    'sd_arcane': '奥术伤害', 'sd_holy': '神圣伤害', 'sd_nature': '自然伤害',
    'def': '防御', 'parry': '招架', 'block': '格挡', 'blockv': '格挡值', 'dodge': '躲闪',
}


def _loot_reason(it, spec, weights, fallback):
    """Require a useful stat, weapon or shield. Armor and ilvl alone don't qualify."""
    stats = {key for key, val in it['eff_stats'].items() if val > 0}
    stats.update(STAT_ID_TO_KEY.get(k) for k, val in it['stats'] if val > 0)
    stats.discard(None)
    if not stats and fallback:
        stats.update(k for k, v in fallback.items() if v > 0)
    tank = spec['role'] == 'tank'
    caster = spec['style'] in ('caster', 'caster_shield')
    magic = {'sp', 'spdmg', 'heal', 'scrit', 'shit', 'mp5'} & stats
    physical = {'str', 'agi', 'ap', 'rap', 'fap'} & stats
    if not caster and magic and not physical and 'def' not in stats:
        return ''
    if not tank and stats.intersection({'def', 'parry', 'block', 'blockv', 'dodge'}):
        return ''
    if tank and it['inv_type'] == 14:
        return '防护盾牌'
    if not tank:
        stats.discard('sta')
    if caster:
        # School-specific gear and dedicated healing pieces shouldn't match on intellect alone.
        schools = {k for k in stats if k.startswith('sd_')}
        if schools and not schools.intersection(weights) and 'sp' not in stats:
            return ''
        if 'heal' in stats and spec['role'] != 'heal' and 'sp' not in stats:
            return ''
        if 'spdmg' in stats and not stats.intersection({'heal', 'sp'}) and spec['role'] == 'heal':
            return ''
        if physical and not (magic or schools or 'int' in stats):
            return ''
        if not stats.intersection({'int', 'sp', 'spdmg', 'heal', 'mp5', 'scrit', 'shit', 'pen'} | schools):
            stats.discard('spi')
    else:
        stats.difference_update({'int', 'spi', 'mp5', 'sp', 'spdmg', 'heal', 'sd_holy'})
    matched = [k for k in stats if k in _LOOT_STATS and weights.get(k, 0) > 0]
    if matched:
        matched.sort(key=lambda k: (not k.startswith('sd_'), -weights[k], k))
        return ' · '.join(_LOOT_STATS[k] for k in matched[:2])
    if it['dps'] > 0:
        if it['inv_type'] in (15, 25, 26) and weights.get('dps_r', 0) > 0:
            return '远程伤害'
        if it['inv_type'] in (13, 17, 21, 22) and weights.get('dps_m', 0) >= 1 and not it['stats']:
            return '近战伤害'
    return ''


def _dungeon_gear_index(targets, tokens, pools, loot_ranks, weights, item_stats, df, set_locks, set_specs, raid_ids):
    """Index direct drops and the equippable rewards of raid tokens, independently of AH prices."""
    candidates = [(slot, it) for slot, group in pools.items() for it in group if it['id'] in targets]
    result = {}
    for c in CLASS_DEFS:
        cid = c['id']
        result[cid] = {}
        for s in SPEC_DEFS[cid]:
            sid = s['id']
            ranks, curated = loot_ranks[cid, sid]
            w = weights.get(cid, {}).get(s['sg'], {})
            matches = result[cid][sid] = {}
            for slot, it in candidates:
                iid = it['id']
                if iid in matches or not _item_eligible(it, c, s, slot, 'dungeon', df['gear_cls'],
                                                        set_locks, df['bis_block'], df['unavail_ids'], raid_ids):
                    continue
                # A set's designated specs take precedence over shared secondary stats.
                allowed = set_specs.get(it['set_id'])
                if allowed:
                    if '全专精' not in allowed and s['name'].split('（')[0] not in allowed:
                        continue
                    reason = '职业套装'
                else:
                    reason = _loot_reason(it, s, w, item_stats.get(iid)) or curated.get(iid)
                if reason:
                    matches[iid] = [reason, ranks.get(iid, {})]
    return dict(gear=result, tokens=tokens)


def _build_talents_payload(sp_icons: dict[int, int]) -> dict:
    """Build complete Talent Hall dataset: 9 classes x 27 trees + DF Plans + WCL + Boss Talents."""
    tt_raw = enc._parse_lua_var(ADDONS / 'DungeonsForeverClass' / 'Core' / 'Data' / 'Data_TalentTrees.lua',
                                'ns.TalentTrees =')
    tp_raw = enc._parse_lua_var(ADDONS / 'DungeonsForeverClass' / 'Core' / 'Data' / 'Data_TalentPlans.lua',
                                'ns.TalentPlans =')

    # 1. Canonical talent trees aligned 100% with GIF2 bit order
    trees_by_cls: dict[str, list[dict]] = {}
    all_icon_fids: set[int] = set()
    for cdef in CLASS_DEFS:
        cid = cdef['id']
        raw_c = tt_raw.get(cid) or {}
        out_trees = []
        for ti, tr in enumerate(leveling._as_list(raw_c.get('trees'))):
            raw_nodes = leveling._as_list(tr.get('nodes'))
            nodes = []
            for ni, nd in enumerate(raw_nodes):
                spid = int(nd.get('spid') or 0)
                ico_fid = sp_icons.get(spid, 0)
                if ico_fid > 0:
                    all_icon_fids.add(ico_fid)
                mx = int(nd.get('max') or 1)
                descs = [str(x) for x in leveling._as_list(nd.get('desc'))]
                # Align Druid Balance node 10 (强化星火术) to live 1.60.1 max=2
                if cid == 'DRUID' and ti == 0 and ni == 10:
                    mx = 2
                    descs = descs[:2]
                nodes.append(dict(
                    idx=ni,
                    name=str(nd.get('n') or ''),
                    max=mx,
                    row=int(nd.get('row') or 1),
                    col=int(nd.get('col') or 1),
                    spid=spid,
                    icon=ico_fid,
                    passive=bool(nd.get('passive', True)),
                    req=int(nd['req']) - 1 if nd.get('req') else -1,
                    status=str(nd.get('status') or 'same'),
                    desc=descs,
                ))
            # Align Hunter Marksmanship (tree 1) with GIF2 by inserting index 11: (4,4) 强化毒蛇钉刺
            if cid == 'HUNTER' and ti == 1 and len(nodes) == 16:
                iss_ico = sp_icons.get(19464, 0)
                if iss_ico > 0:
                    all_icon_fids.add(iss_ico)
                iss_node = dict(
                    idx=11, name='强化毒蛇钉刺', max=5, row=4, col=4,
                    spid=19464, icon=iss_ico, passive=True, req=-1, status='same',
                    desc=[f'使你的毒蛇钉刺所造成的伤害提高{k * 2}%。' for k in range(1, 6)],
                )
                nodes.insert(11, iss_node)
                for k, nd in enumerate(nodes):
                    nd['idx'] = k
                    if nd['req'] >= 11:
                        nd['req'] += 1
            out_trees.append(dict(
                name=str(tr.get('name') or ''),
                nameEn=str(tr.get('nameEn') or ''),
                icon=nodes[-1]['icon'] if nodes else 0,
                nodes=nodes,
            ))
        trees_by_cls[cid] = out_trees

    # Helper to match a DF plan name prefix to our canonical spec id
    spec_prefix_map = {
        'WARRIOR': [('武器', 'Arms'), ('狂怒', 'Fury'), ('狂暴', 'Fury'), ('防护', 'Protection')],
        'PALADIN': [('神圣', 'Holy'), ('防护', 'Protection'), ('惩戒', 'Retribution')],
        'HUNTER': [('兽王', 'BeastMastery'), ('射击', 'Marksmanship'), ('生存', 'Survival')],
        'ROGUE': [('奇袭', 'Assassination'), ('刺杀', 'Assassination'), ('战斗', 'Combat'), ('敏锐', 'Subtlety')],
        'PRIEST': [('戒律', 'Discipline'), ('神圣', 'Holy'), ('暗影', 'Shadow')],
        'SHAMAN': [('元素', 'Elemental'), ('增强', 'Enhancement'), ('恢复', 'Restoration')],
        'MAGE': [('奥术', 'Arcane'), ('火焰', 'Fire'), ('冰霜', 'Frost')],
        'WARLOCK': [('痛苦', 'Affliction'), ('恶魔', 'Demonology'), ('毁灭', 'Destruction')],
        'DRUID': [('平衡', 'Balance'), ('野性', 'Feral'), ('守护', 'Guardian'), ('恢复', 'Restoration')],
    }

    # 2. Recommended builds from DungeonsForeverClass Data_TalentPlans.lua (143 builds!)
    plans_by_cls: dict[str, list[dict]] = defaultdict(list)
    for cdef in CLASS_DEFS:
        cid = cdef['id']
        trees = trees_by_cls[cid]
        for idx, pl in enumerate(leveling._as_list(tp_raw.get(cid))):
            if not isinstance(pl, dict):
                continue
            pname = str(pl.get('name') or f'方案 {idx + 1}')
            spec_id = SPEC_DEFS[cid][0]['id']
            for pref, sid in spec_prefix_map[cid]:
                if pname.startswith(pref):
                    spec_id = sid
                    break
            cat = 'pve'
            if '升级' in pname:
                cat = 'leveling'
            elif 'PvP' in pname or 'pvp' in pname:
                cat = 'pvp'
            raw_alloc = leveling._as_list(pl.get('alloc'))
            ranks_3: list[list[int]] = []
            for ti in range(3):
                nlen = len(trees[ti]['nodes'])
                arr = [0] * nlen
                amap = raw_alloc[ti] if ti < len(raw_alloc) and isinstance(raw_alloc[ti], dict) else {}
                for k, v in amap.items():
                    if not isinstance(k, int):
                        continue
                    ni = k - 1
                    # Shift Hunter MM indices >= 11 by +1 due to inserted 强化毒蛇钉刺
                    if cid == 'HUNTER' and ti == 1 and ni >= 11:
                        ni += 1
                    if 0 <= ni < nlen:
                        arr[ni] = min(trees[ti]['nodes'][ni]['max'], max(0, int(v)))
                ranks_3.append(arr)
            seq_out = []
            for pair in leveling._as_list(pl.get('seq')):
                if isinstance(pair, list) and len(pair) >= 2:
                    ti_s = int(pair[0]) - 1
                    ni_s = int(pair[1]) - 1
                    if cid == 'HUNTER' and ti_s == 1 and ni_s >= 11:
                        ni_s += 1
                    if 0 <= ti_s < 3 and 0 <= ni_s < len(trees[ti_s]['nodes']):
                        seq_out.append([ti_s, ni_s])
            pts = [sum(a) for a in ranks_3]
            note_txt = re.sub(r'\{\{([^}]+)\}\}', r'【\1】', str(pl.get('note') or ''))
            plans_by_cls[cid].append(dict(
                id=f'df_{cid.lower()}_{idx}',
                name=pname,
                spec=spec_id,
                category=cat,
                source='攻略精选',
                pts=pts,
                gif2=encode_gif2(cid, ranks_3),
                note=note_txt,
                seq=seq_out,
                sampleCount=0,
                pct=0.0,
            ))

    # 3. WCL Real-World Top Builds from GearInsight_Forever/TalentWclData.lua
    wcl_p = ADDONS / 'GearInsight_Forever' / 'TalentWclData.lua'
    if wcl_p.is_file():
        txt = wcl_p.read_text(encoding='utf-8-sig', errors='replace')
        _, sep, body = txt.partition('d = [[')
        if sep:
            body = body.partition(']]')[0]
            for line in body.splitlines():
                cols = line.split('\t')
                if len(cols) < 9:
                    continue
                cdef = CLASS_BY_GI.get(cols[0])
                if not cdef:
                    continue
                cid = cdef['id']
                spec_id = cols[1]
                spec_zh = cols[2]
                tot_n = int(cols[3]) if cols[3].isdigit() else 0
                variants = [v for v in cols[8].split(';') if ',' in v][:3]
                trees = trees_by_cls[cid]
                for vi, vtok in enumerate(variants):
                    code_part, cnt_s = vtok.split(',', 1)
                    cnt = int(cnt_s) if cnt_s.isdigit() else 0
                    try:
                        _, ranks_3 = decode_gif2(f"GIF2.{cdef['gi']}.{code_part}")
                    except ValueError:
                        continue
                    # Normalize lengths to tree node counts
                    norm_3 = []
                    for ti in range(3):
                        nlen = len(trees[ti]['nodes'])
                        arr = (ranks_3[ti] + [0] * nlen)[:nlen]
                        arr = [min(trees[ti]['nodes'][i]['max'], arr[i]) for i in range(nlen)]
                        norm_3.append(arr)
                    pts = [sum(a) for a in norm_3]
                    pct = round(cnt * 100.0 / tot_n, 1) if tot_n > 0 else 0.0
                    plans_by_cls[cid].append(dict(
                        id=f'wcl_{cid.lower()}_{spec_id.lower()}_{vi + 1}',
                        name=f'{spec_zh}·WCL 实战热门 #{vi + 1}',
                        spec=spec_id,
                        category='wcl',
                        source='WCL 实战排行',
                        pts=pts,
                        gif2=encode_gif2(cid, norm_3),
                        note=f'来自无限服 60 级 WCL 团本实测统计（共 {tot_n} 份角色样本，此套加点 {cnt} 人使用，占比 {pct}%）。可直接导出 GIF2 配点码导入游戏内插件。',
                        seq=[],
                        sampleCount=cnt,
                        totalSample=tot_n,
                        pct=pct,
                    ))

    # 4. Boss-Specific WCL Builds from GearInsight_Forever_BossTal/BossTalData.lua
    raids_meta = []
    boss_builds: dict[str, dict[str, dict[str, list[dict]]]] = defaultdict(lambda: defaultdict(dict))
    bt_p = ADDONS / 'GearInsight_Forever_BossTal' / 'BossTalData.lua'
    if bt_p.is_file():
        bt_txt = bt_p.read_text(encoding='utf-8-sig', errors='replace')
        # Parse raids metadata table (before `d = [[`)
        r_head, r_sep, _ = bt_txt.partition('d = [[')
        if r_sep:
            _, rs, rrest = r_head.partition('raids =')
            if rs:
                ridx = rrest.find('{')
                if ridx >= 0:
                    try:
                        rlist = leveling.parse_lua(rrest, ridx)[0]
                        for rd in leveling._as_list(rlist):
                            if isinstance(rd, dict):
                                bosses = []
                                for b in leveling._as_list(rd.get('b')):
                                    if isinstance(b, list) and len(b) >= 2:
                                        bosses.append(dict(id=int(b[0]), name=str(b[1]),
                                                           nameEn=str(b[2]) if len(b) > 2 else ''))
                                raids_meta.append(dict(id=str(rd.get('k', '')), name=str(rd.get('n', '')), bosses=bosses))
                    except Exception:
                        pass
            dtxt = bt_txt.partition('d = [[')[2].partition(']]')[0]
            pools: dict[str, list[str]] = {}
            for line in dtxt.splitlines():
                cols = line.split('\t')
                if not cols:
                    continue
                if cols[0] == 'P' and len(cols) >= 3:
                    cdef = CLASS_BY_GI.get(cols[1])
                    if cdef:
                        pools[cdef['id']] = cols[2].split(';')
                elif cols[0] == 'B' and len(cols) >= 7:
                    cdef = CLASS_BY_GI.get(cols[1])
                    if not cdef:
                        continue
                    cid = cdef['id']
                    spec_id = cols[2]
                    boss_id = str(cols[3])
                    tot = int(cols[4]) if cols[4].isdigit() else 0
                    pool = pools.get(cid, [])
                    entries = []
                    for tok in cols[6].split(';')[:3]:
                        ps = tok.split(',')
                        if len(ps) >= 3 and ps[0].isdigit() and ps[1].isdigit():
                            pidx = int(ps[0]) - 1
                            cnt = int(ps[1])
                            best_rk = ps[2]
                            if 0 <= pidx < len(pool):
                                code_body = pool[pidx]
                                pts = [sum(int(ch) for ch in seg if ch.isdigit()) for seg in code_body.split('-')]
                                entries.append(dict(
                                    gif2=f"GIF2.{cdef['gi']}.{code_body}",
                                    pts=pts,
                                    count=cnt,
                                    total=tot,
                                    pct=round(cnt * 100.0 / tot, 1) if tot > 0 else 0.0,
                                    bestRank=best_rk,
                                ))
                    if entries:
                        boss_builds[cid][spec_id][boss_id] = entries

    return dict(
        trees=trees_by_cls,
        plans=dict(plans_by_cls),
        raids=raids_meta,
        bossBuilds={k: dict(v) for k, v in boss_builds.items()},
        iconIds=sorted(all_icon_fids),
    )


def build_halls_cache(out_path: Path = HALLS_CACHE) -> Path:
    """Cache Gear Hall rankings, Talent Hall trees and builds."""
    t0 = time.time()
    e = enc.Encyclopedia()
    e.ensure_ready()

    gi_bis, gi_item_src, gi_src_rows = _parse_gi_bis_data()
    gi_ench_spec, gi_ench_dict = _parse_gi_enchants()
    sg_weights, sg_item_st = _parse_spec_gear_data()
    gi_stat_thr = _parse_gi_stat_thr()
    score_data = enc._parse_lua_var(GEAR_SCORE_DATA, 'ns.GearScoreData =') or {}
    df = _parse_df_bis_extras()
    sp_icons = _extract_spell_icons_from_casc()

    # Load all gear items + raid drop IDs + set class locks from wow_encyclopedia.sqlite
    gear_items: list[dict] = []
    gear_by_id: dict[int, dict] = {}
    raid_item_ids: set[int] = set()
    set_class_lock: dict[int, str] = {}
    set_specs = {}

    with closing(sqlite3.connect(enc.ENCYC_DB.as_uri() + '?mode=ro', uri=True)) as con:
        con.row_factory = sqlite3.Row
        class_enchants = _class_enchants(con, gi_ench_dict)
        for ed in gi_ench_dict.values():
            iid = ed['itemId']
            if not iid:
                continue
            item = con.execute('SELECT name,req_lv,bonding FROM items WHERE id=?', (iid,)).fetchone()
            if item:
                ed.update(itemName=item['name'], minLevel=item['req_lv'], bound=item['bonding'] in (1, 4))
            vendor = con.execute("""SELECT min(price_copper) FROM item_vendors
                                    WHERE item_id=? AND price_copper>0 AND currency_text=''""", (iid,)).fetchone()[0]
            if vendor:
                ed['vendorPrice'] = vendor
            elif ed.get('bound'):
                quest = con.execute("""SELECT q.id, q.name, q.req_lv FROM quest_rewards r
                                       JOIN quests q ON q.id=r.quest_id WHERE r.item_id=?
                                       ORDER BY q.req_lv, q.id LIMIT 1""", (iid,)).fetchone()
                if quest:
                    ed.update(questId=quest['id'], questName=quest['name'],
                              minLevel=max(ed.get('minLevel', 0), quest['req_lv']))
        dungeon_drops = {r[0] for r in con.execute('SELECT DISTINCT item_id FROM item_dungeon_loot')}
        for r in con.execute("""SELECT dl.item_id FROM item_dungeon_loot dl
                                JOIN dungeons d ON d.id=dl.dungeon_id WHERE d.is_raid=1"""):
            raid_item_ids.add(int(r[0]))
        for r in con.execute("SELECT id, category, class_tag, spec, item_ids_json FROM item_sets"):
            sid = int(r['id'])
            if r['class_tag']:
                set_class_lock[sid] = str(r['class_tag'])
            if r['category'] == 'raid_t1':
                if r['spec']:
                    set_specs[sid] = set(r['spec'].split('/'))
                for iid in json.loads(r['item_ids_json'] or '[]'):
                    raid_item_ids.add(int(iid))
        for r in con.execute("""SELECT id, name, quality, ilvl, req_lv, class_id, subclass_id, inv_type,
                                       stats_json, armor, dps, delay_ms, effects_json, set_id, gear_src,
                                       has_drops, has_vendors, has_quests, has_craft
                                FROM items WHERE is_gear=1"""):
            effs = json.loads(r['effects_json'] or '[]')
            it = dict(
                id=int(r['id']), name=r['name'], quality=int(r['quality']),
                ilvl=int(r['ilvl']), req_lv=int(r['req_lv']),
                class_id=int(r['class_id']), subclass_id=int(r['subclass_id']),
                inv_type=int(r['inv_type']),
                stats=json.loads(r['stats_json'] or '[]'),
                armor=int(r['armor']), dps=float(r['dps']), delay_ms=int(r['delay_ms']),
                effects=effs, eff_stats=_passive_stats(effs),
                set_id=int(r['set_id']), gear_src=r['gear_src'] or '',
                has_src=bool(r['has_drops'] or r['has_vendors'] or r['has_quests'] or r['has_craft']),
            )
            gear_items.append(it)
            gear_by_id[it['id']] = it
        pvp_bis, pvp_sources = _pvp_index(con, gear_by_id, df, set_class_lock, sg_weights, sg_item_st)

    # Pre-bucket gear items by pool slot for instant Top-10 computation
    items_by_pool: dict[str, list[dict]] = defaultdict(list)
    pool_keys = ['head', 'neck', 'shoulder', 'back', 'chest', 'wrist', 'hands',
                 'waist', 'legs', 'feet', 'finger', 'trinket', 'main', 'off', 'ranged']
    for it in gear_items:
        inv = it['inv_type']
        for pk in pool_keys:
            if inv in SLOT_INV_TYPES[pk]:
                items_by_pool[pk].append(it)

    # Index DF BisPreset by (cls_id, df_spec_key, 'p1'|'pre') -> {slot: [ids]}
    df_preset_map: dict[tuple[str, str, str], dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for c_ent in df['bis_presets']:
        cdef = CLASS_BY_SLUG.get(str(c_ent.get('slug', '')).lower())
        if not cdef:
            continue
        for sp in c_ent.get('specs') or []:
            dfk = str(sp.get('key', ''))
            for pr in sp.get('presets') or []:
                lbl = str(pr.get('tab') or pr.get('label') or '')
                stg = 'pre' if ('团本前' in lbl or pr.get('id') == 'alt2') else 'p1'
                for sk, vlist in (pr.get('items') or {}).items():
                    nsk = POOL_SLOT.get(sk, sk)
                    for iid in (vlist if isinstance(vlist, list) else [vlist]):
                        if isinstance(iid, int) and iid > 0 and iid not in df_preset_map[(cdef['id'], dfk, stg)][nsk]:
                            df_preset_map[(cdef['id'], dfk, stg)][nsk].append(iid)

    tokens = {iid: rewards for iid, rewards in enc.loot_token_rewards().items() if iid in dungeon_drops}
    targets = dungeon_drops.union(i for rewards in tokens.values() for i in rewards)
    loot_ranks = {}
    item_ranks = defaultdict(dict)
    # Rank all 9 classes x 28 specs x 6 stages x 15 pool slots.
    gear_bis: dict[str, dict[str, dict[str, dict[str, list[list]]]]] = {}
    for cdef in CLASS_DEFS:
        cid = cdef['id']
        gear_bis[cid] = {}
        for sdef in SPEC_DEFS[cid]:
            sid = sdef['id']
            gear_bis[cid][sid] = {}
            ranks, curated = defaultdict(dict), {}
            loot_ranks[cid, sid] = ranks, curated
            w = sg_weights.get(cid, {}).get(sdef['sg'], {})
            df_rk_spec = (df['bis_rank'].get(cdef['slug']) or {}).get(sdef['df']) or {}
            scoring = _BisScoring(cdef, sdef, w, score_data, df['gear_uni'])

            for stage in STAGE_IDS:
                stage_slots: dict[str, list[list]] = {}
                pools = {}
                for pk in pool_keys:
                    # Recommendations are labels only. Every candidate passes
                    # the same eligibility checks and participates in the full sort.
                    tags = {}

                    def add_seed(iid: int, tag: str):
                        tags.setdefault(iid, tag)

                    if stage in ('p1', 'pre'):
                        for iid in gi_bis[stage].get(cid, {}).get(sid, {}).get(pk, ()):
                            add_seed(iid, 'BiS精选')
                        for iid in df_preset_map.get((cid, sdef['df'], stage), {}).get(pk, ()):
                            add_seed(iid, '团本推荐' if stage == 'p1' else '团本前推荐')
                        if stage == 'pre':
                            for iid in df['bis_pre_slots'].get(cid, {}).get(sdef['df'], {}).get(pk, ()):
                                add_seed(iid, '团本前精选')
                        elif stage == 'p1':
                            for pair in df_rk_spec.get(pk) or []:
                                iid = pair[0] if isinstance(pair, list) and pair else pair
                                if isinstance(iid, int):
                                    add_seed(iid, '榜单推荐')
                    elif stage in ('lv20', 'lv30'):
                        for lkey in sdef['dfLow']:
                            for iid in df['low_bis'][stage].get(cid, {}).get(lkey, {}).get(pk, ()):
                                add_seed(iid, '阶段精选')

                    candidates = pools[pk] = []
                    for it in items_by_pool[pk]:
                        if not _item_eligible(it, cdef, sdef, pk, stage, df['gear_cls'],
                                              set_class_lock, df['bis_block'], df['unavail_ids'], raid_item_ids):
                            continue
                        allowed = set_specs.get(it['set_id'])
                        if allowed and '全专精' not in allowed and sdef['name'].split('（')[0] not in allowed:
                            continue
                        points, hit = _item_points(it, w, sg_item_st.get(it['id']), cdef, sdef, pk)
                        candidates.append(scoring.candidate(it, pk, tags.get(it['id'], '属性评分'), points, hit))

                # Keep the full order for item details and drops, including ranks beyond ten.
                for pk, rows in scoring.rank(pools, stage).items():
                    top10 = []
                    for rank, (sc, item, bonus, lost) in enumerate(rows, 1):
                        iid, tag = item.iid, item.tag
                        if rank <= 10:
                            top10.append([iid, tag, sc, round(item.proc, 2), round(bonus, 2), round(lost, 2)])
                        # A one-handed weapon can appear in both hand slots.
                        ranks[iid][stage] = min(rank, ranks[iid].get(stage, rank))
                        if rank <= 10 and iid in targets:
                            curated.setdefault(iid, '专精特效' if item.proc else tag)
                    stage_slots[pk] = top10
                gear_bis[cid][sid][stage] = stage_slots
            for iid, positions in ranks.items():
                item_ranks[iid].setdefault(cid, {})[sid] = positions

    # Compact source hints from BisData + BisSrcFix
    gi_src_compact = {}
    for iid, (sidx, qty, flags) in gi_item_src.items():
        if sidx in gi_src_rows:
            how, zh = gi_src_rows[sidx]
            if '%s' in zh and qty:
                zh = zh.replace('%s', str(qty))
            gi_src_compact[str(iid)] = [how, zh, flags]
    for iid, txt in df['bis_src_fix'].items():
        if str(iid) not in gi_src_compact:
            gi_src_compact[str(iid)] = ['fix', txt.replace('|', ' · '), '']

    talents_data = _build_talents_payload(sp_icons)

    payload = dict(
        schemaVer=HALLS_SCHEMA_VER,
        builtAt=int(time.time()),
        buildSec=round(time.time() - t0, 2),
        gearBis=gear_bis,
        itemRanks=item_ranks,
        pvpBis=pvp_bis,
        pvpSources=pvp_sources,
        dungeonLoot=_dungeon_gear_index(targets, tokens, items_by_pool, loot_ranks, sg_weights,
                                        sg_item_st, df, set_class_lock, set_specs, raid_item_ids),
        enchantsBySpec={c: dict(s) for c, s in gi_ench_spec.items()},
        classEnchants=class_enchants,
        specWeights=sg_weights,
        statThresholds=gi_stat_thr,
        enchantsDict={str(k): v for k, v in gi_ench_dict.items()},
        uniqueItems=sorted(df['gear_uni']),
        giSrc=gi_src_compact,
        talents=talents_data,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_path.parent) as tmp:
        tmp_f = Path(tmp) / out_path.name
        tmp_f.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        tmp_f.replace(out_path)
    return out_path


class Halls:
    """Thread-safe fast query engine for 配装大厅 (Gear Hall) & 天赋大厅 (Talent Hall)."""

    def __init__(self, path: Path = HALLS_CACHE, encyclopedia_engine: enc.Encyclopedia | None = None):
        self.path = path
        self._enc = encyclopedia_engine or enc.Encyclopedia()
        self._lock = threading.Lock()
        self._data: dict | None = None
        self._unique_set: set[int] = set()

    def ensure_ready(self) -> dict:
        if self._data is not None:
            return self._data
        with self._lock:
            if self._data is not None:
                return self._data
            need_build = not self.path.is_file() or any(
                p.is_file() and p.stat().st_mtime_ns > self.path.stat().st_mtime_ns
                for p in (enc.DB, enc.ENCYC_DB, GEAR_SCORE_DATA, ADDONS / 'GearInsight_Forever' / 'SpecGearData.lua',
                          PVP_SETS, PVP_RANKS, PVP_DIR / 'PvPUI.lua'))
            data = None
            if not need_build:
                try:
                    data = json.loads(self.path.read_text(encoding='utf-8'))
                    if int(data.get('schemaVer') or 0) != HALLS_SCHEMA_VER:
                        need_build = True
                except Exception:
                    need_build = True
            if need_build:
                build_halls_cache(self.path)
                data = json.loads(self.path.read_text(encoding='utf-8'))
            self._data = data
            self._unique_set = set(data.get('uniqueItems') or ())
            return self._data

    def talent_icon_ids(self) -> set[int]:
        try:
            d = self.ensure_ready()
            return set(d.get('talents', {}).get('iconIds') or ())
        except Exception:
            return set()

    def gear_meta(self) -> dict:
        return dict(
            classes=[dict(id=c['id'], gi=c['gi'], name=c['name'], color=c['color'],
                          specs=[dict(id=s['id'], name=s['name'], role=s['role'], style=s['style'])
                                 for s in SPEC_DEFS[c['id']]])
                     for c in CLASS_DEFS],
            stages=GEAR_STAGES,
            slots=[dict(id=s, name=SLOT_LABELS[s]) for s in DISPLAY_SLOTS],
            gigpOrder=GIGP_SLOTS,
        )

    def item_ranks(self, iid: int) -> dict:
        """Return same-slot BiS positions by class, spec and PvE stage."""
        return self.ensure_ready()['itemRanks'].get(str(iid), {})

    def dungeon_matches(self, cls: str, spec: str = '', top: str = '') -> dict | None:
        """Combine all selected specs, counting a shared item or token only once."""
        if not cls and not spec and not top:
            return None
        cid = cls.upper()
        specs = [s for s in SPEC_DEFS.get(cid, []) if not spec or spec == s['id']]
        if not specs:
            raise ValueError('请选择有效的职业和对应天赋')
        if top and top != '1' and top not in STAGE_IDS:
            raise ValueError('请选择有效的配装阶段')
        index = self.ensure_ready()['dungeonLoot']
        matches = {}
        labels = {st['id']: st['short'] for st in STAGES}
        for s in specs:
            for key, (reason, ranks) in index['gear'][cid][s['id']].items():
                visible = {labels[k]: v for k, v in ranks.items()
                           if not top or (v <= 10 and top in ('1', k))}
                if top and not visible:
                    continue
                stage = min(visible, key=visible.get, default='')
                rank = visible.get(stage, 0)
                hit = matches.setdefault(int(key), dict(specs=[], rankings={}))
                hit['specs'].append(s['name'])
                hit['rankings'][s['name']] = visible
                if 'rank' not in hit or (rank and (not hit['rank'] or rank < hit['rank'])):
                    hit.update(reason=reason, rank=rank, stage=stage, bestSpec=s['name'])
        for token, rewards in index['tokens'].items():
            ids = [iid for iid in rewards if iid in matches]
            if not ids:
                continue
            ids.sort(key=lambda i: matches[i]['rank'] or float('inf'))
            # A token represents the best available reward for each spec and stage.
            rankings = {}
            for iid in ids:
                for name, stages in matches[iid]['rankings'].items():
                    best = rankings.setdefault(name, {})
                    for stage, rank in stages.items():
                        best[stage] = min(rank, best.get(stage, rank))
            matches[int(token)] = dict(matches[ids[0]], reason='可兑换装备', rewardIds=ids,
                                       rankings=rankings, specs=[s['name'] for s in specs if s['name'] in rankings])
        return matches

    def _enrich_items(self, item_ids: list[int], book=None) -> tuple[dict[int, dict], dict[int, dict]]:
        """Batch-fetch full item stats, set info, AH quotes, and clickable acquisition sources."""
        if not item_ids:
            return {}, {}
        d = self.ensure_ready()
        gi_src = d.get('giSrc') or {}
        uniq_ids = list(dict.fromkeys(int(i) for i in item_ids if int(i) > 0))
        if not uniq_ids:
            return {}, {}
        out: dict[int, dict] = {}
        sets_info: dict[int, dict] = {}

        with closing(self._enc._conn()) as con:
            ph = ','.join('?' for _ in uniq_ids)
            set_ids: set[int] = set()
            for r in con.execute(f'SELECT * FROM items WHERE id IN ({ph})', uniq_ids):
                sm = self._enc._item_summary(r, book)
                sm['effects'] = json.loads(r['effects_json'] or '[]')
                sm['unique'] = sm['id'] in self._unique_set
                sm['sources'] = []
                out[sm['id']] = sm
                if sm['setId'] > 0:
                    set_ids.add(sm['setId'])

            # Set names & bonuses
            if set_ids:
                sph = ','.join('?' for _ in set_ids)
                for sr in con.execute(f'SELECT id, name, item_ids_json, bonuses_json FROM item_sets WHERE id IN ({sph})', list(set_ids)):
                    sets_info[int(sr['id'])] = dict(
                        id=int(sr['id']), name=sr['name'],
                        itemIds=json.loads(sr['item_ids_json'] or '[]'),
                        bonuses=json.loads(sr['bonuses_json'] or '[]'),
                    )
                for it in out.values():
                    if it['setId'] in sets_info:
                        it['setName'] = sets_info[it['setId']]['name']

            # 1. Dungeon / Raid boss drops
            for r in con.execute(f"""SELECT dl.item_id, dl.dungeon_id, d.name AS dname, d.is_raid, dl.boss_name
                                     FROM item_dungeon_loot dl LEFT JOIN dungeons d ON d.id=dl.dungeon_id
                                     WHERE dl.item_id IN ({ph})""", uniq_ids):
                it = out.get(int(r['item_id']))
                if it and len(it['sources']) < 4:
                    kind = 'raid' if r['is_raid'] else 'dungeon'
                    lbl = f"{r['dname'] or r['dungeon_id']} · {r['boss_name']}" if r['boss_name'] else (r['dname'] or r['dungeon_id'])
                    it['sources'].append(dict(kind=kind, tag='团本掉落' if r['is_raid'] else '副本掉落',
                                              text=lbl, linkType='dungeon', linkId=r['dungeon_id']))

            # 2. Crafted by profession recipes
            for r in con.execute(f"""SELECT id, name, prof_name, skill_req, crafted_item_id FROM spells
                                     WHERE is_recipe=1 AND crafted_item_id IN ({ph})""", uniq_ids):
                iid = int(r['crafted_item_id'])
                it = out.get(iid)
                if it and len(it['sources']) < 4:
                    pname = r['prof_name']
                    if not pname:
                        gs = gi_src.get(str(iid))
                        if gs and gs[0] == 'craft':
                            pname = gs[1].replace('制造：', '').strip()
                    txt = f"{pname or '专业制造'}" + (f" ({r['skill_req']})" if r['skill_req'] else '')
                    it['sources'].append(dict(kind='craft', tag='专业制造', text=txt,
                                              linkType='spell', linkId=int(r['id'])))

            # 3. Quest rewards
            for r in con.execute(f"""SELECT qr.item_id, q.id, q.name, q.zone_name, q.chain_len
                                     FROM quest_rewards qr JOIN quests q ON q.id=qr.quest_id
                                     WHERE qr.item_id IN ({ph})""", uniq_ids):
                it = out.get(int(r['item_id']))
                if it and len(it['sources']) < 4:
                    txt = r['name'] + (f"（{r['zone_name']}）" if r['zone_name'] else '')
                    it['sources'].append(dict(kind='quest', tag='任务奖励', text=txt,
                                              linkType='quest', linkId=int(r['id'])))

            # 4. Vendors (limit 2 per item)
            vcnt: dict[int, int] = defaultdict(int)
            for r in con.execute(f"""SELECT v.item_id, n.id, n.name, n.zone_name, v.price_copper, v.rep_req, v.currency_text
                                     FROM item_vendors v JOIN npcs n ON n.id=v.npc_id
                                     WHERE v.item_id IN ({ph})
                                     ORDER BY (v.currency_text != '') DESC, v.price_copper, n.id""", uniq_ids):
                iid = int(r['item_id'])
                it = out.get(iid)
                if not it or vcnt[iid] >= 2:
                    continue
                cost = r['currency_text']
                if cost and r['price_copper'] > 0:
                    cost = leveling._fmt_copper(r['price_copper']) + ' + ' + cost
                if not cost:
                    # GearInsight may still have an exact quote when the gear
                    # catalog is missing. Never transfer it to a different NPC.
                    gs = gi_src.get(str(iid))
                    if gs and gs[0] == 'vendor' and r['name']:
                        match = re.search(re.escape(r['name']) + r'（([1-9]\d* 个[^）]+)）', gs[1])
                        if match:
                            cost = match[1]
                vendor = ' · '.join(filter(None, (r['name'], r['zone_name'], r['rep_req'])))
                source = dict(kind='vendor', tag='商人/声望', text=vendor,
                              linkType='npc', linkId=int(r['id']))
                if cost:
                    source.update(tag='兑换', exchange=cost, vendor=vendor, text=f'{cost} · {vendor}')
                    # Character upgrade cards only show the first source.
                    it['sources'].insert(vcnt[iid], source)
                    del it['sources'][4:]
                elif len(it['sources']) < 4:
                    it['sources'].append(source)
                vcnt[iid] += 1

            # 5. NPC drops (if no dungeon/quest/craft/vendor yet, show top 2 NPCs)
            dcnt: dict[int, int] = defaultdict(int)
            for r in con.execute(f"""SELECT d.item_id, n.id, n.name, n.zone_name, d.rate
                                     FROM item_drops d JOIN npcs n ON n.id=d.npc_id
                                     WHERE d.item_id IN ({ph}) ORDER BY d.rate DESC, n.rank DESC""", uniq_ids):
                iid = int(r['item_id'])
                it = out.get(iid)
                if it and dcnt[iid] < 2 and len(it['sources']) < 3:
                    # Skip generic NPC drop if we already have dungeon boss loot
                    if any(s['kind'] in ('raid', 'dungeon') for s in it['sources']):
                        continue
                    dcnt[iid] += 1
                    txt = r['name'] + (f"（{r['zone_name']}）" if r['zone_name'] else '') + (f" {r['rate']}%" if r['rate'] > 0 else '')
                    it['sources'].append(dict(kind='drop', tag='怪物掉落', text=txt,
                                              linkType='npc', linkId=int(r['id'])))

        # 6. Fallback curated GearInsight / DungeonsForever source summary if still empty
        how_tag = {'raid': '团本掉落', 'dungeon': '副本掉落', 'quest': '任务奖励',
                   'craft': '专业制造', 'vendor': '商人出售', 'rep': '声望奖励',
                   'pvp': 'PvP 奖励', 'world': '世界掉落', 'boeboss': '世界/装绑', 'fix': '出处说明'}
        for iid, it in out.items():
            if not it['sources']:
                gs = gi_src.get(str(iid))
                if gs:
                    it['sources'].append(dict(kind=gs[0], tag=how_tag.get(gs[0], '获取方式'),
                                              text=gs[1], linkType='item', linkId=iid))
                elif it.get('gearSrc'):
                    it['sources'].append(dict(kind='src', tag='主要来源',
                                              text=it['gearSrc'].replace('|', ' · '),
                                              linkType='item', linkId=iid))
        return out, sets_info

    def _price_enchants(self, rows, book, vendors, by_out, subcraft):
        """Price one application from the same reagents as the linked spell page."""
        # Scrolls use the enchanting spell. Kits and scopes have a separate crafting spell.
        spells = {e['spellId'] for e in rows if e.get('scrollId')}
        kits = {e['itemId'] for e in rows if e.get('itemId') and not e.get('scrollId')}
        recipes = {}
        with closing(self._enc._conn()) as con:
            for field, ids in (('id', spells), ('crafted_item_id', kits)):
                if not ids:
                    continue
                ph = ','.join('?' for _ in ids)
                for r in con.execute(f"""SELECT id, crafted_item_id, crafted_qty_min, prof_name, reagents_json
                                         FROM spells WHERE {field} IN ({ph}) AND reagents_json != '[]'
                                         ORDER BY is_recipe DESC, id""", tuple(ids)):
                    recipes.setdefault((field, r[field]), r)
        for e in rows:
            if e.get('questMats'):
                e['questCash'] = enchants.quest_quote(e, book, vendors)['questCash']
                continue
            key = ('id', e['spellId']) if e.get('scrollId') else ('crafted_item_id', e['itemId'])
            recipe = recipes.get(key)
            if not recipe:
                continue
            e['recipeSpellId'] = recipe['id']
            econ = engine.craft_economics(
                json.loads(recipe['reagents_json']), recipe['crafted_item_id'], recipe['crafted_qty_min'],
                book, self._enc._db_items, vendors, prof=recipe['prof_name'], spell=recipe['id'],
                by_out=by_out, subcraft=subcraft,
            )
            e['craftCost'] = econ['unitCost']

    def gear_bis(self, cls: str, spec: str, stage: str = 'p1', book=None, *,
                 vendors=None, by_out=None, subcraft='same') -> dict:
        d = self.ensure_ready()
        cls_u = (cls or 'WARRIOR').upper()
        if cls_u not in CLASS_BY_ID:
            raise ValueError(f'未知职业: {cls_u}')
        valid_specs = {s['id']: s for s in SPEC_DEFS[cls_u]}
        spec_id = spec if spec in valid_specs else SPEC_DEFS[cls_u][0]['id']
        sdef = valid_specs[spec_id]
        stage_info = next((s for s in GEAR_STAGES if s['id'] == stage), GEAR_STAGES[0])
        stage = stage_info['id']
        if 'faction' in stage_info:
            raw_slots = d['pvpBis'][stage][cls_u][spec_id]
            if not raw_slots:
                raise ValueError('缺少 PvP 推荐数据，请检查本机 DungeonsForeverPvP 插件')
        else:
            raw_slots = d['gearBis'][cls_u][spec_id][stage]
        all_iids = []
        for entries in raw_slots.values():
            for ent in entries:
                all_iids.append(int(ent[0]))
        imap, sets_info = self._enrich_items(all_iids, book)
        if 'faction' in stage_info:
            for iid, it in imap.items():
                hint = d['pvpSources'].get(str(iid))
                if hint:
                    src = dict(kind='pvp', tag='PvP', text=hint, linkType='item', linkId=iid)
                    it['sources'] = [src] + [s for s in it['sources'] if s['kind'] != 'src']

        # Build 17-slot Top 10 response + default BiS loadout
        slots_out: dict[str, list[dict]] = {}
        default_loadout: dict[str, dict] = {}
        ench_spec = d.get('enchantsBySpec', {}).get(cls_u, {}).get(spec_id, {})
        ench_dict = d.get('enchantsDict') or {}

        enchants_out: dict[str, list[dict]] = {}
        if stage in ('p1', 'pre'):
            for sk, elist in ench_spec.items():
                e_rows = []
                for sp_id, cnt, pct in elist:
                    ed = ench_dict.get(str(sp_id))
                    if ed:
                        e_rows.append({**ed, 'count': cnt, 'pct': pct})
                if e_rows:
                    enchants_out[sk] = e_rows
            if enchants_out:
                self._price_enchants(list(chain.from_iterable(enchants_out.values())), book or {},
                                     vendors or {}, by_out, subcraft)

        used_finger1 = 0
        used_trinket1 = 0
        main_is_2h = False

        for sk in DISPLAY_SLOTS:
            pk = POOL_SLOT.get(sk, sk)
            ranked = []
            for rk, ent in enumerate(raw_slots.get(pk) or [], 1):
                iid, tag, sc = int(ent[0]), ent[1], ent[2]
                it = imap.get(iid)
                if it:
                    ranked.append({**it, 'rank': rk, 'rankTag': tag, 'score': sc})
                    if len(ent) >= 6:
                        ranked[-1].update(procScore=ent[3], setScore=ent[4], hitLoss=ent[5])
            slots_out[sk] = ranked

            # Pick default BiS item for this slot (avoiding duplicate rings/trinkets & off-hand with 2H)
            pick = None
            if sk == 'finger2':
                for cand in ranked:
                    if cand['id'] != used_finger1 or not cand.get('unique'):
                        if cand['id'] != used_finger1:
                            pick = cand
                            break
                pick = pick or (ranked[1] if len(ranked) > 1 else (ranked[0] if ranked else None))
            elif sk == 'trinket2':
                for cand in ranked:
                    if cand['id'] != used_trinket1:
                        pick = cand
                        break
                pick = pick or (ranked[1] if len(ranked) > 1 else (ranked[0] if ranked else None))
            elif sk == 'off':
                if not main_is_2h and ranked:
                    main_id = default_loadout.get('main', {}).get('itemId')
                    pick = next((i for i in ranked if i['id'] != main_id or not i.get('unique')), None)
            else:
                pick = ranked[0] if ranked else None

            if pick:
                if sk == 'finger1':
                    used_finger1 = pick['id']
                elif sk == 'trinket1':
                    used_trinket1 = pick['id']
                elif sk == 'main':
                    main_is_2h = (pick.get('invType') == 17)
                e_list = enchants_out.get(pk) or enchants_out.get(sk) or []
                default_loadout[sk] = dict(
                    itemId=pick['id'],
                    enchantId=e_list[0]['enchantId'] if (e_list and stage in ('p1', 'pre')) else 0,
                )

        default_code = encode_gigp1(
            cls_u, spec_id, default_loadout,
            f"{CLASS_BY_ID[cls_u]['name']}{sdef['name']}·{stage_info['short']}",
        )
        return dict(
            cls=cls_u,
            className=CLASS_BY_ID[cls_u]['name'],
            classColor=CLASS_BY_ID[cls_u]['color'],
            spec=spec_id,
            specName=sdef['name'],
            role=sdef['role'],
            style=sdef['style'],
            stage=stage,
            slots=slots_out,
            enchants=enchants_out,
            hasMarket=bool(book),
            sets=sets_info,
            defaultLoadout=default_loadout,
            defaultCode=default_code,
        )

    def resolve_items(self, ids: list[int], book=None) -> dict:
        imap, sets_info = self._enrich_items(ids, book)
        return dict(items=imap, sets=sets_info)

    def search_slot_items(self, cls: str, slot: str, q: str = '', book=None, limit: int = 24) -> list[dict]:
        """Search all encyclopedia gear items matching a slot for custom loadout replacement."""
        cls_u = (cls or 'WARRIOR').upper()
        cdef = CLASS_BY_ID.get(cls_u)
        if not cdef:
            raise ValueError(f'未知职业: {cls_u}')
        pk = POOL_SLOT.get(slot, slot)
        invs = sorted(SLOT_INV_TYPES.get(pk, set()))
        if not invs:
            return []
        where = ['is_gear=1', f"inv_type IN ({','.join('?' for _ in invs)})",
                 "name NOT LIKE '%QA%' AND name NOT LIKE '%Test%' AND name NOT LIKE '%测试%'"]
        args: list = list(invs)
        if pk in ('head', 'shoulder', 'chest', 'wrist', 'hands', 'waist', 'legs', 'feet'):
            where.append('class_id=4 AND subclass_id<=?')
            args.append(cdef['armorMax'])
        elif pk == 'ranged':
            if cdef['relicSub']:
                where.append('class_id=4 AND subclass_id=?')
                args.append(cdef['relicSub'])
            else:
                rsubs = sorted(cdef['rangedSubs'])
                where.append(f"class_id=2 AND subclass_id IN ({','.join('?' for _ in rsubs)})")
                args.extend(rsubs)
        q = (q or '').strip()
        if q:
            if re.fullmatch(r'#?\d+', q):
                where.append('id=?')
                args.append(int(q.lstrip('#')))
            else:
                tw, ta = self._enc._token_clause(q, ['name', 'name_en', 'gear_src', 'exchange_cost'])
                where.append(f'({tw})')
                args.extend(ta)
        with closing(self._enc._conn()) as con:
            rows = con.execute(
                f"SELECT id FROM items WHERE {' AND '.join(where)} ORDER BY quality DESC, ilvl DESC, id ASC LIMIT ?",
                [*args, max(5, min(50, limit))],
            ).fetchall()
        iids = [int(r[0]) for r in rows]
        imap, _ = self._enrich_items(iids, book)
        return [imap[i] for i in iids if i in imap]

    def talents_meta(self) -> dict:
        d = self.ensure_ready()
        t = d['talents']
        return dict(
            classes=[dict(id=c['id'], gi=c['gi'], name=c['name'], color=c['color'],
                          specs=[dict(id=s['id'], name=s['name'], role=s['role'], tree=s['tree'])
                                 for s in SPEC_DEFS[c['id']]],
                          planCount=len(t['plans'].get(c['id']) or []))
                     for c in CLASS_DEFS],
            raids=t.get('raids') or [],
        )

    def talents_class(self, cls: str) -> dict:
        d = self.ensure_ready()
        cls_u = (cls or 'WARRIOR').upper()
        if cls_u not in CLASS_BY_ID:
            raise ValueError(f'未知职业: {cls_u}')
        cdef = CLASS_BY_ID[cls_u]
        t = d['talents']
        return dict(
            cls=cls_u,
            gi=cdef['gi'],
            name=cdef['name'],
            color=cdef['color'],
            specs=[dict(id=s['id'], name=s['name'], role=s['role'], tree=s['tree'])
                   for s in SPEC_DEFS[cls_u]],
            trees=t['trees'].get(cls_u) or [],
            plans=t['plans'].get(cls_u) or [],
            bossBuilds=t['bossBuilds'].get(cls_u) or {},
            raids=t.get('raids') or [],
        )


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='Build Gear Hall & Talent Hall local cache')
    ap.add_argument('--rebuild', action='store_true')
    ns = ap.parse_args()
    if ns.rebuild or not HALLS_CACHE.is_file():
        p = build_halls_cache(HALLS_CACHE)
        print(f'Built: {p} ({p.stat().st_size / 1024:.1f} KB)')
    h = Halls(HALLS_CACHE)
    b = h.gear_bis('WARRIOR', 'Arms', 'p1')
    print('Warrior Arms P1 head top 5:', [(x['rank'], x['name'], x['rankTag'], x['sources'][0]['text'] if x['sources'] else '') for x in b['slots']['head'][:5]])
    print('Warrior Arms P1 default GIGP1:', b['defaultCode'])
    dec = decode_gigp1(b['defaultCode'])
    print('Decoded GIGP1 slots:', len(dec['slots']), 'name:', dec['name'])
    tc = h.talents_class('HUNTER')
    print('Hunter trees lens:', [len(tr['nodes']) for tr in tc['trees']], 'plans:', len(tc['plans']))
