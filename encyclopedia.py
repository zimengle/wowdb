"""Comprehensive local WoW Infinite (1.60.1) Encyclopedia database builder & query engine.

Reads only static local client DB2 files, QuestieDB baked TOC CBOR metadata,
and DungeonsForever* Lua data literals (never executes third-party Lua).
Caches a unified, indexed SQLite database at `data/wow_encyclopedia.sqlite`
so runtime queries execute in milliseconds.
"""
from __future__ import annotations

import base64
from collections import defaultdict, deque
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import struct
import sys
import tempfile
import threading
import time
import zlib

import atlas
import build_db
import engine
import leveling
import market
import t05
from item_prices import dbc_records, ITEM_SPARSE_HASH, no_vendor_ids, sell_price, sparse_parts
from paths import BASE, CLIENT, DB, PROF, ROOT

ENCYC_DB = BASE / 'data' / 'wow_encyclopedia.sqlite'
SCHEMA_VER = 11

ADDONS = CLIENT / 'Interface' / 'AddOns'
SPELL_TOC = ADDONS / 'DungeonsForeverSpell/DungeonsForeverSpell.toc'
LEGACY_BOOK = ADDONS / 'DungeonsForeverSpell/Core/Data/Data_SpellBook.lua'
CLASS_QUESTS = ADDONS / 'DungeonsForeverClass/Core/Data/Data_ClassQuest.lua'
TALENT_TREES = ADDONS / 'DungeonsForeverClass/Core/Data/Data_TalentTrees.lua'
LOOT_TOKENS = ADDONS / 'DungeonsForever/Core/Data/Data_LootToken.lua'
GEAR_VENDOR_GOODS = ADDONS / 'DungeonsForeverGear' / 'Core' / 'Data' / 'Data_GearVendorGoods.lua'

# Infinite 1.60.1 race & class bitmasks (from QuestieDB expansions.lua)
ALLIANCE_RACE_MASK = 1 | 4 | 8 | 64 | 1024 | 2097152 | 16777216 | (1 << 32)
HORDE_RACE_MASK = 2 | 16 | 32 | 128 | 256 | 512 | 33554432 | (1 << 33)

CLASS_BITS = [
    (1, 'WARRIOR', '战士'),
    (2, 'PALADIN', '圣骑士'),
    (4, 'HUNTER', '猎人'),
    (8, 'ROGUE', '潜行者'),
    (16, 'PRIEST', '牧师'),
    (64, 'SHAMAN', '萨满祭司'),
    (128, 'MAGE', '法师'),
    (256, 'WARLOCK', '术士'),
    (1024, 'DRUID', '德鲁伊'),
]
CLASS_ZH = {tag: zh for _, tag, zh in CLASS_BITS}

NPC_RANKS = {0: '普通', 1: '精英', 2: '稀有精英', 3: '首领', 4: '稀有'}

# ItemSparse StatModifier_bonusStat enum -> Chinese label (Classic + Infinite 1.60.1 full 1..140)
STAT_NAMES = {
    1: '生命值', 3: '敏捷', 4: '力量', 5: '智力', 6: '精神', 7: '耐力',
    12: '防御技能', 13: '躲闪', 14: '招架', 15: '格挡',
    16: '近战命中', 17: '远程命中', 18: '法术命中',
    19: '近战暴击', 20: '远程暴击', 21: '法术暴击',
    28: '近战急速', 29: '远程急速', 30: '法术急速',
    31: '命中', 32: '暴击', 35: '韧性', 36: '急速', 37: '精准',
    38: '攻击强度', 39: '远程攻强', 41: '治疗效果', 42: '法术伤害',
    43: '每5秒回蓝', 44: '护甲穿透', 45: '法术强度', 46: '每5秒回血',
    47: '法术穿透', 48: '格挡值', 50: '护甲',
    51: '火焰抗性', 52: '冰霜抗性', 53: '神圣抗性', 54: '暗影抗性',
    55: '自然抗性', 56: '奥术抗性',
    # Infinite 1.60.1 school damage, weapon/profession skills, school pen, all-res, vs-creature AP/SP
    83: '武器伤害',
    84: '神圣法术伤害', 85: '火焰法术伤害', 86: '自然法术伤害',
    87: '冰霜法术伤害', 88: '暗影法术伤害', 89: '奥术法术伤害',
    90: '双手斧技能', 91: '双手锤技能', 92: '双手剑技能',
    93: '斧类武器技能', 94: '弓箭技能', 95: '弩技能', 96: '匕首技能',
    97: '双武器技能', 98: '拳套技能', 99: '枪械技能', 100: '锤类武器技能',
    101: '长柄武器技能', 102: '法杖技能', 103: '剑类武器技能',
    104: '投掷武器技能', 105: '魔杖技能',
    106: '炼金术技能', 107: '锻造技能', 108: '烹饪技能', 109: '附魔技能',
    110: '工程学技能', 111: '急救技能', 112: '草药学技能', 113: '采矿技能',
    114: '剥皮技能', 115: '烹饪技能', 116: '裁缝技能', 117: '钓鱼技能',
    118: '神圣法术穿透', 119: '火焰法术穿透', 120: '自然法术穿透',
    121: '冰霜法术穿透', 122: '暗影法术穿透', 123: '奥术法术穿透',
    124: '所有抗性',
    125: '对人形生物攻强', 126: '对巨人攻强', 127: '对恶魔攻强', 128: '对亡灵攻强',
    129: '对龙类攻强', 130: '对元素生物攻强', 131: '对野兽攻强', 132: '对机械攻强',
    133: '对人形生物法伤', 134: '对巨人法伤', 135: '对恶魔法伤', 136: '对亡灵法伤',
    137: '对龙类法伤', 138: '对元素生物法伤', 139: '对野兽法伤', 140: '对机械法伤',
}

# Infinite 1.60.1 CombatRatings.txt (fid=1391669) exact rating-to-% divisors
COMBAT_RATING_DIVISORS = {
    13: 12.0, 14: 15.0, 15: 5.0,
    16: 10.0, 17: 10.0, 18: 10.0, 31: 10.0,
    19: 14.0, 20: 14.0, 21: 14.0, 32: 14.0,
    28: 10.0, 29: 10.0, 30: 10.0, 36: 10.0,
    37: 10.0,
}

# Canonical WoW tooltip primary stat ordering (Str, Agi, Sta, Int, Spi)
PRIMARY_STAT_ORDER = {4: 0, 3: 1, 7: 2, 5: 3, 6: 4, 1: 5}

# ItemPriceBase.db2 (fid=1121231) exact vendor price multipliers (verified 313/313 vs live ForeverAH)
PRICE_QUAL_MULT = {0: 0.5, 1: 0.75, 2: 1.25, 3: 1.5, 4: 2.0, 5: 3.0}
PRICE_WEAPON_SLOT_MULT = {13: 1.0, 21: 1.0, 22: 1.0, 17: 1.25, 15: 0.75, 25: 0.75, 26: 0.75}
PRICE_ARMOR_SLOT_MULT = {
    1: 0.75, 2: 1.0, 3: 0.75, 5: 1.0, 6: 0.5, 7: 1.0, 8: 0.75, 9: 0.5, 10: 0.5,
    11: 1.0, 12: 1.0, 14: 1.6, 16: 0.75, 20: 1.0, 23: 1.0, 28: 0.55,
}
PRICE_ARMOR_MAT_MULT = {1: 1.0, 2: 1.25, 3: 1.5, 4: 1.75}
PRICE_ARMOR_MAT_SLOTS = frozenset({1, 3, 5, 6, 7, 8, 9, 10, 20})

# Equip slot -> RandPropPoints column index (0..4)
SLOT_BUDGET_IDX = {
    1: 0, 5: 0, 7: 0, 17: 0, 20: 0,
    3: 1, 6: 1, 8: 1, 10: 1, 12: 1,
    2: 2, 9: 2, 11: 2, 14: 2, 16: 2, 23: 2,
    13: 3, 15: 3, 21: 3, 22: 3, 25: 3, 26: 3, 28: 3,
}

EFFECT_TRIGGER_ZH = {
    0: '使用',
    1: '装备',
    2: '击中时可能',
    4: '灵魂石',
    5: '使用时',
    6: '学会',
}

# Caster stat IDs used to identify caster weapons when picking ItemDamage*Caster table
# (Excludes Spirit=6 since many Classic melee weapons/polearms have Spirit)
CASTER_STAT_IDS = frozenset({5, 18, 21, 30, 41, 42, 43, 45, 47, 84, 85, 86, 87, 88, 89, 133, 134, 135, 136, 137, 138, 139, 140})
SORT_KEY_ZH = {
    -1: '史诗', -21: '万圣节', -22: '节日活动', -23: '幽暗城', -24: '草药学',
    -25: '战场', -41: '悼念日', -61: '术士职业', -81: '战士职业', -82: '萨满职业',
    -101: '钓鱼', -121: '锻造', -141: '圣骑士职业', -161: '法师职业', -162: '潜行者职业',
    -181: '炼金术', -182: '制皮', -201: '工程学', -221: '藏宝图', -241: '锦标赛',
    -261: '猎人职业', -262: '牧师职业', -263: '德鲁伊职业', -264: '裁缝',
    -284: '特殊任务', -304: '烹饪', -324: '急救', -344: '传说任务',
    -364: '暗月马戏团', -365: '安其拉之战', -366: '春节', -367: '声望任务',
    -368: '天灾入侵', -369: '仲夏火焰节', -370: '美酒节', -374: '复活节',
    -375: '感恩节', -376: '情人节', -378: '儿童周', -398: '骑术',
    -402: '收获节', -404: '冬幕节',
}

# Raids present in DungeonsForever/Data_DungeonLoot.lua (not listed in Data_Dungeons.lua)
EXTRA_RAIDS = [
    dict(id='onyxias_lair', name='奥妮克希亚的巢穴', nameEn="Onyxia's Lair",
         levelMin=60, levelMax=60, isNew=False, isRaid=True, zone='尘泥沼泽'),
    dict(id='hyjal_summit', name='海加尔峰', nameEn='Hyjal Summit',
         levelMin=60, levelMax=60, isNew=True, isRaid=True, zone='海加尔山'),
    dict(id='barrow_deeps', name='兽穴深处', nameEn='Barrow Deeps',
         levelMin=60, levelMax=60, isNew=True, isRaid=True, zone='海加尔山'),
]
RAID_LOOT_GROUPS = {'未明确归属', '小怪', '图纸'}

STANDING_LABELS = {
    'friendly': '友善', 'honored': '尊敬', 'revered': '崇敬', 'exalted': '崇拜',
    'neutral': '中立',
}

FACTION_GROUPS = {
    'alliance': '联盟主城', 'horde': '部落主城', 'cartel': '热砂集团',
    'allianceForces': '联盟战场', 'hordeForces': '部落战场',
    'bg': '战场声望', 'other': '艾泽拉斯阵营', 'db2': '游戏阵营',
}


def _cbor_loads(data: bytes):
    """Minimal pure-Python RFC 8949 CBOR decoder (handles QuestieDB & DungeonsForever)."""
    mv = memoryview(data)

    def uval(ai: int, i: int):
        if ai < 24:
            return ai, i
        if ai == 24:
            return mv[i], i + 1
        if ai == 25:
            return struct.unpack_from('>H', mv, i)[0], i + 2
        if ai == 26:
            return struct.unpack_from('>I', mv, i)[0], i + 4
        if ai == 27:
            return struct.unpack_from('>Q', mv, i)[0], i + 8
        raise ValueError(f'Unsupported CBOR additional info {ai}')

    def dec(i: int):
        ib = mv[i]
        i += 1
        mt = ib >> 5
        ai = ib & 31
        if mt == 0:
            return uval(ai, i)
        if mt == 1:
            v, i = uval(ai, i)
            return -1 - v, i
        if mt == 2:
            ln, i = uval(ai, i)
            return bytes(mv[i:i + ln]), i + ln
        if mt == 3:
            ln, i = uval(ai, i)
            return bytes(mv[i:i + ln]).decode('utf-8', errors='replace'), i + ln
        if mt == 4:
            if ai == 31:
                out = []
                while mv[i] != 0xff:
                    v, i = dec(i)
                    out.append(v)
                return out, i + 1
            ln, i = uval(ai, i)
            out = []
            for _ in range(ln):
                v, i = dec(i)
                out.append(v)
            return out, i
        if mt == 5:
            if ai == 31:
                out = {}
                while mv[i] != 0xff:
                    k, i = dec(i)
                    v, i = dec(i)
                    out[k] = v
                return out, i + 1
            ln, i = uval(ai, i)
            out = {}
            for _ in range(ln):
                k, i = dec(i)
                v, i = dec(i)
                out[k] = v
            return out, i
        if mt == 6:
            _, i = uval(ai, i)
            return dec(i)
        if mt == 7:
            if ai == 20:
                return False, i
            if ai == 21:
                return True, i
            if ai in (22, 23):
                return None, i
            if ai == 25:
                return struct.unpack_from('>e', mv, i)[0], i + 2
            if ai == 26:
                return struct.unpack_from('>f', mv, i)[0], i + 4
            if ai == 27:
                return struct.unpack_from('>d', mv, i)[0], i + 8
            if ai < 24:
                return ai, i
            return mv[i], i + 1
        raise ValueError(f'Unsupported CBOR major type {mt}')

    return dec(0)[0]


def _s(v) -> str:
    if v is None:
        return ''
    if isinstance(v, bytes):
        return v.decode('utf-8', errors='replace')
    return str(v)


def _int(v, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _load_toc_meta(toc_path: Path) -> dict[str, str]:
    meta: dict[str, str] = {}
    if not toc_path.is_file():
        return meta
    with toc_path.open('r', encoding='utf-8', errors='replace') as f:
        for line in f:
            if line.startswith('## X-'):
                k, sep, v = line[3:].partition(':')
                if sep:
                    meta[k.strip()] = v.strip()
    return meta


def _toc_stored(meta: dict[str, str], key: str) -> str | None:
    v = meta.get(key)
    if v is None:
        return None
    if len(v) >= 3 and v[0] == '~' and v[-1] == '~' and v[1:-1].isdigit():
        parts = int(v[1:-1])
        buf = []
        for i in range(1, parts + 1):
            p = meta.get(f'{key}-{i}')
            if p is None:
                return None
            buf.append(p)
        return ''.join(buf)
    return v


def _toc_cbor(meta: dict[str, str], key: str, compressed: bool = False):
    raw = _toc_stored(meta, key)
    if not raw:
        return None
    try:
        b = base64.b64decode(raw)
        if compressed:
            b = zlib.decompress(b)
        return _cbor_loads(b)
    except Exception:
        return None


def _quest_faction(req_races: int) -> str:
    if not req_races or req_races < 0:
        return 'N'
    a = bool(req_races & ALLIANCE_RACE_MASK)
    h = bool(req_races & HORDE_RACE_MASK)
    if a and not h:
        return 'A'
    if h and not a:
        return 'H'
    return 'N'


def _decode_classes(mask: int) -> list[str]:
    if not mask or mask <= 0:
        return []
    out = [zh for bit, _, zh in CLASS_BITS if mask & bit]
    return [] if len(out) >= 9 else out


def _as_int_list(val) -> list[int]:
    if isinstance(val, int) and val > 0:
        return [val]
    if isinstance(val, (list, tuple)):
        out = []
        for x in val:
            if isinstance(x, int) and x > 0:
                out.append(x)
            elif isinstance(x, (list, tuple)) and x and isinstance(x[0], int) and x[0] > 0:
                out.append(x[0])
        return out
    if isinstance(val, dict):
        return [int(v) for v in val.values() if isinstance(v, int) and v > 0]
    return []


def _u32_to_f32(u: int) -> float:
    return struct.unpack('<f', struct.pack('<I', int(u) & 0xffffffff))[0]


def _calc_dynamic_sell_price(ipb: dict[int, tuple[float, float]], cls_id: int, sub_id: int,
                             inv_type: int, ilvl: int, quality: int, price_rand: float) -> int:
    """Compute Blizzard dynamic vendor sell price from ItemPriceBase.db2 when Flags[1] & 0x4000 == 0."""
    if cls_id not in (2, 4) or ilvl not in ipb:
        return 0
    pv = price_rand if 0.05 <= price_rand <= 10.0 else 1.0
    base = ipb[ilvl][1 if cls_id == 2 else 0]
    if base <= 0:
        return 0
    qm = PRICE_QUAL_MULT.get(quality, 1.0)
    if cls_id == 2:
        sm = PRICE_WEAPON_SLOT_MULT.get(inv_type, 1.0)
    else:
        sm = PRICE_ARMOR_SLOT_MULT.get(inv_type, 1.0)
        if sub_id in PRICE_ARMOR_MAT_MULT and inv_type in PRICE_ARMOR_MAT_SLOTS:
            # Half-up round to 2 decimals (0.625->0.63, 0.9375->0.94, 0.875->0.88)
            sm = int(sm * PRICE_ARMOR_MAT_MULT[sub_id] * 100.0 + 0.5) / 100.0
    buy_copper = int(base * qm * sm * pv)
    # ItemClass.db2 (fid=1140189): Weapon (2) & Armor (4) PriceModifier = 0.2
    return int(buy_copper * 0.2)


def _parse_item_sparse_full(blob: bytes) -> dict | None:
    """Parse Infinite 1.60.1 (wowf) ItemSparse inline blob into full stats, flags & combat fields."""
    parts = sparse_parts(blob)
    if not parts:
        return None
    raw_strings, fixed, flags = parts
    strs = [s.decode('utf-8', errors='replace') for s in raw_strings]
    name = strs[4].strip() or strs[3].strip() or strs[0].strip()
    desc = strs[0].strip()
    dmg_var = struct.unpack_from('<f', fixed, 4)[0]
    if not (0.0 <= dmg_var <= 1.0):
        dmg_var = 0.5
    dmg_mod = struct.unpack_from('<f', fixed, 16)[0]
    if not (-500.0 <= dmg_mod <= 500.0):
        dmg_mod = 0.0
    stat_raw = []
    for k in range(10):
        st = struct.unpack_from('<i', fixed, 116 + k * 4)[0]
        pct = struct.unpack_from('<i', fixed, 76 + k * 4)[0]
        if st in STAT_NAMES and pct != 0:
            stat_raw.append((st, pct))
    raw_stack = struct.unpack_from('<i', fixed, 156)[0]
    price_rand = struct.unpack_from('<f', fixed, 196)[0]
    if not (0.05 <= price_rand <= 10.0):
        price_rand = 1.0
    flags0, flags1, flags2, flags3, flags4 = flags
    return dict(
        name=name,
        description=desc,
        dmg_var=dmg_var,
        dmg_mod=dmg_mod,
        stat_raw=stat_raw,
        max_stack=raw_stack if 1 <= raw_stack <= 100_000 else 1,
        sell_copper=struct.unpack_from('<I', fixed, 180)[0],
        buy_copper=struct.unpack_from('<I', fixed, 184)[0],
        price_rand=price_rand,
        flags0=flags0,
        flags1=flags1,
        flags2=flags2,
        flags3=flags3,
        flags4=flags4,
        delay_ms=struct.unpack_from('<H', fixed, 272)[0],
        ilvl=struct.unpack_from('<H', fixed, 280)[0],
        bonding=fixed[293],
        req_lv=fixed[298],
        inv_type=fixed[299],
        quality=fixed[300],
    )


def _read_dbcache_hotfixes() -> dict:
    """Read live Infinite server hotfix records from Cache/ADB/zhCN/DBCache.bin (XFTH v9)."""
    out = {
        'item_sparse': {},    # iid -> bytes
        'item': {},           # iid -> (class_id, sub_id, inv_type, icon_id)
        'item_effect': {},    # ie_id -> (trigger_type, spell_id)
        'item_x_effect': {},  # rid -> (ie_id, item_id)
        'item_set_spell': {}, # rid -> (set_id, threshold, spell_id)
        'item_mod_app': {},   # item_id -> appearance_id
        'spell_desc': {},     # sid -> (subtext, description)
        'spell_name': {},     # sid -> name
        'spell_effect': {},   # se_rid -> (sid, idx, period_ms, chain, var_f32, bp_f32)
    }
    for th, rid, st, pl in dbc_records():
        dsz = len(pl)
        if st == 1:
            if th == ITEM_SPARSE_HASH:
                out['item_sparse'][rid] = pl
            elif th == 0x50238ec2 and dsz >= 17:
                out['item'][rid] = (pl[0], pl[4], pl[6], struct.unpack_from('<I', pl, 13)[0])
            elif th == 0x4002a5b1 and dsz >= 18:
                out['item_effect'][rid] = (pl[1], struct.unpack_from('<I', pl, 14)[0])
            elif th == 0x00cb674f and dsz >= 8:
                ie_id, item_id = struct.unpack_from('<II', pl, 0)
                out['item_x_effect'][rid] = (ie_id, item_id)
            elif th == 0x8645bb79 and dsz >= 13:
                sp_id = struct.unpack_from('<I', pl, 2)[0]
                thr = pl[8]
                set_id = struct.unpack_from('<I', pl, 9)[0]
                out['item_set_spell'][rid] = (set_id, thr, sp_id)
            elif th == 0xe491ac55 and dsz >= 16:
                iid_a = struct.unpack_from('<I', pl, 4)[0]
                app_id = struct.unpack_from('<I', pl, 12)[0]
                if iid_a > 0 and app_id > 0:
                    out['item_mod_app'][iid_a] = app_id
            elif th == 0xe111669e:
                parts = pl.split(b'\x00')
                sub = parts[0].decode('utf-8', errors='replace').strip() if len(parts) > 0 else ''
                desc = parts[1].decode('utf-8', errors='replace').strip() if len(parts) > 1 else ''
                out['spell_desc'][rid] = (sub, desc)
            elif th == 0x46c66698:
                end = pl.find(b'\x00')
                nm = (pl[:end] if end >= 0 else pl).decode('utf-8', errors='replace').strip()
                if nm:
                    out['spell_name'][rid] = nm
            elif th == 0xf04238a5 and dsz >= 136:
                sid = struct.unpack_from('<I', pl, 132)[0]
                idx = struct.unpack_from('<I', pl, 4)[0]
                per = struct.unpack_from('<I', pl, 20)[0]
                chn = struct.unpack_from('<I', pl, 32)[0]
                var = struct.unpack_from('<f', pl, 72)[0]
                bp = struct.unpack_from('<f', pl, 84)[0]
                out['spell_effect'][rid] = (sid, idx, per, chn, var, bp)
        elif st in (2, 3):
            if th == ITEM_SPARSE_HASH:
                out['item_sparse'].pop(rid, None)
            elif th == 0x50238ec2:
                out['item'].pop(rid, None)
            elif th == 0x4002a5b1:
                out['item_effect'].pop(rid, None)
            elif th == 0x00cb674f:
                out['item_x_effect'].pop(rid, None)
            elif th == 0x8645bb79:
                out['item_set_spell'].pop(rid, None)
    return out


def _fmt_num(v: float) -> str:
    if abs(v - round(v)) < 0.05:
        return str(int(round(v)))
    return f'{v:.1f}'.rstrip('0').rstrip('.')


def _fmt_dur_zh(ms: int) -> str:
    if ms <= 0:
        return ''
    sec = ms / 1000.0
    if sec < 60:
        return f'{_fmt_num(sec)}秒'
    if sec < 3600:
        return f'{_fmt_num(sec / 60.0)}分钟'
    return f'{_fmt_num(sec / 3600.0)}小时'


_SPELL_TOK_RE = re.compile(r'\$(\d*)([sSmMoOtTxXdDhHuUaArR])(\d?)')
_SPELL_PROCCD_RE = re.compile(r'\$(\d*)proccooldown', re.IGNORECASE)
_SPELL_EXPR_RE = re.compile(r'\$\{([^}]+)\}(?:\.(\d))?')
_SPELL_PLURAL_RE = re.compile(r'\$[lLgG]([^:;]+):([^;]+);')
_WOW_COLOR_RE = re.compile(r'\|c[0-9a-fA-F]{8}(.*?)\|r')


def _eval_simple_arith(expr: str) -> float | None:
    """Safely evaluate tiny numeric expressions like '300*2' or '12/1000' without eval()."""
    s = expr.strip()
    if not re.fullmatch(r'[0-9.+\-*/()\s]+', s):
        return None
    toks = re.findall(r'\d+(?:\.\d+)?|[+\-*/()]', s)
    pos = [0]

    def parse_expr():
        v = parse_term()
        while pos[0] < len(toks) and toks[pos[0]] in ('+', '-'):
            op = toks[pos[0]]
            pos[0] += 1
            r = parse_term()
            v = v + r if op == '+' else v - r
        return v

    def parse_term():
        v = parse_factor()
        while pos[0] < len(toks) and toks[pos[0]] in ('*', '/'):
            op = toks[pos[0]]
            pos[0] += 1
            r = parse_factor()
            if op == '*':
                v *= r
            elif r != 0:
                v /= r
        return v

    def parse_factor():
        if pos[0] >= len(toks):
            return 0.0
        t = toks[pos[0]]
        if t == '(':
            pos[0] += 1
            v = parse_expr()
            if pos[0] < len(toks) and toks[pos[0]] == ')':
                pos[0] += 1
            return v
        if t == '-':
            pos[0] += 1
            return -parse_factor()
        pos[0] += 1
        return float(t)

    try:
        return parse_expr()
    except Exception:
        return None


def _format_spell_desc(desc: str, spell_id: int, se_by_spell: dict, dur_by_spell: dict,
                       aura_opt_by_spell: dict | None = None,
                       range_by_spell: dict | None = None) -> str:
    """Resolve Blizzard $s1/$d/$o2/$t1/$x1/$h/$r/$proccooldown/${...} spell description placeholders."""
    if not desc:
        return ''
    aura_opt_by_spell = aura_opt_by_spell or {}
    range_by_spell = range_by_spell or {}
    txt = _WOW_COLOR_RE.sub(r'\1', desc)
    txt = _SPELL_PLURAL_RE.sub(r'\1', txt)

    def repl_proccd(m):
        sid = int(m.group(1)) if m.group(1) else spell_id
        ao = aura_opt_by_spell.get(sid)
        if ao and ao[1] > 0:
            return _fmt_num(ao[1] / 1000.0)
        return ''

    txt = _SPELL_PROCCD_RE.sub(repl_proccd, txt)

    def resolve_scalar(ref_sid: int, code: str, idx_s: str, numeric_only: bool = False) -> str:
        sid = ref_sid or spell_id
        c = code.lower()
        idx = (int(idx_s) - 1) if idx_s.isdigit() and int(idx_s) > 0 else 0
        effs = se_by_spell.get(sid, {})
        eff = effs.get(idx)
        dur_ms = dur_by_spell.get(sid, 0)
        if c == 'r':
            rng = range_by_spell.get(sid, 0.0)
            if rng > 0:
                return _fmt_num(rng)
            return '0' if numeric_only else ''
        if c == 'h':
            ao = aura_opt_by_spell.get(sid)
            if ao and ao[0] > 0:
                return str(min(100, ao[0]))
            return '0' if numeric_only else ''
        if c == 'd':
            if numeric_only:
                return _fmt_num(dur_ms / 1000.0) if dur_ms > 0 else '0'
            return _fmt_dur_zh(dur_ms) or '一段时间内'
        if c in ('s', 'm'):
            if not eff:
                return ''
            per, chn, var, bp = eff
            val = abs(bp)
            if not numeric_only and 0.001 < var < 1.0 and val > 0:
                lo = max(1, int(round(val * (1.0 - var / 2.0))))
                hi = max(lo, int(round(val * (1.0 + var / 2.0))))
                if lo != hi:
                    return f'{lo}到{hi}'
            return _fmt_num(val)
        if c == 'o':
            if not eff:
                return ''
            per, chn, var, bp = eff
            val = abs(bp)
            if per > 0 and dur_ms > 0:
                ticks = max(1, int(round(dur_ms / per)))
                return _fmt_num(val * ticks)
            return _fmt_num(val)
        if c == 't':
            if not eff or eff[0] <= 0:
                return ''
            return _fmt_num(eff[0] / 1000.0)
        if c == 'x':
            if not eff or eff[1] <= 0:
                return '1'
            return str(eff[1])
        return ''

    def repl_expr(m):
        inner = m.group(1)
        prec = m.group(2)
        subbed = _SPELL_TOK_RE.sub(
            lambda tm: resolve_scalar(int(tm.group(1)) if tm.group(1) else 0, tm.group(2), tm.group(3), True) or '0',
            inner,
        )
        val = _eval_simple_arith(subbed)
        if val is None:
            return ''
        val = abs(val)
        if prec and prec.isdigit():
            return f'{val:.{int(prec)}f}'
        return _fmt_num(val)

    txt = _SPELL_EXPR_RE.sub(repl_expr, txt)
    txt = _SPELL_TOK_RE.sub(
        lambda m: resolve_scalar(int(m.group(1)) if m.group(1) else 0, m.group(2), m.group(3), False),
        txt,
    )
    txt = re.sub(r'\s+', ' ', txt.replace('\r', ' ').replace('\n', ' ')).strip()
    return txt


def _extract_casc_extras(db_spells: dict | None = None):
    """Extract icons, exact numeric stats, armor, weapon DPS/damage, item effects,
    classic set bonuses, areas, factions, and Infinite hotfixed items from CASC DB2 + DBCache.bin."""
    icons: dict[int, int] = {}
    item_computed: dict[int, dict] = {}
    hotfix_items: dict[int, dict] = {}
    item_sets: list[dict] = []
    set_bonuses: dict[int, list[list]] = {}
    areas: dict[int, tuple[str, str, int]] = {}
    factions: dict[int, tuple[str, str, int]] = {}

    hf = _read_dbcache_hotfixes()
    wowdb_dir = BASE / 'vendor' / 'wowdb'
    if not (ROOT / 'Data').is_dir() or not wowdb_dir.is_dir():
        return icons, item_computed, hotfix_items, item_sets, set_bonuses, areas, factions
    try:
        if str(wowdb_dir) not in sys.path:
            sys.path.insert(0, str(wowdb_dir))
        from backend.casc_reader import CASCStorage
        from backend.db2_parser import (
            parse_wdc_db2, map_area_table, map_faction_table, map_item_set_table,
        )
        from backend.schema import DB2_FILE_DATA_IDS

        extra_fids = {
            'RandPropPoints.db2': 1310245,
            'ItemArmorQuality.db2': 1283021,
            'ItemArmorTotal.db2': 1283022,
            'ArmorLocation.db2': 1284818,
            'ItemArmorShield.db2': 1277741,
            'ItemDamageTwoHand.db2': 1277738,
            'ItemDamageOneHand.db2': 1277739,
            'ItemDamageAmmo.db2': 1277740,
            'ItemDamageOneHandCaster.db2': 6156256,
            'ItemDamageTwoHandCaster.db2': 6156257,
            'ItemDamageWand.db2': 6156258,
            'ItemEffect.db2': 969941,
            'ItemXItemEffect.db2': 3177687,
            'ItemSetSpell.db2': 1314689,
            'SpellEffect.db2': 1140088,
            'SpellMisc.db2': 1003144,
            'SpellDuration.db2': 1137828,
            'SpellAuraOptions.db2': 1139952,
            'SpellRange.db2': 1146820,
            'ItemPriceBase.db2': 1121231,
            'ItemModifiedAppearance.db2': 982457,
            'ItemAppearance.db2': 982462,
        }
        DB2_FILE_DATA_IDS.update(extra_fids)

        casc = CASCStorage(ROOT / 'Data', ROOT, product='wowf', logger=lambda *a: None)
        casc.open()

        # 1. Item.db2 + DBCache Item + ItemModifiedAppearance/ItemAppearance fallback icons
        item_meta: dict[int, tuple[int, int, int, int]] = {}
        raw = casc.extract_db2_by_fid(DB2_FILE_DATA_IDS['Item.db2'])
        if raw:
            tbl = parse_wdc_db2(raw)
            for rid, flds in tbl.records:
                iid = int(rid)
                cls_id = int(flds[0]) if len(flds) > 0 and isinstance(flds[0], int) else 0
                sub_id = int(flds[1]) if len(flds) > 1 and isinstance(flds[1], int) else 0
                inv_t = int(flds[4]) if len(flds) > 4 and isinstance(flds[4], int) else 0
                ico = int(flds[7]) if len(flds) > 7 and isinstance(flds[7], int) and flds[7] > 0 else 0
                item_meta[iid] = (cls_id, sub_id, inv_t, ico)
                if ico:
                    icons[iid] = ico
        for iid, tup in hf['item'].items():
            item_meta[iid] = tup
            if tup[3] > 0:
                icons[iid] = tup[3]

        app_icons: dict[int, int] = {}
        raw = casc.extract_db2_by_fid(982462)
        if raw:
            for rid, flds in parse_wdc_db2(raw).records:
                if len(flds) > 2 and isinstance(flds[2], int) and flds[2] > 0:
                    app_icons[int(rid)] = int(flds[2])
        raw = casc.extract_db2_by_fid(982457)
        if raw:
            for _rid, flds in parse_wdc_db2(raw).records:
                if len(flds) > 3 and isinstance(flds[1], int) and isinstance(flds[3], int):
                    iid_a, app_id = int(flds[1]), int(flds[3])
                    if not icons.get(iid_a) and app_id in app_icons:
                        icons[iid_a] = app_icons[app_id]
        for iid_a, app_id in hf['item_mod_app'].items():
            if not icons.get(iid_a) and app_id in app_icons:
                icons[iid_a] = app_icons[app_id]

        # 2. Scaling tables: RandPropPoints, Armor, Shield, Weapon Damage
        rpp: dict[int, tuple[list[int], list[int], list[int]]] = {}
        raw = casc.extract_db2_by_fid(1310245)
        if raw:
            for rid, flds in parse_wdc_db2(raw).records:
                if len(flds) >= 10 and isinstance(flds[7], list) and isinstance(flds[8], list) and isinstance(flds[9], list):
                    rpp[int(rid)] = (flds[7], flds[8], flds[9])

        armor_qual: dict[int, list[float]] = {}
        raw = casc.extract_db2_by_fid(1283021)
        if raw:
            for rid, flds in parse_wdc_db2(raw).records:
                if flds and isinstance(flds[0], list) and len(flds[0]) >= 7:
                    armor_qual[int(rid)] = [_u32_to_f32(x) for x in flds[0][:7]]

        armor_total: dict[int, dict[int, float]] = {}
        raw = casc.extract_db2_by_fid(1283022)
        if raw:
            for rid, flds in parse_wdc_db2(raw).records:
                if len(flds) >= 5:
                    armor_total[int(rid)] = {
                        1: _u32_to_f32(flds[1]),
                        2: _u32_to_f32(flds[2]),
                        3: _u32_to_f32(flds[3]),
                        4: _u32_to_f32(flds[4]),
                    }

        armor_loc: dict[int, list[float]] = {}
        raw = casc.extract_db2_by_fid(1284818)
        if raw:
            for rid, flds in parse_wdc_db2(raw).records:
                if len(flds) >= 4:
                    armor_loc[int(rid)] = [_u32_to_f32(flds[i]) for i in range(4)]

        armor_shield: dict[int, list[float]] = {}
        raw = casc.extract_db2_by_fid(1277741)
        if raw:
            for rid, flds in parse_wdc_db2(raw).records:
                if flds and isinstance(flds[0], int):
                    idx = raw.find(struct.pack('<Q', flds[0] & 0xffffffffffffffff))
                    if idx >= 0 and idx + 28 <= len(raw):
                        armor_shield[int(rid)] = list(struct.unpack_from('<7f', raw, idx))

        def load_dmg_table(fid: int) -> dict[int, list[float]]:
            out_t: dict[int, list[float]] = {}
            rb = casc.extract_db2_by_fid(fid)
            if rb:
                for rid, flds in parse_wdc_db2(rb).records:
                    if len(flds) >= 2 and isinstance(flds[1], list) and len(flds[1]) >= 7:
                        out_t[int(rid)] = [_u32_to_f32(x) for x in flds[1][:7]]
            return out_t

        dmg_2h = load_dmg_table(1277738)
        dmg_1h = load_dmg_table(1277739)
        dmg_ammo = load_dmg_table(1277740)
        dmg_1h_caster = load_dmg_table(6156256)
        dmg_2h_caster = load_dmg_table(6156257)
        dmg_wand = load_dmg_table(6156258)

        ipb: dict[int, tuple[float, float]] = {}
        raw = casc.extract_db2_by_fid(1121231)
        if raw:
            for _rid, flds in parse_wdc_db2(raw).records:
                if len(flds) >= 3 and isinstance(flds[0], int):
                    ipb[int(flds[0])] = (_u32_to_f32(flds[1]), _u32_to_f32(flds[2]))

        # 3. SpellDuration + SpellRange + SpellMisc + SpellEffect + Spell descriptions (base + DBCache)
        dur_table: dict[int, int] = {}
        raw = casc.extract_db2_by_fid(1137828)
        if raw:
            for rid, flds in parse_wdc_db2(raw).records:
                if flds and isinstance(flds[0], int):
                    dur_table[int(rid)] = int(flds[0])

        range_table: dict[int, float] = {}
        raw = casc.extract_db2_by_fid(1146820)
        if raw:
            for rid, flds in parse_wdc_db2(raw).records:
                if len(flds) >= 5 and isinstance(flds[4], list) and flds[4]:
                    rng_v = _u32_to_f32(flds[4][0])
                    if 0.0 < rng_v <= 5000.0:
                        range_table[int(rid)] = rng_v

        dur_by_spell: dict[int, int] = {}
        range_by_spell: dict[int, float] = {}
        raw = casc.extract_db2_by_fid(1003144)
        if raw:
            tbl = parse_wdc_db2(raw)
            for rid, flds in tbl.records:
                sid = tbl.relationships.get(rid)
                if sid:
                    if len(flds) > 3 and isinstance(flds[3], int) and flds[3] in dur_table:
                        dur_by_spell[int(sid)] = dur_table[flds[3]]
                    if len(flds) > 5 and isinstance(flds[5], int) and flds[5] in range_table:
                        range_by_spell[int(sid)] = range_table[flds[5]]

        aura_opt_by_spell: dict[int, tuple[int, int]] = {}
        raw = casc.extract_db2_by_fid(1139952)
        if raw:
            tbl = parse_wdc_db2(raw)
            for rid, flds in tbl.records:
                sid = tbl.relationships.get(rid)
                if sid and len(flds) >= 4:
                    pchance = int(flds[3]) & 0xff
                    pcd_ms = int(flds[2]) if isinstance(flds[2], int) else 0
                    aura_opt_by_spell[int(sid)] = (pchance, pcd_ms)

        se_by_spell: dict[int, dict[int, tuple[int, int, float, float]]] = {}
        raw = casc.extract_db2_by_fid(1140088)
        if raw:
            tbl = parse_wdc_db2(raw)
            for rid, flds in tbl.records:
                sid = tbl.relationships.get(rid)
                if sid and len(flds) >= 23:
                    idx = int(flds[2])
                    per = int(flds[6])
                    chn = int(flds[9])
                    var = _u32_to_f32(flds[19])
                    bp = _u32_to_f32(flds[22])
                    se_by_spell.setdefault(int(sid), {})[idx] = (per, chn, var, bp)
        for _serid, (sid, idx, per, chn, var, bp) in hf['spell_effect'].items():
            if sid > 0:
                se_by_spell.setdefault(int(sid), {})[int(idx)] = (int(per), int(chn), float(var), float(bp))

        spell_descs: dict[int, str] = {}
        if DB.is_file():
            with closing(sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True)) as sdb:
                for sid, d in sdb.execute("SELECT spell_id, description FROM spells WHERE description != ''"):
                    if d:
                        spell_descs[int(sid)] = str(d)
        if db_spells:
            for sid, sp in db_spells.items():
                d = _s(sp.get('description'))
                if d and int(sid) not in spell_descs:
                    spell_descs[int(sid)] = d
        for sid, (_sub, desc) in hf['spell_desc'].items():
            if desc:
                spell_descs[int(sid)] = desc

        # 4. ItemEffect + ItemXItemEffect (base + DBCache)
        ie_map: dict[int, tuple[int, int]] = {}
        raw = casc.extract_db2_by_fid(969941)
        if raw:
            for rid, flds in parse_wdc_db2(raw).records:
                if len(flds) >= 7:
                    ie_map[int(rid)] = (int(flds[1]), int(flds[6]))
        for ie_id, tup in hf['item_effect'].items():
            ie_map[int(ie_id)] = tup

        item_effects_ids: dict[int, list[int]] = defaultdict(list)
        raw = casc.extract_db2_by_fid(3177687)
        if raw:
            tbl = parse_wdc_db2(raw)
            for rid, flds in tbl.records:
                iid = tbl.relationships.get(rid)
                if iid and flds and isinstance(flds[0], int):
                    item_effects_ids[int(iid)].append(int(flds[0]))
        for _rid, (ie_id, iid) in hf['item_x_effect'].items():
            if ie_id not in item_effects_ids[iid]:
                item_effects_ids[iid].append(ie_id)

        # 5. ItemSparse (base DB2 + DBCache hotfixes) -> compute exact stats, armor, weapon dmg & effects
        sparse_all: dict[int, dict] = {}
        raw = casc.extract_db2_by_fid(DB2_FILE_DATA_IDS['ItemSparse.db2'])
        if raw:
            tbl = parse_wdc_db2(raw)
            for rid, flds in tbl.records:
                if len(flds) < 2 or not isinstance(flds[1], (bytes, bytearray)):
                    continue
                sp = _parse_item_sparse_full(bytes(flds[1]))
                if sp:
                    sparse_all[int(rid)] = sp
        for iid, blob in hf['item_sparse'].items():
            sp = _parse_item_sparse_full(blob)
            if sp:
                sparse_all[int(iid)] = sp
                cls_id, sub_id, meta_inv, ico = item_meta.get(iid, (0, 0, sp['inv_type'], 0))
                hotfix_items[int(iid)] = dict(
                    name=sp['name'],
                    description=sp['description'],
                    quality=sp['quality'],
                    ilvl=sp['ilvl'],
                    req_lv=sp['req_lv'],
                    class_id=cls_id,
                    subclass_id=sub_id,
                    inv_type=sp['inv_type'] or meta_inv,
                    bonding=sp['bonding'],
                    sell_copper=sp['sell_copper'],
                    buy_copper=sp['buy_copper'],
                    max_stack=sp['max_stack'],
                    delay_ms=sp['delay_ms'],
                    icon_id=ico or icons.get(int(iid), 0),
                )

        for iid, sp in sparse_all.items():
            cls_id, sub_id, meta_inv, _ = item_meta.get(iid, (0, 0, sp['inv_type'], 0))
            inv = sp['inv_type'] or meta_inv
            ilvl = sp['ilvl']
            qual = sp['quality']

            # 5a. Numeric stats from RandPropPoints
            stats_out: list[list[int]] = []
            st_seen: list[int] = []
            sidx = SLOT_BUDGET_IDX.get(inv, -1)
            qcol = 0 if qual >= 4 else (1 if qual == 3 else 2)
            budget = rpp[ilvl][qcol][sidx] if (ilvl in rpp and 0 <= sidx < 5) else 0
            for st, pct in sp['stat_raw']:
                if st not in st_seen:
                    st_seen.append(st)
                if budget > 0:
                    val = int(round(budget * pct / 10000.0))
                    if val == 0:
                        val = 1 if pct > 0 else -1
                    stats_out.append([st, val])

            # 5b. Resolved green item effects (Equip / Use / Chance on Hit)
            effects_out: list[list[str]] = []
            eff_seen: set[tuple[str, str]] = set()
            for ie_id in item_effects_ids.get(iid, ()):
                tup = ie_map.get(ie_id)
                if not tup:
                    continue
                trig, spell_id = tup
                if trig == 6:  # teaches spell (handled separately)
                    continue
                raw_desc = spell_descs.get(spell_id, '')
                if not raw_desc:
                    continue
                fmt_desc = _format_spell_desc(raw_desc, spell_id, se_by_spell, dur_by_spell, aura_opt_by_spell, range_by_spell)
                if not fmt_desc:
                    continue
                tlabel = EFFECT_TRIGGER_ZH.get(trig, '装备')
                key = (tlabel, fmt_desc)
                if key not in eff_seen:
                    eff_seen.add(key)
                    effects_out.append([tlabel, fmt_desc])

            # 5b-2. Infinite 1.60.1 caster/healer weapon auto-generated Spell Power / Healing Power (Flags[4] 0x300 / 0x500)
            f4 = sp.get('flags4', 0)
            is_caster_flag = bool(f4 & 0x100)
            if cls_id == 2 and (f4 & 0x600) and ilvl in rpp:
                base_budget = rpp[ilvl][qcol][0]
                if base_budget > 0:
                    if f4 & 0x400:
                        heal_val = int(base_budget * 3.75)
                        dmg_val = heal_val // 3
                        txt_h = f'使所有法术和魔法效果造成的治疗效果提高最多{heal_val}点，伤害提高最多{dmg_val}点。'
                        if ('装备', txt_h) not in eff_seen:
                            eff_seen.add(('装备', txt_h))
                            effects_out.insert(0, ['装备', txt_h])
                        for sid_add in (41, 42):
                            if sid_add not in st_seen:
                                st_seen.append(sid_add)
                    elif f4 & 0x200:
                        sp_val = int(base_budget * 2.0)
                        txt_s = f'提高法术和魔法效果所造成的伤害和治疗效果，最多{sp_val}点。'
                        if ('装备', txt_s) not in eff_seen:
                            eff_seen.add(('装备', txt_s))
                            effects_out.insert(0, ['装备', txt_s])
                        if 45 not in st_seen:
                            st_seen.append(45)

            # 5c. Exact armor & shield armor (+ ArmorDamageModifier flat bonus armor)
            armor_val = 0
            if cls_id == 4 and ilvl > 0:
                qidx = min(max(qual, 0), 6)
                if sub_id in (1, 2, 3, 4):
                    loc_inv = 5 if inv == 20 else inv
                    if ilvl in armor_total and ilvl in armor_qual and loc_inv in armor_loc:
                        armor_val = int(round(
                            armor_total[ilvl][sub_id] * armor_qual[ilvl][qidx] * armor_loc[loc_inv][sub_id - 1]
                        ))
                elif sub_id == 6 and ilvl in armor_shield:
                    armor_val = int(round(armor_shield[ilvl][qidx]))
                if sp['dmg_mod'] > 0.5:
                    armor_val += int(round(sp['dmg_mod']))

            # 5d. Exact weapon min/max damage & DPS
            dmg_min = 0
            dmg_max = 0
            dps_val = 0.0
            qidx = min(max(qual, 0), 6)
            if cls_id == 2 and sp['delay_ms'] > 0 and ilvl > 0:
                is_caster = is_caster_flag or bool(CASTER_STAT_IDS.intersection(st_seen)) or any(
                    ('法术' in ef[1] or '治疗效果' in ef[1]) for ef in effects_out
                )
                caster_scale = 1.0
                if sub_id == 19:
                    dtbl = dmg_wand
                elif inv in (15, 26):
                    dtbl = dmg_1h_caster
                elif inv == 17:
                    dtbl = dmg_2h_caster if is_caster else dmg_2h
                    if is_caster_flag:
                        caster_scale = 0.80
                else:
                    dtbl = dmg_1h_caster if is_caster else dmg_1h
                    if is_caster_flag:
                        caster_scale = 0.85
                if ilvl in dtbl:
                    eff_dps = dtbl[ilvl][qidx] * caster_scale
                    if not is_caster_flag:
                        eff_dps += sp['dmg_mod']
                    if eff_dps > 0.1:
                        avg = eff_dps * (sp['delay_ms'] / 1000.0)
                        dv = sp['dmg_var']
                        dmg_min = max(1, int(round(avg * (1.0 - dv / 2.0))))
                        dmg_max = max(dmg_min, int(round(avg * (1.0 + dv / 2.0))))
                        dps_val = round(eff_dps, 1)
            elif cls_id == 6 and ilvl in dmg_ammo:
                dps_val = round(dmg_ammo[ilvl][qidx], 1)

            # 5e. Exact Blizzard dynamic vendor sell price (ItemPriceBase.db2 when Flags[1] & 0x4000 == 0)
            dyn_sell = None
            if cls_id in (2, 4) and (sp.get('flags1', 0) & 0x4000) == 0 and ilvl in ipb:
                ds = _calc_dynamic_sell_price(ipb, cls_id, sub_id, inv, ilvl, qual, sp.get('price_rand', 1.0))
                if ds > 0:
                    dyn_sell = ds
                    if iid in hotfix_items:
                        hotfix_items[iid]['sell_copper'] = ds
                        hotfix_items[iid]['buy_copper'] = ds * 5

            if stats_out or st_seen or armor_val or dmg_max or dps_val or effects_out or dyn_sell is not None:
                entry = dict(
                    stats=stats_out,
                    stat_types=st_seen,
                    armor=armor_val,
                    dmg_min=dmg_min,
                    dmg_max=dmg_max,
                    dps=dps_val,
                    effects=effects_out,
                )
                if dyn_sell is not None:
                    entry['sell_copper'] = dyn_sell
                item_computed[iid] = entry

        # 6. ItemSets + ItemSetSpell classic set bonuses
        raw = casc.extract_db2_by_fid(DB2_FILE_DATA_IDS['ItemSet.db2'])
        if raw:
            item_sets = map_item_set_table(parse_wdc_db2(raw))

        raw_set_spells: dict[int, list[tuple[int, int]]] = defaultdict(list)
        raw = casc.extract_db2_by_fid(1314689)
        if raw:
            tbl = parse_wdc_db2(raw)
            for rid, flds in tbl.records:
                set_id = tbl.relationships.get(rid)
                if set_id and len(flds) >= 4:
                    sp_id = int(flds[1])
                    thr = int(flds[3]) & 0xff
                    if sp_id > 0 and thr > 0:
                        raw_set_spells[int(set_id)].append((thr, sp_id))
        for _rid, (set_id, thr, sp_id) in hf['item_set_spell'].items():
            if set_id > 0 and thr > 0 and sp_id > 0:
                if (thr, sp_id) not in raw_set_spells[set_id]:
                    raw_set_spells[set_id].append((thr, sp_id))
        for set_id, pairs in raw_set_spells.items():
            pairs.sort(key=lambda x: (x[0], x[1]))
            out_b = []
            seen_b = set()
            for thr, sp_id in pairs:
                raw_d = spell_descs.get(sp_id, '')
                fmt_d = _format_spell_desc(raw_d, sp_id, se_by_spell, dur_by_spell, aura_opt_by_spell, range_by_spell) if raw_d else ''
                if fmt_d and (thr, fmt_d) not in seen_b:
                    seen_b.add((thr, fmt_d))
                    out_b.append([thr, fmt_d])
            if out_b:
                set_bonuses[set_id] = out_b

        raw = casc.extract_db2_by_fid(DB2_FILE_DATA_IDS['AreaTable.db2'])
        if raw:
            for row in map_area_table(parse_wdc_db2(raw)):
                areas[int(row['area_id'])] = (
                    row.get('name', ''), row.get('zone_name_en', ''), int(row.get('parent_area_id') or 0)
                )

        raw = casc.extract_db2_by_fid(DB2_FILE_DATA_IDS['Faction.db2'])
        if raw:
            for row in map_faction_table(parse_wdc_db2(raw)):
                factions[int(row['faction_id'])] = (
                    row.get('name', ''), row.get('description', ''), int(row.get('parent_faction_id') or 0)
                )
    except Exception:
        pass
    return icons, item_computed, hotfix_items, item_sets, set_bonuses, areas, factions


def _parse_classic_drop_rates() -> dict[int, dict[int, float]]:
    """Parse QuestieDB classicItemDrops.lua: {item_id: {npc_id: rate_pct}}."""
    path = ADDONS / 'QuestieDB' / 'support' / 'Forever' / 'DropTables' / 'classicItemDrops.lua'
    out: dict[int, dict[int, float]] = {}
    if not path.is_file():
        return out
    cur_item = None
    item_re = re.compile(r'^\s{4}\[(\d+)\]\s*=\s*\{')
    npc_re = re.compile(r'^\s{8}\[(\d+)\]\s*=\s*([0-9.]+)')
    with path.open('r', encoding='utf-8-sig', errors='replace') as f:
        for line in f:
            m = item_re.match(line)
            if m:
                cur_item = int(m[1])
                out[cur_item] = {}
                continue
            if cur_item is not None:
                m2 = npc_re.match(line)
                if m2:
                    out[cur_item][int(m2[1])] = round(float(m2[2]), 2)
                elif line.startswith('    },'):
                    cur_item = None
    return out


def _parse_quest_xp() -> dict[int, int]:
    """Parse QuestieDB xpDB-classic.lua: {quest_id: xp}."""
    path = ADDONS / 'QuestieDB' / 'support' / 'Forever' / 'QuestXP' / 'xpDB-classic.lua'
    out: dict[int, int] = {}
    if not path.is_file():
        return out
    pat = re.compile(r'^\s*\[(\d+)\]\s*=\s*\{\s*-?\d+\s*,\s*(\d+)\s*\}')
    with path.open('r', encoding='utf-8-sig', errors='replace') as f:
        for line in f:
            m = pat.match(line)
            if m:
                out[int(m[1])] = int(m[2])
    return out


def _parse_dfs_quest_rewards() -> dict[int, tuple[int, list[int]]]:
    """Parse DungeonsForeverSearch Data_QuestRewards.lua: {qid: (choice_count, [item_ids])}."""
    path = ADDONS / 'DungeonsForeverSearch' / 'Core' / 'Data_QuestRewards.lua'
    out: dict[int, tuple[int, list[int]]] = {}
    if not path.is_file():
        return out
    pat = re.compile(r'^\[(\d+)\]=\{([^}]+)\}')
    with path.open('r', encoding='utf-8-sig', errors='replace') as f:
        for line in f:
            m = pat.match(line)
            if m:
                nums = [int(x) for x in m[2].split(',') if x.strip().isdigit()]
                if len(nums) >= 2:
                    out[int(m[1])] = (nums[0], nums[1:])
    return out


def _parse_lua_var(path: Path, marker: str):
    if not path.is_file():
        return {}
    txt = path.read_text(encoding='utf-8-sig', errors='replace')
    _, sep, rest = txt.partition(marker)
    if not sep:
        return {}
    idx = rest.find('{')
    if idx < 0:
        return {}
    try:
        return leveling.parse_lua(rest, idx)[0]
    except Exception:
        return {}


def _spell_table(meta, key):
    """Read a chunked base64 Lua literal from DungeonsForeverSpell, without running Lua."""
    raw = _toc_stored(meta, 'X-DFP-' + key)
    if not raw:
        return {}
    try:
        value, _ = leveling.parse_lua(base64.b64decode(raw, validate=True).decode('utf-8'))
        return leveling._as_dict(value)
    except (ValueError, IndexError):
        return {}


def _index_class_spells(spells, classes, extra, quests, trees):
    quest_ids = defaultdict(list)
    for qid, q in quests.items():
        for sid in leveling._as_list(q.get('spells')):
            quest_ids[sid].append(qid)
    for sid, ids in extra.get('quest', {}).items():
        quest_ids[sid].extend(leveling._as_list(ids))

    # A shared passive has one spell ID but different level gates and teachers per class.
    for tag, rows in extra.get('passive', {}).items():
        if tag not in CLASS_ZH:
            continue
        for sid, level in leveling._as_list(rows):
            if sid in spells:
                spells[sid]['is_class_spell'] = 1
                spells[sid].setdefault('learning', dict(kind='shared', levels={}))['levels'][tag] = level

    for tag, info in classes.items():
        if tag not in CLASS_ZH or not isinstance(info, dict):
            continue
        fixes = extra.get('fix', {}).get(tag, {})
        nodes = {node.get('spid'): (tree['name'], node['row'])
                 for tree in leveling._as_list(trees.get(tag, {}).get('trees'))
                 for node in leveling._as_list(tree.get('nodes')) if node.get('row')}
        for tab in leveling._as_list(info.get('tabs')):
            for sp in leveling._as_list(tab.get('spells')):
                if not isinstance(sp, dict) or not sp.get('id'):
                    continue
                # The book uses the highest rank's ID, but learnLv is for the first rank.
                base = _int(fixes.get(sp['id'], sp.get('learnLv')))
                ranks = [[_int(r.get('rank')), _int(r.get('learn')), _int(r['id'])]
                         for r in leveling._as_list(sp.get('ranks')) if isinstance(r, dict) and r.get('id')]
                first = ranks[0][2] if ranks else sp['id']
                source = dict(races=_s(sp.get('races')))
                if sp.get('isTalent'):
                    tree, row = nodes.get(first, (_s(tab.get('name')), 0))
                    source.update(tree=tree, tier=row)
                    if not base and row:
                        base = 10 + (row - 1) * 5
                        source['estimated'] = True
                if ranks and (not ranks[0][1] or sp['id'] in fixes):
                    ranks[0][1] = base
                for rank, lv, sid in ranks or [[0, base, sp['id']]]:
                    cur = spells.setdefault(sid, dict(
                        id=sid, name=_s(sp.get('name')), subtext=f'等级 {rank}' if rank else '',
                        description='', prof_id=0, prof_name='', skill_req=0, crafted_item_id=0,
                        crafted_qty_min=0, reagents=[], is_recipe=0))
                    cur.update(class_tag=tag, class_tab=_s(tab.get('name')), learn_lv=lv,
                               is_class_spell=1, ranks=ranks)
                    learn = dict(source, kind='trainer')
                    if sp.get('isTalent'):
                        learn['kind'] = 'talent' if sid == first else 'talentRank'
                    elif quest_ids.get(sid):
                        learn.update(kind='quest', quests=list(dict.fromkeys(quest_ids[sid])))
                    elif tag == 'MAGE' and _s(sp.get('name')).startswith(('传送：', '传送门：')):
                        learn.update(kind='portal', city=sp['name'].split('：', 1)[1])
                    elif lv == 1:
                        learn['kind'] = 'initial'
                    cur['learning'] = learn


def _index_trainer_services(spells, trainers, npcs):
    """Include spells absent from the addon book only when a class trainer taught that ID."""
    labels = {name + '训练师': tag for tag, name in CLASS_ZH.items()}
    tags = {npc['id']: tag for tag, rows in trainers.items() for npc in rows if tag in CLASS_ZH}
    tags.update({nid: labels[n['subname']] for nid, n in npcs.items() if n['subname'] in labels})
    groups = defaultdict(list)
    for sid, service in leveling.trainer_services().items():
        spell = spells.get(sid)
        if not spell:
            continue
        if spell['is_class_spell']:
            if spell['learning']['kind'] == 'shared':
                continue
            if service.get('level') and not spell['learn_lv']:
                spell['learn_lv'] = service['level']
            if spell['learning']['kind'] == 'initial':
                spell['learning']['kind'] = 'trainer'
            continue
        classes = {tags[nid] for nid in service['npcs'] if nid in tags}
        if len(classes) != 1:
            continue
        tag = classes.pop()
        spell.update(class_tag=tag, learn_lv=service.get('level', 0), is_class_spell=1,
                     learning=dict(kind='trainer'))
        rank = re.fullmatch(r'等级\s*(\d+)', spell['subtext'])
        if rank:
            groups[tag, spell['name']].append([int(rank[1]), spell['learn_lv'], sid])
    for ranks in groups.values():
        if len(ranks) > 1 and len({r[0] for r in ranks}) == len(ranks):
            ranks.sort()
            for _, _, sid in ranks:
                spells[sid]['ranks'] = ranks


def _class_trainers(data, npcs, zone_label):
    result = {}
    for tag, name in {**CLASS_ZH, 'PORTAL': '传送门'}.items():
        entries = leveling._as_list(data.get(tag)) or [
            dict(npc=n['id']) for n in npcs.values() if n['subname'] == name + '训练师']
        trainers = []
        for entry in entries:
            nid = _int(entry.get('npc'))
            npc = npcs.get(nid, {})
            zid = entry.get('zoneId') or npc.get('zone_id')
            points = npc.get('spawns', {}).get(zid)
            coord = ''
            if entry.get('x') is not None and entry.get('y') is not None:
                coord = f"{entry['x']},{entry['y']}"
            elif points:
                coord = ','.join(map(str, points[0]))
            side = {'Alliance': 'A', 'Horde': 'H', 'Both': 'N'}.get(entry.get('faction'), npc.get('friendly'))
            trainers.append(dict(id=nid if npc else 0, name=entry.get('name') or npc.get('name'),
                                 zone=zone_label(zid), coord=coord, faction=side,
                                 capital=zid in leveling.CAPITAL_IDS))
        result[tag] = trainers
    return result


def loot_token_rewards():
    """Keep the addon's choice order, independent of class and specialization filters."""
    raw = _parse_lua_var(LOOT_TOKENS, 'ns.LootToken =')
    tokens = raw.get('tokens') if isinstance(raw, dict) else None
    if not isinstance(tokens, dict):
        return {}
    return {iid: list(dict.fromkeys(i for i in rewards if isinstance(i, int) and i > 0))
            for iid, rewards in tokens.items() if isinstance(iid, int) and isinstance(rewards, list)}


def _slots(value, count):
    # Questie serializes dense Lua arrays as lists and sparse arrays as 1-based maps.
    if isinstance(value, dict):
        return [value.get(i + 1) for i in range(count)]
    return value if isinstance(value, list) else []


def _vendor_catalog_version():
    files = (GEAR_VENDOR_GOODS, PROF / 'Sources.lua', PROF / 'Locales' / 'zhCN.lua',
             SPELL_TOC, LEGACY_BOOK, CLASS_QUESTS, TALENT_TREES, leveling.TRAINER_SERVICES)
    return json.dumps([p.stat().st_mtime_ns if p.is_file() else 0 for p in files])


def _gear_exchange_costs(vendor: dict, items: dict) -> dict[int, str]:
    """A numeric cost uses the vendor currency. A pair is an item trade.

    Repeated rows for the same item are alternative payments, not a bundle.
    """
    cur = _slots(vendor.get('cur'), 2)
    currency = _s(cur[1]).strip() if len(cur) >= 2 else ''
    options = defaultdict(list)
    for group in leveling._as_list(vendor.get('groups')):
        group = _slots(group, 3)
        if len(group) < 3:
            continue
        for row in leveling._as_list(group[2]):
            row = _slots(row, 2)
            if len(row) < 2 or _int(row[0]) not in items:
                continue
            iid, cost = _int(row[0]), row[1]
            if isinstance(cost, (list, dict)):
                pair = _slots(cost, 2)
                if len(pair) < 2 or _int(pair[0]) <= 0:
                    continue
                token, amount = _int(pair[0]), _int(pair[1])
                name = items.get(token, {}).get('name') or f'物品#{token}'
            else:
                name, amount = currency, _int(cost)
            if name and amount > 0:
                label = leveling.exchange_part(amount, name)
                if label not in options[iid]:
                    options[iid].append(label)
    return {iid: ' 或 '.join(costs) for iid, costs in options.items()}


def _spawns(raw):
    groups = enumerate(raw, 1) if isinstance(raw, list) else raw.items() if isinstance(raw, dict) else ()
    out = {}
    for zone, points in groups:
        if not isinstance(zone, int) or not isinstance(points, list) or not points:
            continue
        # Preserve area-only records including the instance sentinel [-1,-1].
        pairs = ((round(p[0], 2), round(p[1], 2)) for p in points
                 if isinstance(p, list) and len(p) >= 2 and all(isinstance(v, (int, float)) for v in p[:2]))
        out[zone] = list(dict.fromkeys(pairs))
    return out


def _build_schema(con: sqlite3.Connection):
    con.executescript("""
        PRAGMA journal_mode=OFF;
        PRAGMA synchronous=OFF;
        CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
        CREATE TABLE areas (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            name_en TEXT NOT NULL DEFAULT '',
            parent_id INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE items (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            name_en TEXT NOT NULL DEFAULT '',
            quality INTEGER NOT NULL DEFAULT 1,
            ilvl INTEGER NOT NULL DEFAULT 0,
            req_lv INTEGER NOT NULL DEFAULT 0,
            class_id INTEGER NOT NULL DEFAULT 0,
            subclass_id INTEGER NOT NULL DEFAULT 0,
            inv_type INTEGER NOT NULL DEFAULT 0,
            bonding INTEGER NOT NULL DEFAULT 0,
            sell_copper INTEGER NOT NULL DEFAULT 0,
            buy_copper INTEGER NOT NULL DEFAULT 0,
            max_stack INTEGER NOT NULL DEFAULT 1,
            delay_ms INTEGER NOT NULL DEFAULT 0,
            icon_id INTEGER NOT NULL DEFAULT 0,
            description TEXT NOT NULL DEFAULT '',
            stat_types_json TEXT NOT NULL DEFAULT '[]',
            stats_json TEXT NOT NULL DEFAULT '[]',
            armor INTEGER NOT NULL DEFAULT 0,
            dmg_min INTEGER NOT NULL DEFAULT 0,
            dmg_max INTEGER NOT NULL DEFAULT 0,
            dps REAL NOT NULL DEFAULT 0,
            effects_json TEXT NOT NULL DEFAULT '[]',
            set_id INTEGER NOT NULL DEFAULT 0,
            gear_src TEXT NOT NULL DEFAULT '',
            exchange_cost TEXT NOT NULL DEFAULT '',
            start_quest_id INTEGER NOT NULL DEFAULT 0,
            teaches_spell_id INTEGER NOT NULL DEFAULT 0,
            has_drops INTEGER NOT NULL DEFAULT 0,
            has_vendors INTEGER NOT NULL DEFAULT 0,
            has_quests INTEGER NOT NULL DEFAULT 0,
            has_craft INTEGER NOT NULL DEFAULT 0,
            is_gear INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE item_drops (
            item_id INTEGER NOT NULL,
            npc_id INTEGER NOT NULL,
            rate REAL NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (item_id, npc_id)
        ) WITHOUT ROWID;
        CREATE TABLE item_obj_drops (
            item_id INTEGER NOT NULL,
            object_id INTEGER NOT NULL,
            rate REAL NOT NULL DEFAULT 0,
            PRIMARY KEY (item_id, object_id)
        ) WITHOUT ROWID;
        CREATE TABLE item_containers (
            item_id INTEGER NOT NULL,
            container_id INTEGER NOT NULL,
            PRIMARY KEY (item_id, container_id)
        ) WITHOUT ROWID;
        CREATE TABLE item_vendors (
            item_id INTEGER NOT NULL,
            npc_id INTEGER NOT NULL,
            price_copper INTEGER NOT NULL DEFAULT 0,
            max_stock INTEGER NOT NULL DEFAULT -1,
            rep_req TEXT NOT NULL DEFAULT '',
            currency_text TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (item_id, npc_id)
        ) WITHOUT ROWID;
        CREATE TABLE item_dungeon_loot (
            item_id INTEGER NOT NULL,
            dungeon_id TEXT NOT NULL,
            boss_name TEXT NOT NULL DEFAULT '',
            boss_en TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (item_id, dungeon_id, boss_name)
        ) WITHOUT ROWID;
        CREATE TABLE npcs (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            name_en TEXT NOT NULL DEFAULT '',
            subname TEXT NOT NULL DEFAULT '',
            min_lv INTEGER NOT NULL DEFAULT 0,
            max_lv INTEGER NOT NULL DEFAULT 0,
            rank INTEGER NOT NULL DEFAULT 0,
            zone_id INTEGER NOT NULL DEFAULT 0,
            zone_name TEXT NOT NULL DEFAULT '',
            friendly TEXT NOT NULL DEFAULT '',
            faction_id INTEGER NOT NULL DEFAULT 0,
            spawns_json TEXT NOT NULL DEFAULT '{}',
            has_drops INTEGER NOT NULL DEFAULT 0,
            has_vendors INTEGER NOT NULL DEFAULT 0,
            has_quests INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE objects (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            name_en TEXT NOT NULL DEFAULT '',
            zone_id INTEGER NOT NULL DEFAULT 0,
            zone_name TEXT NOT NULL DEFAULT '',
            spawns_json TEXT NOT NULL DEFAULT '{}',
            has_drops INTEGER NOT NULL DEFAULT 0,
            has_quests INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE quests (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            name_en TEXT NOT NULL DEFAULT '',
            req_lv INTEGER NOT NULL DEFAULT 0,
            quest_lv INTEGER NOT NULL DEFAULT 0,
            zone_id INTEGER NOT NULL DEFAULT 0,
            zone_name TEXT NOT NULL DEFAULT '',
            faction TEXT NOT NULL DEFAULT 'N',
            req_races INTEGER NOT NULL DEFAULT 0,
            req_classes INTEGER NOT NULL DEFAULT 0,
            quest_flags INTEGER NOT NULL DEFAULT 0,
            special_flags INTEGER NOT NULL DEFAULT 0,
            xp INTEGER NOT NULL DEFAULT 0,
            money_copper INTEGER NOT NULL DEFAULT 0,
            source_item_id INTEGER NOT NULL DEFAULT 0,
            next_quest_id INTEGER NOT NULL DEFAULT 0,
            parent_quest_id INTEGER NOT NULL DEFAULT 0,
            breadcrumb_for_id INTEGER NOT NULL DEFAULT 0,
            chain_root_id INTEGER NOT NULL DEFAULT 0,
            chain_len INTEGER NOT NULL DEFAULT 1,
            is_dungeon INTEGER NOT NULL DEFAULT 0,
            dungeon_id TEXT NOT NULL DEFAULT '',
            has_reward_items INTEGER NOT NULL DEFAULT 0,
            has_rep_reward INTEGER NOT NULL DEFAULT 0,
            objectives_text_json TEXT NOT NULL DEFAULT '[]',
            objectives_json TEXT NOT NULL DEFAULT '[]',
            started_by_json TEXT NOT NULL DEFAULT '{}',
            finished_by_json TEXT NOT NULL DEFAULT '{}',
            pre_single_json TEXT NOT NULL DEFAULT '[]',
            pre_group_json TEXT NOT NULL DEFAULT '[]',
            child_quests_json TEXT NOT NULL DEFAULT '[]',
            exclusive_to_json TEXT NOT NULL DEFAULT '[]',
            breadcrumbs_json TEXT NOT NULL DEFAULT '[]',
            rep_reward_json TEXT NOT NULL DEFAULT '[]',
            req_skill_json TEXT NOT NULL DEFAULT '[]',
            req_rep_json TEXT NOT NULL DEFAULT '[]',
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE quest_rewards (
            quest_id INTEGER NOT NULL,
            item_id INTEGER NOT NULL,
            is_choice INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (quest_id, item_id)
        ) WITHOUT ROWID;
        CREATE TABLE quest_npcs (
            quest_id INTEGER NOT NULL,
            npc_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            PRIMARY KEY (quest_id, npc_id, role)
        ) WITHOUT ROWID;
        CREATE TABLE quest_objects (
            quest_id INTEGER NOT NULL,
            object_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            PRIMARY KEY (quest_id, object_id, role)
        ) WITHOUT ROWID;
        CREATE TABLE quest_items (
            quest_id INTEGER NOT NULL,
            item_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            PRIMARY KEY (quest_id, item_id, role)
        ) WITHOUT ROWID;
        CREATE TABLE spells (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            subtext TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            prof_id INTEGER NOT NULL DEFAULT 0,
            prof_name TEXT NOT NULL DEFAULT '',
            skill_req INTEGER NOT NULL DEFAULT 0,
            class_tag TEXT NOT NULL DEFAULT '',
            class_tab TEXT NOT NULL DEFAULT '',
            learn_lv INTEGER NOT NULL DEFAULT 0,
            crafted_item_id INTEGER NOT NULL DEFAULT 0,
            crafted_qty_min INTEGER NOT NULL DEFAULT 0,
            reagents_json TEXT NOT NULL DEFAULT '[]',
            is_recipe INTEGER NOT NULL DEFAULT 0,
            is_class_spell INTEGER NOT NULL DEFAULT 0,
            ranks_json TEXT NOT NULL DEFAULT '[]',
            learning_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TABLE item_sets (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT 'classic',
            class_tag TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT '',
            spec TEXT NOT NULL DEFAULT '',
            armor TEXT NOT NULL DEFAULT '',
            item_ids_json TEXT NOT NULL DEFAULT '[]',
            bonuses_json TEXT NOT NULL DEFAULT '[]',
            source_note TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE dungeons (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            name_en TEXT NOT NULL DEFAULT '',
            level_min INTEGER NOT NULL DEFAULT 0,
            level_max INTEGER NOT NULL DEFAULT 0,
            is_raid INTEGER NOT NULL DEFAULT 0,
            is_new INTEGER NOT NULL DEFAULT 0,
            zone TEXT NOT NULL DEFAULT '',
            boss_count INTEGER NOT NULL DEFAULT 0,
            drop_count INTEGER NOT NULL DEFAULT 0,
            bosses_json TEXT NOT NULL DEFAULT '[]',
            quests_json TEXT NOT NULL DEFAULT '[]'
        );
        CREATE TABLE factions (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL DEFAULT '',
            side TEXT NOT NULL DEFAULT 'neutral',
            grp TEXT NOT NULL DEFAULT 'other',
            description TEXT NOT NULL DEFAULT '',
            parent_id INTEGER NOT NULL DEFAULT 0,
            rewards_json TEXT NOT NULL DEFAULT '{}',
            npcs_json TEXT NOT NULL DEFAULT '[]',
            quests_json TEXT NOT NULL DEFAULT '[]'
        );
    """)


def _build_indexes(con: sqlite3.Connection):
    con.executescript("""
        CREATE INDEX idx_items_name ON items(name);
        CREATE INDEX idx_items_gear ON items(is_gear, quality DESC, ilvl DESC);
        CREATE INDEX idx_items_cls ON items(class_id, subclass_id, inv_type);
        CREATE INDEX idx_items_set ON items(set_id);
        CREATE INDEX idx_items_ilvl ON items(ilvl DESC, quality DESC);
        CREATE INDEX idx_drops_npc ON item_drops(npc_id, rate DESC);
        CREATE INDEX idx_obj_drops_obj ON item_obj_drops(object_id);
        CREATE INDEX idx_cont_cid ON item_containers(container_id);
        CREATE INDEX idx_vendors_npc ON item_vendors(npc_id);
        CREATE INDEX idx_dloot_dng ON item_dungeon_loot(dungeon_id);
        CREATE INDEX idx_npcs_name ON npcs(name);
        CREATE INDEX idx_npcs_zone ON npcs(zone_id, rank);
        CREATE INDEX idx_npcs_lv ON npcs(max_lv DESC, rank DESC);
        CREATE INDEX idx_objs_name ON objects(name);
        CREATE INDEX idx_objs_zone ON objects(zone_id);
        CREATE INDEX idx_quests_name ON quests(name);
        CREATE INDEX idx_quests_zone ON quests(zone_id, faction, quest_lv);
        CREATE INDEX idx_quests_chain ON quests(chain_len DESC, quest_lv);
        CREATE INDEX idx_quests_root ON quests(chain_root_id);
        CREATE INDEX idx_quests_dng ON quests(dungeon_id);
        CREATE INDEX idx_qrew_item ON quest_rewards(item_id);
        CREATE INDEX idx_qnpc_npc ON quest_npcs(npc_id, role);
        CREATE INDEX idx_qobj_obj ON quest_objects(object_id, role);
        CREATE INDEX idx_qitem_item ON quest_items(item_id, role);
        CREATE INDEX idx_spells_name ON spells(name);
        CREATE INDEX idx_spells_recipe ON spells(is_recipe, prof_name, skill_req);
        CREATE INDEX idx_spells_class ON spells(is_class_spell, class_tag, learn_lv);
        CREATE INDEX idx_spells_craft ON spells(crafted_item_id);
        CREATE INDEX idx_sets_cat ON item_sets(category, class_tag);
        CREATE INDEX idx_factions_grp ON factions(grp, side);
    """)


def build_index(out_path: Path = ENCYC_DB, db_items=None, db_spells=None, cat=None) -> Path:
    """Build the unified WoW encyclopedia SQLite database from all local read-only sources."""
    t0 = time.time()
    if db_items is None or db_spells is None:
        db_items, db_spells, _ = market.game_catalog()
    if cat is None:
        cat = leveling.Catalog(db_items)

    # 1. CASC DB2 + DBCache hotfix extras (icons, exact stats, armor, weapon dmg, effects, sets, areas, factions)
    casc_icons, item_computed, hotfix_items, db2_sets, set_bonuses, db2_areas, db2_factions = _extract_casc_extras(db_spells)

    # Load zone names from DB2 + DungeonsForeverProf locale
    areas: dict[int, tuple[str, str, int]] = dict(db2_areas)
    if cat and cat.available:
        for zid, zinfo in cat.zones.items():
            if not isinstance(zid, int):
                continue
            zh = cat.loc['zone'].get(zid) or _s(zinfo.get('name'))
            en = _s(zinfo.get('name'))
            if zid not in areas or not areas[zid][0]:
                areas[zid] = (zh or en, en, 0)

    def zone_label(zid: int) -> str:
        if not zid:
            return ''
        if zid < 0:
            return SORT_KEY_ZH.get(zid, f'分类 {zid}')
        if zid in areas and areas[zid][0]:
            return areas[zid][0]
        if cat and cat.available and zid in cat.loc['zone']:
            return cat.loc['zone'][zid]
        return f'区域 #{zid}'

    # 2. Load QuestieDB_Forever.toc (items, npcs, objects, quests + zhCN l10n)
    qmeta = _load_toc_meta(ADDONS / 'QuestieDB' / 'QuestieDB_Forever.toc')
    q_drop_rates = _parse_classic_drop_rates()
    q_xp = _parse_quest_xp()
    dfs_qrew = _parse_dfs_quest_rewards()

    def load_qdb_l10n(ent: str):
        ids = _toc_cbor(qmeta, f'X-{ent}-IDS', compressed=True) or []
        l10n = _toc_cbor(qmeta, f'X-l10n-zhCN-{ent}', compressed=True) or []
        # Translated names and subtitles can also be sparse 1-based columns.
        return ids, [_slots(column, len(ids)) for column in l10n]

    # 2a. NPCs from QuestieDB + DungeonsForeverProf
    npcs_map: dict[int, dict] = {}
    npc_ids, npc_l10n = load_qdb_l10n('Npc')
    npc_zh_names = npc_l10n[0] if len(npc_l10n) > 0 and isinstance(npc_l10n[0], list) else []
    npc_zh_subs = npc_l10n[1] if len(npc_l10n) > 1 and isinstance(npc_l10n[1], list) else []
    for idx, nid in enumerate(npc_ids):
        row = _toc_cbor(qmeta, f'X-Npc-{nid}-S', compressed=False)
        if not isinstance(row, dict):
            continue
        en_name = _s(row.get(1))
        zh_name = _s(npc_zh_names[idx]) if idx < len(npc_zh_names) and npc_zh_names[idx] else ''
        zh_sub = _s(npc_zh_subs[idx]) if idx < len(npc_zh_subs) and npc_zh_subs[idx] else ''
        p_mask = _int(row.get(b'p') or row.get('p'))
        spawns = {}
        if p_mask & (1 << (7 - 1)):
            raw_sp = _toc_cbor(qmeta, f'X-Npc-{nid}-7', compressed=False)
            spawns = _spawns(raw_sp)
        zid = _int(row.get(9))
        if not zid and spawns:
            zid = next(iter(spawns))
        npcs_map[nid] = dict(
            id=nid,
            name=zh_name or en_name or f'NPC #{nid}',
            name_en=en_name,
            subname=zh_sub,
            min_lv=_int(row.get(4)),
            max_lv=_int(row.get(5)),
            rank=_int(row.get(6)),
            zone_id=zid,
            zone_name=zone_label(zid),
            friendly=_s(row.get(13)),
            faction_id=_int(row.get(12)),
            spawns=spawns,
        )

    # Merge DungeonsForeverProf NPCs (includes Infinite server custom trainers/vendors!)
    if cat and cat.available:
        for nid, ninfo in cat.npcs.items():
            if not isinstance(nid, int):
                continue
            zh = cat.loc['npc'].get(nid) or _s(ninfo.get('name'))
            tag = cat.loc['npc_tag'].get(nid) or _s(ninfo.get('subname'))
            zids = [z for z in leveling._as_list(ninfo.get('areaIDs')) if isinstance(z, int)]
            if not zids and isinstance(ninfo.get('zoneID'), int):
                zids = [ninfo['zoneID']]
            zid = zids[0] if zids else 0
            cur = npcs_map.get(nid)
            if cur is None:
                sp = {}
                if zid and ninfo.get('x') is not None and ninfo.get('y') is not None:
                    sp[zid] = [[round(float(ninfo['x']), 1), round(float(ninfo['y']), 1)]]
                npcs_map[nid] = dict(
                    id=nid, name=zh or f'NPC #{nid}', name_en=_s(ninfo.get('name')),
                    subname=tag, min_lv=_int(ninfo.get('minLevel')), max_lv=_int(ninfo.get('maxLevel')),
                    rank=_int(ninfo.get('rank')), zone_id=zid, zone_name=zone_label(zid),
                    friendly=_s(ninfo.get('faction')), faction_id=0, spawns=sp,
                )
            else:
                if zh and (not cur['name'] or cur['name'] == cur['name_en'] or cur['name'].startswith('NPC #')):
                    cur['name'] = zh
                if tag and not cur['subname']:
                    cur['subname'] = tag
                if zid and not cur['zone_id']:
                    cur['zone_id'] = zid
                    cur['zone_name'] = zone_label(zid)

    # 2b. GameObjects from QuestieDB
    objs_map: dict[int, dict] = {}
    obj_ids, obj_l10n = load_qdb_l10n('Object')
    obj_zh_names = obj_l10n[0] if len(obj_l10n) > 0 and isinstance(obj_l10n[0], list) else []
    for idx, oid in enumerate(obj_ids):
        row = _toc_cbor(qmeta, f'X-Object-{oid}-S', compressed=False)
        if not isinstance(row, dict):
            continue
        en_name = _s(row.get(1))
        zh_name = _s(obj_zh_names[idx]) if idx < len(obj_zh_names) and obj_zh_names[idx] else ''
        if not zh_name and cat and cat.available:
            zh_name = cat.loc['object'].get(oid, '')
        p_mask = _int(row.get(b'p') or row.get('p'))
        spawns = {}
        if p_mask & (1 << (4 - 1)):
            raw_sp = _toc_cbor(qmeta, f'X-Object-{oid}-4', compressed=False)
            spawns = _spawns(raw_sp)
        zid = _int(row.get(5))
        if not zid and spawns:
            zid = next(iter(spawns))
        objs_map[oid] = dict(
            id=oid, name=zh_name or en_name or f'物件 #{oid}', name_en=en_name,
            zone_id=zid, zone_name=zone_label(zid), spawns=spawns,
        )

    # 2c. Items: merge wow_full_database.db (19,381) + QuestieDB (24,144) + DungeonsForeverGear + Prof
    items_map: dict[int, dict] = {}
    item_drops: dict[tuple[int, int], tuple[float, str]] = {}
    item_obj_drops: dict[tuple[int, int], float] = {}
    item_containers: set[tuple[int, int]] = set()
    item_vendors: dict[tuple[int, int], tuple[int, int, str, str]] = {}
    quest_rewards_map: dict[tuple[int, int], int] = {}  # (qid, iid) -> is_choice
    quest_items_links: set[tuple[int, int, str]] = set()

    # Seed from wow_full_database.db (authoritative Infinite client DB2 stats/classes/prices)
    for iid, r in db_items.items():
        cls_id = _int(r.get('class_id'))
        icon_id = casc_icons.get(iid, 0)
        if not icon_id and cat and cat.available:
            icon_id = cat.item_icon(iid)
        comp = item_computed.get(iid) or {}
        items_map[iid] = dict(
            id=iid,
            name=_s(r.get('name')) or f'物品 #{iid}',
            name_en=_s(r.get('name_en')),
            quality=_int(r.get('quality'), 1),
            ilvl=_int(r.get('item_level')),
            req_lv=_int(r.get('required_level')),
            class_id=cls_id,
            subclass_id=_int(r.get('subclass_id')),
            inv_type=_int(r.get('inventory_type')),
            bonding=_int(r.get('bonding')),
            sell_copper=comp['sell_copper'] if 'sell_copper' in comp else _int(r.get('sell_price_copper')),
            buy_copper=comp['sell_copper'] * 5 if 'sell_copper' in comp else _int(r.get('buy_price_copper')),
            max_stack=max(1, _int(r.get('max_stack'), 1)),
            delay_ms=_int(r.get('item_delay_ms')),
            icon_id=icon_id,
            description=_s(r.get('description')),
            stat_types=comp.get('stat_types', []),
            stats=comp.get('stats', []),
            armor=comp.get('armor', 0),
            dmg_min=comp.get('dmg_min', 0),
            dmg_max=comp.get('dmg_max', 0),
            dps=comp.get('dps', 0.0),
            effects=comp.get('effects', []),
            set_id=0,
            gear_src='',
            start_quest_id=0,
            teaches_spell_id=cat.spell_by_teaching_item.get(iid, 0) if (cat and cat.available) else 0,
            is_gear=1 if cls_id in (2, 4) else 0,
        )

    # Overlay live Infinite server hotfixed items from DBCache.bin (T1 gear, new dungeons, classic fixes)
    for iid, hr in hotfix_items.items():
        comp = item_computed.get(iid) or {}
        cls_id = hr['class_id']
        cur = items_map.get(iid)
        if cur is None:
            ico = hr['icon_id'] or casc_icons.get(iid, 0) or (cat.item_icon(iid) if (cat and cat.available) else 0)
            items_map[iid] = dict(
                id=iid,
                name=hr['name'] or f'物品 #{iid}',
                name_en='',
                quality=hr['quality'],
                ilvl=hr['ilvl'],
                req_lv=hr['req_lv'],
                class_id=cls_id,
                subclass_id=hr['subclass_id'],
                inv_type=hr['inv_type'],
                bonding=hr['bonding'],
                sell_copper=hr['sell_copper'],
                buy_copper=hr['buy_copper'],
                max_stack=hr['max_stack'],
                delay_ms=hr['delay_ms'],
                icon_id=ico,
                description=hr['description'],
                stat_types=comp.get('stat_types', []),
                stats=comp.get('stats', []),
                armor=comp.get('armor', 0),
                dmg_min=comp.get('dmg_min', 0),
                dmg_max=comp.get('dmg_max', 0),
                dps=comp.get('dps', 0.0),
                effects=comp.get('effects', []),
                set_id=0,
                gear_src='',
                start_quest_id=0,
                teaches_spell_id=cat.spell_by_teaching_item.get(iid, 0) if (cat and cat.available) else 0,
                is_gear=1 if cls_id in (2, 4) else 0,
            )
        else:
            if hr['name']:
                cur['name'] = hr['name']
            if hr['description']:
                cur['description'] = hr['description']
            cur['quality'] = hr['quality']
            cur['ilvl'] = hr['ilvl'] or cur['ilvl']
            cur['req_lv'] = hr['req_lv']
            if cls_id:
                cur['class_id'] = cls_id
                cur['subclass_id'] = hr['subclass_id']
                cur['is_gear'] = 1 if cls_id in (2, 4) else 0
            if hr['inv_type']:
                cur['inv_type'] = hr['inv_type']
            cur['bonding'] = hr['bonding']
            if hr['sell_copper']:
                cur['sell_copper'] = hr['sell_copper']
            if hr['buy_copper']:
                cur['buy_copper'] = hr['buy_copper']
            cur['max_stack'] = hr['max_stack']
            cur['delay_ms'] = hr['delay_ms']
            if hr['icon_id']:
                cur['icon_id'] = hr['icon_id']
            if comp:
                cur['stat_types'] = comp['stat_types']
                cur['stats'] = comp['stats']
                cur['armor'] = comp['armor']
                cur['dmg_min'] = comp['dmg_min']
                cur['dmg_max'] = comp['dmg_max']
                cur['dps'] = comp['dps']
                cur['effects'] = comp['effects']

    # Enrich from QuestieDB Items (drops, objects, containers, vendors, quest starts/rewards)
    qitem_ids, qitem_l10n = load_qdb_l10n('Item')
    qitem_zh = qitem_l10n[0] if len(qitem_l10n) > 0 and isinstance(qitem_l10n[0], list) else []
    for idx, iid in enumerate(qitem_ids):
        row = _toc_cbor(qmeta, f'X-Item-{iid}-S', compressed=False)
        if not isinstance(row, dict):
            continue
        en_name = _s(row.get(1))
        zh_name = _s(qitem_zh[idx]) if idx < len(qitem_zh) and qitem_zh[idx] else ''
        p_mask = _int(row.get(b'p') or row.get('p'))
        cur = items_map.get(iid)
        if cur is None:
            cls_id = _int(row.get(12))
            sub_id = _int(row.get(13))
            comp = item_computed.get(iid) or {}
            items_map[iid] = cur = dict(
                id=iid, name=zh_name or en_name or f'物品 #{iid}', name_en=en_name,
                quality=1, ilvl=_int(row.get(9)), req_lv=_int(row.get(10)),
                class_id=cls_id, subclass_id=sub_id, inv_type=0, bonding=0,
                sell_copper=0, buy_copper=0, max_stack=1, delay_ms=0,
                icon_id=casc_icons.get(iid, 0), description='',
                stat_types=comp.get('stat_types', []),
                stats=comp.get('stats', []),
                armor=comp.get('armor', 0),
                dmg_min=comp.get('dmg_min', 0),
                dmg_max=comp.get('dmg_max', 0),
                dps=comp.get('dps', 0.0),
                effects=comp.get('effects', []),
                set_id=0, gear_src='',
                start_quest_id=0, teaches_spell_id=0,
                is_gear=1 if cls_id in (2, 4) else 0,
            )
        else:
            if en_name and not cur['name_en']:
                cur['name_en'] = en_name
            if zh_name and cur['name'].startswith('物品 #'):
                cur['name'] = zh_name
            if not cur['ilvl'] and row.get(9):
                cur['ilvl'] = _int(row.get(9))
            if not cur['req_lv'] and row.get(10):
                cur['req_lv'] = _int(row.get(10))

        sq = _int(row.get(5))
        if sq > 0:
            cur['start_quest_id'] = sq
            quest_items_links.add((sq, iid, 'start'))

        # Table fields: 2=npcDrops, 3=objectDrops, 4=itemDrops, 6=questRewards, 14=vendors, 15=relatedQuests
        rates = q_drop_rates.get(iid, {})
        if p_mask & (1 << (2 - 1)):
            for nid in _as_int_list(_toc_cbor(qmeta, f'X-Item-{iid}-2', compressed=False)):
                r_pct = rates.get(nid, 0.0)
                prev = item_drops.get((iid, nid))
                if not prev or r_pct > prev[0]:
                    item_drops[(iid, nid)] = (r_pct, 'questie')
        if p_mask & (1 << (3 - 1)):
            for oid in _as_int_list(_toc_cbor(qmeta, f'X-Item-{iid}-3', compressed=False)):
                item_obj_drops.setdefault((iid, oid), 0.0)
        if p_mask & (1 << (4 - 1)):
            for cid in _as_int_list(_toc_cbor(qmeta, f'X-Item-{iid}-4', compressed=False)):
                item_containers.add((iid, cid))
        if p_mask & (1 << (6 - 1)):
            for qid in _as_int_list(_toc_cbor(qmeta, f'X-Item-{iid}-6', compressed=False)):
                quest_rewards_map.setdefault((qid, iid), 0)
                quest_items_links.add((qid, iid, 'reward'))
        if p_mask & (1 << (14 - 1)):
            for nid in _as_int_list(_toc_cbor(qmeta, f'X-Item-{iid}-14', compressed=False)):
                item_vendors.setdefault((iid, nid), (cur['buy_copper'], -1, '', ''))
        if p_mask & (1 << (15 - 1)):
            for qid in _as_int_list(_toc_cbor(qmeta, f'X-Item-{iid}-15', compressed=False)):
                quest_items_links.add((qid, iid, 'objective'))

    # Merge drop rates from classicItemDrops.lua for NPCs not already linked
    for iid, nmap in q_drop_rates.items():
        if iid not in items_map:
            continue
        for nid, rate in nmap.items():
            prev = item_drops.get((iid, nid))
            if not prev or rate > prev[0]:
                item_drops[(iid, nid)] = (rate, 'classic')

    # Merge DungeonsForeverProf drops & vendor offers (rich Infinite-server vendor pricing/stock/rep)
    if cat and cat.available:
        for iid, dlist in cat.drops.items():
            if iid not in items_map:
                continue
            for d in leveling._as_list(dlist):
                if not isinstance(d, dict):
                    continue
                nid = _int(d.get('npcID'))
                rate = round(float(d.get('chance') or d.get('rate') or 0), 2)
                if nid > 0:
                    prev = item_drops.get((iid, nid))
                    if not prev or rate > prev[0]:
                        item_drops[(iid, nid)] = (rate, 'prof')
        for iid, vdata in cat.vendor_offers.items():
            if iid not in items_map or not isinstance(vdata, dict):
                continue
            for off in leveling._as_list(vdata.get('offers')):
                if not isinstance(off, dict):
                    continue
                nid = _int(off.get('npcID'))
                if nid <= 0:
                    continue
                price = _int(off.get('priceCopper'))
                stock = _int(off.get('maxStock'), -1)
                rep = ''
                if off.get('repFactionID'):
                    fname = cat.faction_name(_int(off['repFactionID']))
                    st = leveling.STANDING_ZH.get(_int(off.get('repStanding')), '')
                    rep = f'{fname} {st}'.strip()
                cur_parts = []
                for c in leveling._as_list(off.get('currencies')):
                    if isinstance(c, dict):
                        cname = cat.loc['currency'].get(_int(c.get('currencyID')), f"货币#{c.get('currencyID')}")
                        cur_parts.append(leveling.exchange_part(_int(c.get('amount')), cname))
                for ci in leveling._as_list(off.get('costItems')):
                    if isinstance(ci, dict):
                        cid = _int(ci.get('itemID'))
                        cname = items_map.get(cid, {}).get('name') or f'物品#{cid}'
                        cur_parts.append(leveling.exchange_part(_int(ci.get('count')), cname))
                item_vendors[(iid, nid)] = (price, stock, rep, ' + '.join(cur_parts))

    # Merge DungeonsForeverGear TOC (GearSrc for 11,443 items + GearVendors for 919 items!)
    gmeta = _load_toc_meta(ADDONS / 'DungeonsForeverGear' / 'DungeonsForeverGear.toc')
    for k in gmeta:
        if k.startswith('X-DFG-GEAR-GearSrc.'):
            tail = k.split('.', 1)[1]
            if tail.isdigit():
                iid = int(tail)
                if iid in items_map:
                    val = _toc_cbor(gmeta, k, compressed=True)
                    if val:
                        items_map[iid]['gear_src'] = _s(val)
    gv = _toc_cbor(gmeta, 'X-DFG-GVEN-GearVendors', compressed=True)
    if isinstance(gv, dict):
        for iid, vlist in gv.items():
            if not isinstance(iid, int) or iid not in items_map or not isinstance(vlist, list):
                continue
            for v in vlist:
                if isinstance(v, list) and len(v) >= 5 and isinstance(v[0], int):
                    nid, zid, fac, en_n, zh_n = v[0], _int(v[1]), _s(v[2]), _s(v[3]), _s(v[4])
                    if nid not in npcs_map:
                        npcs_map[nid] = dict(
                            id=nid, name=zh_n or en_n or f'商人 #{nid}', name_en=en_n,
                            subname='装备商人', min_lv=0, max_lv=0, rank=0,
                            zone_id=zid, zone_name=zone_label(zid),
                            friendly=fac.upper() if fac in ('a', 'h') else 'AH',
                            faction_id=0, spawns={},
                        )
                    item_vendors.setdefault((iid, nid), (items_map[iid]['buy_copper'], -1, '', ''))

    # The GearVendorGoods catalog has the actual trade terms. ItemSparse.BuyPrice
    # is a nominal coin value, not an alternative purchase price for these rows.
    goods = _parse_lua_var(GEAR_VENDOR_GOODS, 'ns.GearVendorGoods =')
    for nid, vendor in leveling._as_dict(goods).items():
        if not isinstance(nid, int) or nid <= 0 or not isinstance(vendor, dict):
            continue
        costs = _gear_exchange_costs(vendor, items_map)
        if costs and nid not in npcs_map:
            zid = _int(vendor.get('zone'))
            npcs_map[nid] = dict(
                id=nid, name=_s(vendor.get('name')) or f'商人 #{nid}', name_en='',
                subname=_s(vendor.get('tag')), min_lv=0, max_lv=0, rank=0,
                zone_id=zid, zone_name=zone_label(zid), friendly='AH', faction_id=0, spawns={},
            )
        for iid, cost in costs.items():
            _, stock, rep, _ = item_vendors.get((iid, nid), (0, -1, '', ''))
            item_vendors[iid, nid] = (0, stock, rep, cost)

    # Keep the item summary and tooltip in sync with the per-NPC listings.
    exchange_costs = defaultdict(list)
    other_offers = set()
    for (iid, nid), (price, _, _, cost) in item_vendors.items():
        if cost:
            merchant = npcs_map.get(nid, {}).get('name') or f'商人 #{nid}'
            if price > 0:
                cost = leveling._fmt_copper(price) + ' + ' + cost
            exchange_costs[iid].append((merchant, cost))
        else:
            other_offers.add(iid)
    for iid, offers in exchange_costs.items():
        item = items_map[iid]
        item['exchange_cost'] = leveling.exchange_summary(offers)
        if iid not in other_offers:
            item['buy_copper'] = 0
        if item['is_gear'] and len(offers) == 1:
            src = item['gear_src']
            merchant = offers[0][0]
            if merchant not in src:
                item['gear_src'] = (src + '|' if src else '') + merchant

    # 3. Dungeons & Raids + Boss Loot + Dungeon Quests
    dng_raw = _parse_lua_var(ADDONS / 'DungeonsForever' / 'Core' / 'Data' / 'Data_Dungeons.lua', 'ns.DungeonData =')
    dloot_raw = _parse_lua_var(ADDONS / 'DungeonsForever' / 'Core' / 'Data' / 'Data_DungeonLoot.lua', 'ns.DungeonLoot =')
    dquests_raw = _parse_lua_var(ADDONS / 'DungeonsForever' / 'Core' / 'Data' / 'Data_DungeonQuests.lua', 'ns.DungeonQuests =')

    dungeons_map: dict[str, dict] = {}
    item_dungeon_loot: dict[tuple[int, str, str], tuple[str, str]] = {}
    dng_quest_meta: dict[int, dict] = {}

    for d in leveling._as_list(dng_raw.get('dungeons') if isinstance(dng_raw, dict) else []):
        if not isinstance(d, dict) or not d.get('id') or d.get('noList'):
            continue
        did = _s(d['id'])
        dungeons_map[did] = dict(
            id=did, name=_s(d.get('name')), name_en=_s(d.get('nameEn')),
            level_min=_int(d.get('levelMin')), level_max=_int(d.get('levelMax')),
            is_raid=0, is_new=1 if d.get('isNew') else 0, zone=_s(d.get('zone')),
            boss_count=_int(d.get('bossCount')), drop_count=_int(d.get('dropCount')),
            bosses=[], quests=[],
        )
    for rd in EXTRA_RAIDS:
        did = rd['id']
        dungeons_map[did] = dict(
            id=did, name=rd['name'], name_en=rd['nameEn'],
            level_min=rd['levelMin'], level_max=rd['levelMax'],
            is_raid=1, is_new=1 if rd['isNew'] else 0, zone=rd['zone'],
            boss_count=0, drop_count=0, bosses=[], quests=[],
        )

    if isinstance(dloot_raw, dict):
        for did, blist in dloot_raw.items():
            did = _s(did)
            if did not in dungeons_map:
                dungeons_map[did] = dict(
                    id=did, name=did, name_en=did, level_min=60, level_max=60,
                    is_raid=0, is_new=0, zone='', boss_count=0, drop_count=0,
                    bosses=[], quests=[],
                )
            bosses_out = []
            total_drops = 0
            for b in leveling._as_list(blist):
                if not isinstance(b, list) or len(b) < 5:
                    continue
                b_en = _s(b[0])
                b_zh = _s(b[1]) or b_en
                b_note = _s(b[2])
                loot_ids = []
                for entry in leveling._as_list(b[4]):
                    iid = entry[0] if isinstance(entry, list) and entry else entry
                    if isinstance(iid, int) and iid > 0:
                        loot_ids.append(iid)
                        item_dungeon_loot[(iid, did, b_zh)] = (b_en, b_note)
                if loot_ids or b_zh:
                    bosses_out.append(dict(name=b_zh, nameEn=b_en, note=b_note, items=loot_ids))
                    total_drops += len(loot_ids)
            dungeons_map[did]['bosses'] = bosses_out
            if dungeons_map[did]['is_raid']:
                dungeons_map[did]['boss_count'] = sum(b['name'] not in RAID_LOOT_GROUPS for b in bosses_out)
            elif not dungeons_map[did]['boss_count']:
                dungeons_map[did]['boss_count'] = len(bosses_out)
            dungeons_map[did]['drop_count'] = total_drops or dungeons_map[did]['drop_count']

    if isinstance(dquests_raw, dict):
        for did, qlist in dquests_raw.items():
            did = _s(did)
            qids_for_dng = []
            for q in leveling._as_list(qlist):
                if not isinstance(q, list) or not q or not isinstance(q[0], int):
                    continue
                qid = q[0]
                fac = _s(q[1]) if len(q) > 1 and q[1] in ('A', 'H') else 'N'
                min_lv = _int(q[2]) if len(q) > 2 else 0
                q_lv = _int(q[3]) if len(q) > 3 else 0
                giver = _s(q[4]) if len(q) > 4 else ''
                loc = _s(q[5]) if len(q) > 5 else ''
                pre_ids = _as_int_list(q[8]) if len(q) > 8 else []
                rew_ids = _as_int_list(q[9]) if len(q) > 9 else []
                obj_txt = _s(q[10]) if len(q) > 10 else ''
                tip = _s(q[11]) if len(q) > 11 else ''
                giver_npc = _int(q[15]) if len(q) > 15 else 0
                extra = q[17] if len(q) > 17 and isinstance(q[17], dict) else {}
                dng_quest_meta[qid] = dict(
                    dungeon_id=did, fac=fac, min_lv=min_lv, q_lv=q_lv,
                    giver=giver, loc=loc, pre_ids=pre_ids, rew_ids=rew_ids,
                    obj_txt=obj_txt, tip=tip, giver_npc=giver_npc,
                    xp=_int(extra.get('xp')), money=_int(extra.get('money')),
                    rep=extra.get('rep'),
                )
                for rid in rew_ids:
                    quest_rewards_map.setdefault((qid, rid), 1 if len(rew_ids) > 1 else 0)
                    quest_items_links.add((qid, rid, 'reward'))
                qids_for_dng.append(qid)
            if did in dungeons_map:
                dungeons_map[did]['quests'] = qids_for_dng

    # Merge DungeonsForeverSearch quest rewards
    for qid, (choice_n, rids) in dfs_qrew.items():
        for idx, rid in enumerate(rids):
            is_ch = 1 if idx < choice_n else 0
            quest_rewards_map[(qid, rid)] = is_ch
            quest_items_links.add((qid, rid, 'reward'))

    # 4. Quests from QuestieDB + DungeonsForever dungeon quests + Chain Graph Computation
    quests_map: dict[int, dict] = {}
    quest_npcs_links: set[tuple[int, int, str]] = set()
    quest_objs_links: set[tuple[int, int, str]] = set()

    q_ids, q_l10n = load_qdb_l10n('Quest')
    q_zh_names = q_l10n[0] if len(q_l10n) > 0 and isinstance(q_l10n[0], list) else []
    q_zh_objs = q_l10n[1] if len(q_l10n) > 1 and isinstance(q_l10n[1], list) else []

    for idx, qid in enumerate(q_ids):
        row = _toc_cbor(qmeta, f'X-Quest-{qid}-S', compressed=False)
        if not isinstance(row, dict):
            continue
        en_name = _s(row.get(1))
        zh_name = _s(q_zh_names[idx]) if idx < len(q_zh_names) and q_zh_names[idx] else ''
        if not zh_name and cat and cat.available:
            zh_name = cat.loc['quest'].get(qid, '')
        p_mask = _int(row.get(b'p') or row.get('p'))

        def tfield(fi: int):
            if p_mask & (1 << (fi - 1)):
                return _toc_cbor(qmeta, f'X-Quest-{qid}-{fi}', compressed=False)
            return None

        # Objectives text (prefer zhCN l10n list)
        obj_text = []
        if idx < len(q_zh_objs) and q_zh_objs[idx]:
            raw_ot = q_zh_objs[idx]
            obj_text = [_s(x) for x in raw_ot] if isinstance(raw_ot, list) else [_s(raw_ot)]
        else:
            raw_ot = tfield(8)
            if isinstance(raw_ot, list):
                obj_text = [_s(x) for x in raw_ot if x]

        # StartedBy: {npcIds?, objectIds?, itemIds?} (1-indexed list [npcs, objs, items] in Questie)
        started = {'npcs': [], 'objects': [], 'items': []}
        sb = _slots(tfield(2), 3)
        if isinstance(sb, list):
            if len(sb) > 0 and sb[0]:
                started['npcs'] = _as_int_list(sb[0])
            if len(sb) > 1 and sb[1]:
                started['objects'] = _as_int_list(sb[1])
            if len(sb) > 2 and sb[2]:
                started['items'] = _as_int_list(sb[2])
        for nid in started['npcs']:
            quest_npcs_links.add((qid, nid, 'start'))
        for oid in started['objects']:
            quest_objs_links.add((qid, oid, 'start'))
        for iid in started['items']:
            quest_items_links.add((qid, iid, 'start'))

        # FinishedBy: [npcs, objs]
        finished = {'npcs': [], 'objects': []}
        fb = _slots(tfield(3), 2)
        if isinstance(fb, list):
            if len(fb) > 0 and fb[0]:
                finished['npcs'] = _as_int_list(fb[0])
            if len(fb) > 1 and fb[1]:
                finished['objects'] = _as_int_list(fb[1])
        for nid in finished['npcs']:
            quest_npcs_links.add((qid, nid, 'end'))
        for oid in finished['objects']:
            quest_objs_links.add((qid, oid, 'end'))

        # Objectives: [creatures, objects, items, rep, killCredit, spell]
        objs_clean = []
        raw_obj = _slots(tfield(10), 6)
        if isinstance(raw_obj, list):
            # [0] creature kill objectives: [[npcId, text?], ...]
            if len(raw_obj) > 0 and isinstance(raw_obj[0], list):
                for entry in raw_obj[0]:
                    nid = entry[0] if isinstance(entry, list) and entry else entry
                    if isinstance(nid, int) and nid > 0:
                        txt = _s(entry[1]) if isinstance(entry, list) and len(entry) > 1 else ''
                        objs_clean.append({'kind': 'npc', 'id': nid, 'text': txt})
                        quest_npcs_links.add((qid, nid, 'objective'))
            # [1] object objectives
            if len(raw_obj) > 1 and isinstance(raw_obj[1], list):
                for entry in raw_obj[1]:
                    oid = entry[0] if isinstance(entry, list) and entry else entry
                    if isinstance(oid, int) and oid > 0:
                        txt = _s(entry[1]) if isinstance(entry, list) and len(entry) > 1 else ''
                        objs_clean.append({'kind': 'object', 'id': oid, 'text': txt})
                        quest_objs_links.add((qid, oid, 'objective'))
            # [2] item objectives
            if len(raw_obj) > 2 and isinstance(raw_obj[2], list):
                for entry in raw_obj[2]:
                    iid = entry[0] if isinstance(entry, list) and entry else entry
                    if isinstance(iid, int) and iid > 0:
                        txt = _s(entry[1]) if isinstance(entry, list) and len(entry) > 1 else ''
                        objs_clean.append({'kind': 'item', 'id': iid, 'text': txt})
                        quest_items_links.add((qid, iid, 'objective'))
            # [4] kill credit groups: [[npcList, rootId, text?], ...]
            if len(raw_obj) > 4 and isinstance(raw_obj[4], list):
                for entry in raw_obj[4]:
                    if isinstance(entry, list) and entry and isinstance(entry[0], list):
                        nids = _as_int_list(entry[0])
                        txt = _s(entry[2]) if len(entry) > 2 else ''
                        if nids:
                            for nid in nids:
                                objs_clean.append({'kind': 'npc', 'id': nid, 'text': txt})
                                quest_npcs_links.add((qid, nid, 'objective'))

        trigger = _slots(tfield(9), 2)
        if len(trigger) > 1 and (points := _spawns(trigger[1])):
            objs_clean.append(dict(kind='location', spawns=points))
        for extra in leveling._as_list(tfield(29)):
            fields = _slots(extra, 5)
            if fields and (points := _spawns(fields[0])):
                objs_clean.append(dict(kind='location', spawns=points))
            for ref in leveling._as_list(fields[4] if len(fields) > 4 else None):
                if isinstance(ref, list) and len(ref) >= 2 and _s(ref[0]) in ('npc', 'object'):
                    kind, target = _s(ref[0]), _int(ref[1])
                    if target and not any(o.get('id') == target and o['kind'] == kind for o in objs_clean):
                        objs_clean.append(dict(kind=kind, id=target))
                        links = quest_npcs_links if kind == 'npc' else quest_objs_links
                        links.add((qid, target, 'objective'))

        src_item = _int(row.get(11))
        if src_item > 0:
            quest_items_links.add((qid, src_item, 'source'))
        for rsi in _as_int_list(tfield(21)):
            quest_items_links.add((qid, rsi, 'source'))

        pre_group = _as_int_list(tfield(12))
        pre_single = _as_int_list(tfield(13))
        child_q = _as_int_list(tfield(14))
        excl = _as_int_list(tfield(16))
        bc_list = _as_int_list(tfield(28))
        rep_rew = []
        raw_rep = tfield(26)
        if isinstance(raw_rep, list):
            for pair in raw_rep:
                if isinstance(pair, list) and len(pair) >= 2 and isinstance(pair[0], int):
                    rep_rew.append([int(pair[0]), int(pair[1])])
        req_skill = []
        raw_sk = tfield(18)
        if isinstance(raw_sk, list) and len(raw_sk) >= 2:
            req_skill = [_int(raw_sk[0]), _int(raw_sk[1])]
        req_rep = []
        raw_rr = tfield(19)
        if isinstance(raw_rr, list) and len(raw_rr) >= 2:
            req_rep = [_int(raw_rr[0]), _int(raw_rr[1])]

        zid = _int(row.get(17))
        req_races = _int(row.get(6))
        fac = _quest_faction(req_races)
        dq = dng_quest_meta.get(qid)
        note = ''
        money = 0
        xp = q_xp.get(qid, 0)
        dng_id = ''
        if dq:
            dng_id = dq['dungeon_id']
            if dq['fac'] in ('A', 'H') and fac == 'N':
                fac = dq['fac']
            if dq['pre_ids']:
                for pid in dq['pre_ids']:
                    if pid not in pre_single and pid not in pre_group:
                        pre_single.append(pid)
            if dq['obj_txt'] and not obj_text:
                obj_text = [dq['obj_txt']]
            note = dq['tip']
            if dq['xp'] and not xp:
                xp = dq['xp']
            money = dq['money']
            if dq['giver_npc'] and dq['giver_npc'] not in started['npcs']:
                started['npcs'].append(dq['giver_npc'])
                quest_npcs_links.add((qid, dq['giver_npc'], 'start'))

        quests_map[qid] = dict(
            id=qid,
            name=zh_name or en_name or f'任务 #{qid}',
            name_en=en_name,
            req_lv=_int(row.get(4)),
            quest_lv=_int(row.get(5)),
            zone_id=zid,
            zone_name=dungeons_map[dng_id]['name'] if dng_id in dungeons_map else zone_label(zid),
            faction=fac,
            req_races=req_races,
            req_classes=_int(row.get(7)),
            quest_flags=_int(row.get(23)),
            special_flags=_int(row.get(24)),
            xp=xp,
            money_copper=money,
            source_item_id=src_item,
            next_quest_id=_int(row.get(22)),
            parent_quest_id=_int(row.get(25)),
            breadcrumb_for_id=_int(row.get(27)),
            is_dungeon=1 if dng_id else 0,
            dungeon_id=dng_id,
            objectives_text=obj_text,
            objectives=objs_clean,
            started_by=started,
            finished_by=finished,
            pre_single=pre_single,
            pre_group=pre_group,
            child_quests=child_q,
            exclusive_to=excl,
            breadcrumbs=bc_list,
            rep_reward=rep_rew,
            req_skill=req_skill,
            req_rep=req_rep,
            note=note,
        )

    # Add Infinite-server custom dungeon quests that may not be in QuestieDB yet
    for qid, dq in dng_quest_meta.items():
        if qid in quests_map:
            continue
        dng_id = dq['dungeon_id']
        dname = dungeons_map.get(dng_id, {}).get('name', dng_id)
        started = {'npcs': [dq['giver_npc']] if dq['giver_npc'] else [], 'objects': [], 'items': []}
        if dq['giver_npc']:
            quest_npcs_links.add((qid, dq['giver_npc'], 'start'))
        rep_rew = []
        if isinstance(dq.get('rep'), list):
            for entry in dq['rep']:
                if isinstance(entry, list) and len(entry) >= 2 and isinstance(entry[0], int):
                    rep_rew.append([int(entry[0]), int(entry[1])])
        qname = (cat.loc['quest'].get(qid) if (cat and cat.available) else '') or (
            f'{dname}任务 #{qid}'
        )
        quests_map[qid] = dict(
            id=qid, name=qname, name_en='',
            req_lv=dq['min_lv'], quest_lv=dq['q_lv'], zone_id=0, zone_name=dname,
            faction=dq['fac'], req_races=0, req_classes=0, quest_flags=0, special_flags=0,
            xp=dq['xp'], money_copper=dq['money'], source_item_id=0,
            next_quest_id=0, parent_quest_id=0, breadcrumb_for_id=0,
            is_dungeon=1, dungeon_id=dng_id,
            objectives_text=[dq['obj_txt']] if dq['obj_txt'] else [],
            objectives=[], started_by=started, finished_by={'npcs': [], 'objects': []},
            pre_single=list(dq['pre_ids']), pre_group=[], child_quests=[],
            exclusive_to=[], breadcrumbs=[], rep_reward=rep_rew,
            req_skill=[], req_rep=[],
            note=(' · '.join(x for x in (dq['giver'], dq['loc'], dq['tip']) if x)),
        )

    # Compute connected quest chain components (chain_root_id, chain_len)
    adj: dict[int, set[int]] = defaultdict(set)
    in_deg: dict[int, int] = defaultdict(int)
    for qid, q in quests_map.items():
        for pre in q['pre_single'] + q['pre_group']:
            if pre in quests_map and pre != qid:
                adj[pre].add(qid)
                adj[qid].add(pre)
                in_deg[qid] += 1
        nxt = q['next_quest_id']
        if nxt in quests_map and nxt != qid:
            adj[qid].add(nxt)
            adj[nxt].add(qid)
            in_deg[nxt] += 1
        bc = q['breadcrumb_for_id']
        if bc in quests_map and bc != qid:
            adj[qid].add(bc)
            adj[bc].add(qid)
            in_deg[bc] += 1
        for child in q['child_quests']:
            if child in quests_map and child != qid:
                adj[qid].add(child)
                adj[child].add(qid)
                in_deg[child] += 1

    visited_q: set[int] = set()
    for qid in quests_map:
        if qid in visited_q:
            continue
        comp = []
        dq_bfs = deque([qid])
        visited_q.add(qid)
        while dq_bfs:
            u = dq_bfs.popleft()
            comp.append(u)
            for v in adj.get(u, ()):
                if v not in visited_q:
                    visited_q.add(v)
                    dq_bfs.append(v)
        # Choose earliest root: lowest in-degree, then lowest level, then lowest id
        root = min(comp, key=lambda x: (in_deg.get(x, 0), quests_map[x]['quest_lv'] or 999, x))
        clen = len(comp)
        for u in comp:
            quests_map[u]['chain_root_id'] = root
            quests_map[u]['chain_len'] = clen

    # 5. Item Sets: DB2 ItemSet + DungeonsForever Raid T1 Sets + PvP Sets
    sets_map: dict[int, dict] = {}
    for s in db2_sets:
        sid = _int(s.get('set_id'))
        if sid <= 0:
            continue
        iids = [int(x) for x in json.loads(s.get('item_ids_json') or '[]') if int(x) > 0]
        sets_map[sid] = dict(
            id=sid, name=_s(s.get('name')) or f'套装 #{sid}', category='classic',
            class_tag='', role='', spec='', armor='',
            item_ids=iids, bonuses=set_bonuses.get(sid, []), source_note='',
        )
        for iid in iids:
            if iid in items_map and not items_map[iid]['set_id']:
                items_map[iid]['set_id'] = sid

    raid_sets_raw = _parse_lua_var(ADDONS / 'DungeonsForever' / 'Core' / 'Data' / 'Data_RaidSets.lua', 'ns.RaidSetData =')
    if isinstance(raid_sets_raw, dict):
        for rs in leveling._as_list(raid_sets_raw.get('sets')):
            if not isinstance(rs, dict) or not rs.get('id'):
                continue
            sid = _int(rs['id'])
            iids = _as_int_list(rs.get('ids'))
            bonuses = []
            bmap = rs.get('bonuses')
            if isinstance(bmap, dict):
                for k in sorted(bmap, key=lambda x: _int(x)):
                    bonuses.append([_int(k), _s(bmap[k])])
            sets_map[sid] = dict(
                id=sid, name=_s(rs.get('name')) or f'套装 #{sid}', category='raid_t1',
                class_tag=_s(rs.get('class')), role=_s(rs.get('role')),
                spec=_s(rs.get('spec')), armor=_s(rs.get('armor')),
                item_ids=iids, bonuses=bonuses,
                source_note=f"{_s(raid_sets_raw.get('raid') or '海加尔峰')} T1 套装",
            )
            for iid in iids:
                if iid in items_map:
                    items_map[iid]['set_id'] = sid

    pvp_sets_raw = _parse_lua_var(ADDONS / 'DungeonsForeverPvP' / 'Core' / 'Data' / 'Data_PvPSets.lua', 'ns.PvPSetData =')
    if isinstance(pvp_sets_raw, dict):
        pvp_seq = 90000
        for ps in leveling._as_list(pvp_sets_raw.get('sets')):
            if not isinstance(ps, dict):
                continue
            ctag = _s(ps.get('class'))
            czh = CLASS_ZH.get(ctag, ctag)
            spec = _s(ps.get('spec'))
            for tier_key, tier_lbl in (('blue', '精良 PvP 军装'), ('epic', '史诗 PvP 军装')):
                tmap = ps.get(tier_key)
                if not isinstance(tmap, dict):
                    continue
                for fac_k, fac_lbl in (('A', '联盟'), ('H', '部落')):
                    iids = _as_int_list(tmap.get(fac_k))
                    if not iids:
                        continue
                    pvp_seq += 1
                    spec_part = f'·{spec}' if spec and spec != 'all' else ''
                    sets_map[pvp_seq] = dict(
                        id=pvp_seq,
                        name=f'{czh}{spec_part} {fac_lbl}{tier_lbl}',
                        category='pvp', class_tag=ctag, role=fac_k,
                        spec=spec, armor='', item_ids=iids, bonuses=[],
                        source_note=f'{fac_lbl}荣誉军衔军装',
                    )
                    for iid in iids:
                        if iid in items_map and not items_map[iid]['set_id']:
                            items_map[iid]['set_id'] = pvp_seq

    # 6. Spells: wow_full_database.db (32,187) + DungeonsForeverProf recipes + DungeonsForeverSpell class books
    spells_map: dict[int, dict] = {}
    with closing(sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True)) as sdb:
        sdb.row_factory = sqlite3.Row
        for r in sdb.execute("""SELECT spell_id, name, subtext, description, profession_id,
                                       crafted_item_id, crafted_qty_min, reagents_json
                                FROM spells WHERE lower(source) NOT LIKE '%sample%'"""):
            sid = int(r['spell_id'])
            pid = _int(r['profession_id'])
            cid = _int(r['crafted_item_id'])
            reags = json.loads(r['reagents_json'] or '[]')
            is_rec = 1 if (cid > 0 and reags) else 0
            spells_map[sid] = dict(
                id=sid, name=_s(r['name']), subtext=_s(r['subtext']),
                description=_s(r['description']),
                prof_id=pid, prof_name=market.PROFESSIONS.get(pid, ''),
                skill_req=0, class_tag='', class_tab='', learn_lv=0,
                crafted_item_id=cid, crafted_qty_min=_int(r['crafted_qty_min']),
                reagents=[[int(a['item_id']), int(a['qty'])] for a in reags if a.get('item_id')],
                is_recipe=is_rec, is_class_spell=0, ranks=[],
            )

    if cat and cat.available:
        for sid, rec in cat.recipes_by_spell.items():
            if not isinstance(sid, int):
                continue
            reags = rec['mats']
            cid = rec['output']
            _, pname, _, pid, _ = leveling.PROF_BY_SLUG[rec['slug']]
            cur = spells_map.get(sid)
            if cur is None:
                spells_map[sid] = dict(
                    id=sid, name=cat.spell_name(sid), subtext='', description='',
                    prof_id=pid, prof_name=pname,
                    skill_req=_int(rec.get('learnedAt')), class_tag='', class_tab='', learn_lv=0,
                    crafted_item_id=cid, crafted_qty_min=rec['yieldMin'],
                    reagents=reags, is_recipe=1, is_class_spell=0, ranks=[],
                )
            else:
                cur['prof_id'] = cur['prof_id'] or pid
                cur['prof_name'] = pname or cur['prof_name']
                cur['skill_req'] = _int(rec.get('learnedAt')) or cur['skill_req']
                if cid and not cur['crafted_item_id']:
                    cur['crafted_item_id'] = cid
                if reags and not cur['reagents']:
                    cur['reagents'] = reags
                cur['is_recipe'] = 1

    spell_meta = _load_toc_meta(SPELL_TOC)
    legacy = leveling._as_dict(_parse_lua_var(LEGACY_BOOK, 'ns.SpellBookData ='))
    classes = leveling._as_dict(legacy.get('classes'))
    for tag in CLASS_ZH:
        current = _spell_table(spell_meta, 'SPELLBOOK-CN-' + tag)
        if current:
            classes[tag] = current
    _index_class_spells(spells_map, classes, _spell_table(spell_meta, 'SPELLEXTRA-CN'),
                        _parse_lua_var(CLASS_QUESTS, 'ns.ClassQuestInfo ='),
                        _parse_lua_var(TALENT_TREES, 'ns.TalentTrees ='))
    trainers = _class_trainers(_spell_table(spell_meta, 'TRAINER-CN').get('classes', {}),
                               npcs_map, zone_label)

    _index_trainer_services(spells_map, trainers, npcs_map)

    # 7. Factions: DungeonsForeverFaction + DB2 Faction
    factions_map: dict[int, dict] = {}
    for fid, (fname, fdesc, fpar) in db2_factions.items():
        if not fname:
            continue
        factions_map[fid] = dict(
            id=fid, name=fname, side='neutral', grp='db2',
            description=fdesc, parent_id=fpar, rewards={}, npcs=[], quests=[],
        )

    df_fac = _parse_lua_var(ADDONS / 'DungeonsForeverFaction' / 'Core' / 'Data' / 'Data_Factions.lua', 'ns.FactionsData =')
    df_fnpcs = _parse_lua_var(ADDONS / 'DungeonsForeverFaction' / 'Core' / 'Data' / 'Data_FactionNpcs.lua', 'ns.FactionNpcs =')
    df_fq = _parse_lua_var(ADDONS / 'DungeonsForeverFaction' / 'Core' / 'Data' / 'Data_FactionQuests.lua', 'ns.FactionQuests =')
    df_fqm = _parse_lua_var(ADDONS / 'DungeonsForeverFaction' / 'Core' / 'Data' / 'Data_FactionQM.lua', 'ns.FactionQM =')

    for f in leveling._as_list(df_fac):
        if not isinstance(f, dict) or not f.get('id'):
            continue
        fid = _int(f['id'])
        rews = {}
        if isinstance(f.get('rewards'), dict):
            for st_key, ilist in f['rewards'].items():
                clean = _as_int_list(ilist)
                if clean:
                    rews[_s(st_key)] = clean
        fnpcs = []
        if isinstance(df_fqm, dict) and fid in df_fqm:
            qm = df_fqm[fid]
            if isinstance(qm, list) and qm and isinstance(qm[0], int):
                qnid = qm[0]
                qinfo = npcs_map.get(qnid) or (df_fnpcs.get(qnid) if isinstance(df_fnpcs, dict) else None) or {}
                qname = _s(qinfo.get('name')) or f'军需官 #{qnid}'
                qzone = _s(qinfo.get('zone_name') or qinfo.get('place'))
                coord = f'{round(float(qm[2]), 1)}, {round(float(qm[3]), 1)}' if len(qm) >= 4 else ''
                fnpcs.append(dict(id=qnid, name=qname, zone=qzone, coord=coord))
        fq_list = []
        if isinstance(df_fq, dict) and fid in df_fq:
            for q in leveling._as_list(df_fq[fid]):
                if isinstance(q, dict):
                    qids_here = _as_int_list(q.get('id'))
                    fq_list.append(dict(
                        ids=qids_here, lv=_int(q.get('lv')), req=_int(q.get('req')),
                        side=_s(q.get('side')), obj=_s(q.get('obj')),
                    ))
        prev = factions_map.get(fid, {})
        factions_map[fid] = dict(
            id=fid, name=_s(f.get('name')) or prev.get('name', f'声望 #{fid}'),
            side=_s(f.get('side')) or 'neutral',
            grp=_s(f.get('group')) or 'other',
            description=_s(f.get('desc')) or prev.get('description', ''),
            parent_id=prev.get('parent_id', 0),
            rewards=rews, npcs=fnpcs, quests=fq_list,
        )

    # Also merge FactionNpcs names into npcs_map if missing
    if isinstance(df_fnpcs, dict):
        for nid, info in df_fnpcs.items():
            if isinstance(nid, int) and isinstance(info, dict) and nid not in npcs_map:
                npcs_map[nid] = dict(
                    id=nid, name=_s(info.get('name')), name_en='', subname='声望NPC',
                    min_lv=0, max_lv=0, rank=0, zone_id=0, zone_name=_s(info.get('place')),
                    friendly='AH', faction_id=0, spawns={},
                )

    # Compute fast boolean flags on items, npcs, objects, quests
    items_with_drops = {iid for iid, _ in item_drops} | {iid for iid, _ in item_obj_drops} | {iid for iid, _, _ in item_dungeon_loot}
    items_with_vendors = {iid for iid, _ in item_vendors}
    items_with_quests = {iid for _, iid, _ in quest_items_links} | {iid for _, iid in quest_rewards_map}
    items_with_craft = {sp['crafted_item_id'] for sp in spells_map.values() if sp['is_recipe'] and sp['crafted_item_id'] > 0}
    npcs_with_drops = {nid for _, nid in item_drops}
    npcs_with_vendors = {nid for _, nid in item_vendors}
    npcs_with_quests = {nid for _, nid, _ in quest_npcs_links}
    objs_with_drops = {oid for _, oid in item_obj_drops}
    objs_with_quests = {oid for _, oid, _ in quest_objs_links}
    quests_with_rews = {qid for qid, _ in quest_rewards_map}

    # 8. Write SQLite atomically
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_path.parent) as tmp:
        tmp_db = Path(tmp) / out_path.name
        with closing(sqlite3.connect(tmp_db)) as con:
            _build_schema(con)
            con.executemany(
                'INSERT OR REPLACE INTO areas(id,name,name_en,parent_id) VALUES (?,?,?,?)',
                [(aid, nm, en, pid) for aid, (nm, en, pid) in areas.items()],
            )
            con.executemany(
                """INSERT OR REPLACE INTO items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [(
                    it['id'], it['name'], it['name_en'], it['quality'], it['ilvl'], it['req_lv'],
                    it['class_id'], it['subclass_id'], it['inv_type'], it['bonding'],
                    sell_price(it['id'], it['sell_copper']), it['buy_copper'], it['max_stack'], it['delay_ms'],
                    it['icon_id'], it['description'],
                    json.dumps(it['stat_types'], separators=(',', ':')),
                    json.dumps(it.get('stats', []), separators=(',', ':')),
                    it.get('armor', 0), it.get('dmg_min', 0), it.get('dmg_max', 0), it.get('dps', 0.0),
                    json.dumps(it.get('effects', []), ensure_ascii=False, separators=(',', ':')),
                    it['set_id'], it['gear_src'], it.get('exchange_cost', ''), it['start_quest_id'], it['teaches_spell_id'],
                    1 if it['id'] in items_with_drops else 0,
                    1 if it['id'] in items_with_vendors else 0,
                    1 if it['id'] in items_with_quests else 0,
                    1 if it['id'] in items_with_craft else 0,
                    it['is_gear'],
                ) for it in items_map.values()],
            )
            con.executemany(
                'INSERT OR REPLACE INTO item_drops VALUES (?,?,?,?)',
                [(iid, nid, rate, src) for (iid, nid), (rate, src) in item_drops.items()],
            )
            con.executemany(
                'INSERT OR REPLACE INTO item_obj_drops VALUES (?,?,?)',
                [(iid, oid, rate) for (iid, oid), rate in item_obj_drops.items()],
            )
            con.executemany(
                'INSERT OR IGNORE INTO item_containers VALUES (?,?)',
                list(item_containers),
            )
            con.executemany(
                'INSERT OR REPLACE INTO item_vendors VALUES (?,?,?,?,?,?)',
                [(iid, nid, pr, st, rp, cu) for (iid, nid), (pr, st, rp, cu) in item_vendors.items()],
            )
            con.executemany(
                'INSERT OR REPLACE INTO item_dungeon_loot VALUES (?,?,?,?,?)',
                [(iid, did, bzh, ben, bnt) for (iid, did, bzh), (ben, bnt) in item_dungeon_loot.items()],
            )
            con.executemany(
                'INSERT OR REPLACE INTO npcs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                [(
                    n['id'], n['name'], n['name_en'], n['subname'], n['min_lv'], n['max_lv'],
                    n['rank'], n['zone_id'], n['zone_name'], n['friendly'], n['faction_id'],
                    json.dumps(n['spawns'], separators=(',', ':')),
                    1 if n['id'] in npcs_with_drops else 0,
                    1 if n['id'] in npcs_with_vendors else 0,
                    1 if n['id'] in npcs_with_quests else 0,
                ) for n in npcs_map.values()],
            )
            con.executemany(
                'INSERT OR REPLACE INTO objects VALUES (?,?,?,?,?,?,?,?)',
                [(
                    o['id'], o['name'], o['name_en'], o['zone_id'], o['zone_name'],
                    json.dumps(o['spawns'], separators=(',', ':')),
                    1 if o['id'] in objs_with_drops else 0,
                    1 if o['id'] in objs_with_quests else 0,
                ) for o in objs_map.values()],
            )
            con.executemany(
                """INSERT OR REPLACE INTO quests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [(
                    q['id'], q['name'], q['name_en'], q['req_lv'], q['quest_lv'],
                    q['zone_id'], q['zone_name'], q['faction'], q['req_races'], q['req_classes'],
                    q['quest_flags'], q['special_flags'], q['xp'], q['money_copper'],
                    q['source_item_id'], q['next_quest_id'], q['parent_quest_id'],
                    q['breadcrumb_for_id'], q['chain_root_id'], q['chain_len'],
                    q['is_dungeon'], q['dungeon_id'],
                    1 if q['id'] in quests_with_rews else 0,
                    1 if q['rep_reward'] else 0,
                    json.dumps(q['objectives_text'], ensure_ascii=False, separators=(',', ':')),
                    json.dumps(q['objectives'], ensure_ascii=False, separators=(',', ':')),
                    json.dumps(q['started_by'], separators=(',', ':')),
                    json.dumps(q['finished_by'], separators=(',', ':')),
                    json.dumps(q['pre_single'], separators=(',', ':')),
                    json.dumps(q['pre_group'], separators=(',', ':')),
                    json.dumps(q['child_quests'], separators=(',', ':')),
                    json.dumps(q['exclusive_to'], separators=(',', ':')),
                    json.dumps(q['breadcrumbs'], separators=(',', ':')),
                    json.dumps(q['rep_reward'], separators=(',', ':')),
                    json.dumps(q['req_skill'], separators=(',', ':')),
                    json.dumps(q['req_rep'], separators=(',', ':')),
                    q['note'],
                ) for q in quests_map.values()],
            )
            con.executemany(
                'INSERT OR REPLACE INTO quest_rewards VALUES (?,?,?)',
                [(qid, iid, ch) for (qid, iid), ch in quest_rewards_map.items()],
            )
            con.executemany(
                'INSERT OR IGNORE INTO quest_npcs VALUES (?,?,?)',
                list(quest_npcs_links),
            )
            con.executemany(
                'INSERT OR IGNORE INTO quest_objects VALUES (?,?,?)',
                list(quest_objs_links),
            )
            con.executemany(
                'INSERT OR IGNORE INTO quest_items VALUES (?,?,?)',
                list(quest_items_links),
            )
            con.executemany(
                'INSERT OR REPLACE INTO spells VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                [(
                    sp['id'], sp['name'], sp['subtext'], sp['description'],
                    sp['prof_id'], sp['prof_name'], sp['skill_req'],
                    sp['class_tag'], sp['class_tab'], sp['learn_lv'],
                    sp['crafted_item_id'], sp['crafted_qty_min'],
                    json.dumps(sp['reagents'], separators=(',', ':')),
                    sp['is_recipe'], sp['is_class_spell'],
                    json.dumps(sp['ranks'], separators=(',', ':')),
                    json.dumps(sp.get('learning', {}), ensure_ascii=False, separators=(',', ':')),
                ) for sp in spells_map.values()],
            )
            con.executemany(
                'INSERT OR REPLACE INTO item_sets VALUES (?,?,?,?,?,?,?,?,?,?)',
                [(
                    st['id'], st['name'], st['category'], st['class_tag'], st['role'],
                    st['spec'], st['armor'],
                    json.dumps(st['item_ids'], separators=(',', ':')),
                    json.dumps(st['bonuses'], ensure_ascii=False, separators=(',', ':')),
                    st['source_note'],
                ) for st in sets_map.values()],
            )
            con.executemany(
                'INSERT OR REPLACE INTO dungeons VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                [(
                    d['id'], d['name'], d['name_en'], d['level_min'], d['level_max'],
                    d['is_raid'], d['is_new'], d['zone'], d['boss_count'], d['drop_count'],
                    json.dumps(d['bosses'], ensure_ascii=False, separators=(',', ':')),
                    json.dumps(d['quests'], separators=(',', ':')),
                ) for d in dungeons_map.values()],
            )
            con.executemany(
                'INSERT OR REPLACE INTO factions VALUES (?,?,?,?,?,?,?,?,?)',
                [(
                    f['id'], f['name'], f['side'], f['grp'], f['description'], f['parent_id'],
                    json.dumps(f['rewards'], separators=(',', ':')),
                    json.dumps(f['npcs'], ensure_ascii=False, separators=(',', ':')),
                    json.dumps(f['quests'], ensure_ascii=False, separators=(',', ':')),
                ) for f in factions_map.values()],
            )
            _build_indexes(con)
            elapsed = round(time.time() - t0, 2)
            con.executemany('INSERT OR REPLACE INTO meta VALUES (?,?)', [
                ('schema_ver', str(SCHEMA_VER)),
                ('class_trainers', json.dumps(trainers, ensure_ascii=False)),
                ('vendor_catalog', _vendor_catalog_version()),
                ('no_vendor_ids', json.dumps(sorted(no_vendor_ids()))),
                ('built_at', str(int(time.time()))),
                ('build_sec', str(elapsed)),
            ])
            con.commit()
        tmp_db.replace(out_path)
    return out_path


def _learning_quest(con, qid, faction, fallback=None):
    row = con.execute('SELECT name, faction, req_lv, started_by_json FROM quests WHERE id=?', (qid,)).fetchone()
    if not row:
        return dict(fallback or {'id': qid, 'name': f'任务 #{qid}'}, missing=True)
    if row['faction'] in ('A', 'H') and row['faction'] != faction:
        return None
    quest = dict(fallback or {}, id=qid, name=row['name'], minLevel=row['req_lv'])
    for nid in json.loads(row['started_by_json']).get('npcs', []):
        npc = con.execute('SELECT * FROM npcs WHERE id=?', (nid,)).fetchone()
        if not npc or (npc['friendly'] in ('A', 'H') and npc['friendly'] != faction):
            continue
        positions = json.loads(npc['spawns_json']).get(str(npc['zone_id']))
        quest.update(npcId=nid, npc=npc['name'], zone=npc['zone_name'],
                     coord=','.join(map(str, positions[0])) if positions else '')
        break
    return quest


def _spell_class_name(row):
    if row['is_class_spell'] and not row['class_tag']:
        return '多职业'
    return CLASS_ZH.get(row['class_tag'], '')


def _observed_trainers(con, sid, faction):
    prices = leveling.trainer_services().get(sid, {}).get('npcs', {})
    if not prices:
        return []
    teachers = []
    ids = ','.join('?' for _ in prices)
    for npc in con.execute(f'SELECT * FROM npcs WHERE id IN ({ids})', tuple(prices)):
        if npc['friendly'] not in (faction, 'N', 'AH'):
            continue
        zid = npc['zone_id']
        points = json.loads(npc['spawns_json']).get(str(zid))
        teachers.append(dict(id=npc['id'], name=npc['name'], zone=npc['zone_name'],
                             coord=','.join(map(str, points[0])) if points else '',
                             faction=npc['friendly'], capital=zid in leveling.CAPITAL_IDS,
                             role=npc['subname'], prices=prices[npc['id']]))
    teachers.sort(key=lambda n: (not n['capital'], not n['coord'], not n['prices']))
    # Lead with one NPC per city.
    first = {}
    for n in teachers:
        first.setdefault(n['zone'], n)
    return list(first.values()) + [n for n in teachers if n is not first[n['zone']]]


def _spell_sources(con, row, faction, cat, book, trainers):
    skill = recipe = None
    observed = _observed_trainers(con, row['id'], faction) if row['is_class_spell'] or row['is_recipe'] else []
    if row['is_class_spell']:
        skill = json.loads(row['learning_json'])
        kind = skill['kind']
        if kind == 'shared':
            skill['classes'] = []
            for tag, level in skill['levels'].items():
                choices = [n for n in observed if n['role'] == CLASS_ZH[tag] + '训练师']
                skill['classes'].append(dict(tag=tag, name=CLASS_ZH[tag], level=level, trainers=choices))
        elif kind == 'quest':
            skill['quests'] = [q for qid in skill['quests'] if (q := _learning_quest(con, qid, faction))]
        elif kind == 'portal':
            skill['trainers'] = [n for n in trainers.get('PORTAL', []) if n['zone'] == skill['city']]
        elif kind in ('trainer', 'talentRank'):
            skill['observed'] = bool(observed)
            skill['trainers'] = observed or sorted(
                (n for n in trainers.get(row['class_tag'], []) if n['faction'] in (faction, 'AH', 'N')),
                key=lambda n: not n['capital'])
    if row['is_recipe'] and cat and cat.available:
        recipe = leveling.recipe_source(cat, row['id'], faction, book or {}, full=True)
        if recipe['kind'] == 'trainer':
            ids = {n['id'] for n in observed}
            recipe['trainers'] = observed + [n for n in recipe['trainers'] if n['id'] not in ids]
            prices = sorted({price for n in observed for price in n['prices'].values()})
            if prices:
                recipe['trainingPrices'] = prices
            elif recipe['trainingPrices']:
                recipe['referenceOnly'] = True
        recipe['quests'] = [q for old in recipe['quests']
                            if (q := _learning_quest(con, old['id'], faction, old))]
        for npc in recipe['trainers'] + recipe['vendors']:
            if npc['zone'] and npc['coord']:
                continue
            loc = con.execute('SELECT zone_id, zone_name, spawns_json FROM npcs WHERE id=?', (npc['id'],)).fetchone()
            if loc and (not npc['zone'] or npc['zone'] == loc['zone_name']):
                points = json.loads(loc['spawns_json']).get(str(loc['zone_id']))
                npc.update(zone=loc['zone_name'], coord=','.join(map(str, points[0])) if points else '')
        if skill and recipe['kind'] == 'unknown' and not recipe['itemId']:
            recipe = None
    return skill, recipe


def _learning_preview(con, row, faction, cat, book, trainers):
    skill, recipe = _spell_sources(con, row, faction, cat, book, trainers)
    src = recipe or skill
    if not src:
        return None
    if src['kind'] == 'free':
        return dict(kind='free', label=src['label'])
    preview = {key: src[key] for key in ('kind', 'label', 'tree', 'estimated', 'observed', 'trainingCost',
               'trainingPrices', 'referenceOnly', 'vendorPrice', 'ahPrice', 'exchange') if key in src}
    if src['kind'] == 'shared':
        preview['requirements'] = [f"{c['name']} {c['level']} 级" for c in src['classes']]
    for key in ('trainers', 'vendors', 'quests', 'drops', 'extras', 'craftedBy'):
        if src.get(key):
            entry = src[key][0]
            if key == 'vendors' and entry.get('price') and not src.get('exchange'):
                preview['vendorPrice'] = entry['price']
            if key == 'drops' and src['kind'] == 'ah':
                preview['label'] = '怪物掉落'
            preview.update(place=entry.get('zone'), npc=entry.get('npc') or entry.get('name'))
            break
    return preview


def _trainer_directory(con):
    return json.loads(con.execute("SELECT v FROM meta WHERE k='class_trainers'").fetchone()[0])


class Encyclopedia:
    """Thread-safe read-only query engine over `wow_encyclopedia.sqlite`."""

    def __init__(self, path: Path = ENCYC_DB, db_items=None, db_spells=None, cat=None):
        self.path = path
        self._db_items = db_items
        self._db_spells = db_spells
        self._cat = cat
        self._cast_times = None
        self._lock = threading.Lock()
        self._ready = False
        self._facets_cache = None
        self._token_rewards = loot_token_rewards()
        self._reward_tokens = defaultdict(list)
        for token, rewards in self._token_rewards.items():
            for reward in rewards:
                self._reward_tokens[reward].append(token)

    def ensure_ready(self):
        if self._ready and self.path.is_file():
            return
        with self._lock:
            if self._ready and self.path.is_file():
                return
            need_build = not self.path.is_file() or (
                DB.is_file() and DB.stat().st_mtime_ns > self.path.stat().st_mtime_ns)
            if not need_build:
                try:
                    with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as c:
                        meta = dict(c.execute("SELECT k,v FROM meta WHERE k IN ('schema_ver', 'no_vendor_ids', 'vendor_catalog')"))
                        if (meta.get('schema_ver') != str(SCHEMA_VER)
                                or meta.get('vendor_catalog') != _vendor_catalog_version()
                                or meta.get('no_vendor_ids') != json.dumps(sorted(no_vendor_ids()))):
                            need_build = True
                except Exception:
                    need_build = True
            if need_build:
                build_index(self.path, self._db_items, self._db_spells, self._cat)
            self._ready = True
            self._facets_cache = None

    def _recipe_time(self, row):
        if self._cast_times is None:
            self._cast_times = build_db.spell_cast_seconds()
        sid = row['id']
        rec = self._cat.recipes_by_spell.get(sid) if self._cat else None
        return engine.craft_timing(rec or dict(
            castSec=self._cast_times.get(sid), prof=row['prof_name'],
            skill=row['skill_req'], output=row['crafted_item_id']), self._db_items)

    def _conn(self) -> sqlite3.Connection:
        self.ensure_ready()
        con = sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True, timeout=15)
        con.row_factory = sqlite3.Row
        return con

    def _fmt_stats(self, r) -> list[dict]:
        raw_stats = json.loads(r['stats_json'] or '[]')
        if raw_stats:
            prim: list[tuple[int, dict]] = []
            rest: list[dict] = []
            for pair in raw_stats:
                if isinstance(pair, list) and len(pair) >= 2 and pair[0] in STAT_NAMES and pair[1] != 0:
                    st, val = int(pair[0]), int(pair[1])
                    sign = '+' if val > 0 else ''
                    if st in COMBAT_RATING_DIVISORS:
                        pct = val / COMBAT_RATING_DIVISORS[st]
                        p_str = f'{pct:.1f}'
                        item_d = dict(id=st, name=STAT_NAMES[st], val=val, pct=round(pct, 2),
                                      text=f'{sign}{p_str}% {STAT_NAMES[st]}')
                    else:
                        item_d = dict(id=st, name=STAT_NAMES[st], val=val, text=f'{sign}{val} {STAT_NAMES[st]}')
                    if st in PRIMARY_STAT_ORDER:
                        prim.append((PRIMARY_STAT_ORDER[st], item_d))
                    else:
                        rest.append(item_d)
            prim.sort(key=lambda x: x[0])
            return [x[1] for x in prim] + rest
        effs = json.loads(r['effects_json'] or '[]') if 'effects_json' in r.keys() else []
        if effs:
            return []
        return [dict(id=s, name=STAT_NAMES[s], val=0, text=STAT_NAMES[s])
                for s in json.loads(r['stat_types_json'] or '[]') if s in STAT_NAMES]

    def _item_summary(self, r, book=None) -> dict:
        iid = r['id']
        ah = book.get(iid) if book else None
        cls_id = r['class_id']
        sub_id = r['subclass_id']
        stats = self._fmt_stats(r)
        return dict(
            id=iid, name=r['name'], nameEn=r['name_en'], quality=r['quality'],
            ilvl=r['ilvl'], reqLv=r['req_lv'], classId=cls_id, subId=sub_id,
            className=market.CLASSES.get(cls_id, '其它'),
            subName=market.SUBCLASSES.get((cls_id, sub_id), ''),
            slot=market.INVENTORY_TYPES.get(r['inv_type'], ''),
            invType=r['inv_type'],
            bonding=market.BONDINGS.get(r['bonding'], ''),
            sell=r['sell_copper'], buy=r['buy_copper'], noVendorValue=iid in no_vendor_ids(),
            icon=r['icon_id'],
            stats=stats,
            armor=r['armor'],
            dmgMin=r['dmg_min'],
            dmgMax=r['dmg_max'],
            dps=r['dps'],
            delayMs=r['delay_ms'],
            setId=r['set_id'], gearSrc=r['gear_src'], exchangeCost=r['exchange_cost'],
            ahLow=ah['low'] if ah else None,
            ahUnits=ah['units'] if ah else 0,
        )

    def raid_price_items(self, quotes):
        """Join by exact item ID, keeping tokens separate from their rewards."""
        rows = []
        ids = list(quotes)
        with closing(self._conn()) as con:
            for offset in range(0, len(ids), 500):
                batch = ids[offset:offset + 500]
                marks = ','.join('?' for _ in batch)
                sources = defaultdict(list)
                for iid, raid, boss in con.execute(f"""
                    SELECT l.item_id,d.name,l.boss_name FROM item_dungeon_loot l
                    JOIN dungeons d ON d.id=l.dungeon_id WHERE l.item_id IN ({marks})
                """, batch):
                    sources[iid].append(' · '.join(filter(None, (raid, boss))))
                for r in con.execute(f'SELECT * FROM items WHERE id IN ({marks})', batch):
                    iid = r['id']
                    rewards = self._token_rewards.get(iid, [])
                    if not (r['is_gear'] or rewards):
                        continue
                    rows.append(dict(id=iid, name=r['name'], quality=r['quality'], icon=r['icon_id'],
                                     slot='兑换信物' if rewards else market.INVENTORY_TYPES.get(r['inv_type'], ''),
                                     source=' / '.join(sources[iid]) or r['gear_src'].replace('|', ' · '),
                                     rewards=rewards, **quotes[iid]))
        return rows

    def overview(self, book=None) -> dict:
        with closing(self._conn()) as con:
            if self._facets_cache is None:
                counts = {
                    'items': con.execute('SELECT count(*) FROM items').fetchone()[0],
                    'gear': con.execute('SELECT count(*) FROM items WHERE is_gear=1').fetchone()[0],
                    'quests': con.execute('SELECT count(*) FROM quests').fetchone()[0],
                    'chains': con.execute('SELECT count(DISTINCT chain_root_id) FROM quests WHERE chain_len>=2').fetchone()[0],
                    'npcs': con.execute('SELECT count(*) FROM npcs').fetchone()[0],
                    'objects': con.execute('SELECT count(*) FROM objects').fetchone()[0],
                    'spells': con.execute('SELECT count(*) FROM spells').fetchone()[0],
                    'recipes': con.execute('SELECT count(*) FROM spells WHERE is_recipe=1').fetchone()[0],
                    'sets': con.execute('SELECT count(*) FROM item_sets').fetchone()[0],
                    'dungeons': con.execute('SELECT count(*) FROM dungeons').fetchone()[0],
                    'factions': con.execute("SELECT count(*) FROM factions WHERE grp!='db2'").fetchone()[0],
                }
                q_zones = [
                    [r[0], r[1], r[2]] for r in con.execute(
                        "SELECT zone_id, zone_name, count(*) c FROM quests WHERE zone_name!='' "
                        "GROUP BY zone_id, zone_name HAVING c>=3 ORDER BY c DESC LIMIT 120"
                    )
                ]
                npc_zones = [
                    [r[0], r[1], r[2]] for r in con.execute(
                        "SELECT zone_id, zone_name, count(*) c FROM npcs WHERE zone_id>0 AND zone_name!='' "
                        "GROUP BY zone_id, zone_name HAVING c>=5 ORDER BY c DESC LIMIT 100"
                    )
                ]
                profs = [
                    r[0] for r in con.execute(
                        "SELECT DISTINCT prof_name FROM spells WHERE is_recipe=1 AND prof_name!='' ORDER BY prof_name"
                    )
                ]
                slots = sorted(
                    [[k, v] for k, v in market.INVENTORY_TYPES.items() if k not in (20, 24, 26)],
                    key=lambda x: x[0],
                )
                classes = [[k, v] for k, v in sorted(market.CLASSES.items())]
                stat_opts = [[k, v] for k, v in STAT_NAMES.items()
                             if k in (4, 3, 7, 5, 6, 32, 31, 38, 45, 42, 41, 12, 13, 14, 43, 51, 52, 54, 55, 56)]
                # Featured showcases
                top_chains = [dict(r) for r in con.execute(
                    """SELECT chain_root_id AS id, name, zone_name AS zone, faction, quest_lv AS lv, chain_len AS chainLen
                       FROM quests WHERE id = chain_root_id AND chain_len BETWEEN 4 AND 24 AND name NOT LIKE '任务 #%'
                       ORDER BY chain_len DESC, quest_lv DESC LIMIT 12"""
                )]
                new_dungeons = [dict(r) for r in con.execute(
                    """SELECT id, name, name_en AS nameEn, level_min AS levelMin, level_max AS levelMax,
                              is_raid AS isRaid, is_new AS isNew, zone, boss_count AS bossCount, drop_count AS dropCount
                       FROM dungeons ORDER BY is_raid DESC, is_new DESC, level_min ASC LIMIT 16"""
                )]
                raid_sets = [dict(r) for r in con.execute(
                    """SELECT id, name, class_tag AS classTag, spec, armor, source_note AS sourceNote
                       FROM item_sets WHERE category='raid_t1' ORDER BY id LIMIT 12"""
                )]
                self._facets_cache = dict(
                    counts=counts,
                    facets=dict(
                        classes=classes, slots=slots, stats=stat_opts,
                        questZones=q_zones, npcZones=npc_zones, profs=profs,
                        classTags=[[tag, zh] for _, tag, zh in CLASS_BITS],
                        ranks=[[k, v] for k, v in NPC_RANKS.items()],
                    ),
                    featured=dict(chains=top_chains, dungeons=new_dungeons, sets=raid_sets),
                )
            # Dynamic featured gear with live AH prices
            legendaries = [self._item_summary(r, book) for r in con.execute(
                """SELECT * FROM items WHERE is_gear=1 AND quality>=4 AND ilvl>=60
                   AND name NOT LIKE '%QA%' AND name NOT LIKE '%Test%' AND name NOT LIKE '%测试%'
                   ORDER BY quality DESC, ilvl DESC, id ASC LIMIT 12"""
            )]
            out = dict(self._facets_cache)
            out['featured'] = {**out['featured'], 'gear': legendaries}
            return out

    def _token_clause(self, q: str, cols: list[str]) -> tuple[str, list]:
        toks = [t for t in q.split() if t][:5]
        if not toks:
            return '1=1', []
        parts, args = [], []
        for t in toks:
            like = f'%{t}%'
            parts.append('(' + ' OR '.join(f'{c} LIKE ?' for c in cols) + ')')
            args.extend([like] * len(cols))
        return ' AND '.join(parts), args

    def search(self, q: str, book=None, limit: int = 8) -> dict:
        q = (q or '').strip()
        if not q:
            return dict(q='', groups={})
        limit = max(1, min(30, limit))
        is_id = bool(re.fullmatch(r'#?\d+', q))
        num = int(q.lstrip('#')) if is_id else -1
        pref = f'{q}%'
        with closing(self._conn()) as con:
            def run_items():
                if is_id:
                    rows = con.execute('SELECT * FROM items WHERE id=? LIMIT ?', (num, limit)).fetchall()
                else:
                    w, a = self._token_clause(q, ['name', 'name_en', 'gear_src', 'exchange_cost', 'description'])
                    rows = con.execute(
                        f"""SELECT * FROM items WHERE {w}
                           ORDER BY (name=?) DESC, (name LIKE ?) DESC, quality DESC, ilvl DESC LIMIT ?""",
                        (*a, q, pref, limit),
                    ).fetchall()
                return [self._item_summary(r, book) for r in rows]

            def run_quests():
                if is_id:
                    rows = con.execute('SELECT * FROM quests WHERE id=? LIMIT ?', (num, limit)).fetchall()
                else:
                    w, a = self._token_clause(q, ['name', 'name_en', 'zone_name'])
                    rows = con.execute(
                        f"""SELECT * FROM quests WHERE {w}
                           ORDER BY (name=?) DESC, (name LIKE ?) DESC, chain_len DESC, quest_lv DESC LIMIT ?""",
                        (*a, q, pref, limit),
                    ).fetchall()
                return [dict(id=r['id'], name=r['name'], nameEn=r['name_en'], lv=r['quest_lv'],
                             reqLv=r['req_lv'], zone=r['zone_name'], faction=r['faction'],
                             chainLen=r['chain_len'], isDungeon=bool(r['is_dungeon']), xp=r['xp'])
                        for r in rows]

            def run_npcs():
                if is_id:
                    rows = con.execute('SELECT * FROM npcs WHERE id=? LIMIT ?', (num, limit)).fetchall()
                else:
                    w, a = self._token_clause(q, ['name', 'name_en', 'subname', 'zone_name'])
                    rows = con.execute(
                        f"""SELECT * FROM npcs WHERE {w}
                           ORDER BY (name=?) DESC, (name LIKE ?) DESC, rank DESC, max_lv DESC LIMIT ?""",
                        (*a, q, pref, limit),
                    ).fetchall()
                return [dict(id=r['id'], name=r['name'], nameEn=r['name_en'], subname=r['subname'],
                             minLv=r['min_lv'], maxLv=r['max_lv'], rank=r['rank'],
                             rankName=NPC_RANKS.get(r['rank'], '普通'), zone=r['zone_name'], zoneId=r['zone_id'],
                             friendly=r['friendly'], hasDrops=bool(r['has_drops']),
                             hasVendors=bool(r['has_vendors']), hasQuests=bool(r['has_quests']))
                        for r in rows]

            def run_objects():
                if is_id:
                    rows = con.execute('SELECT * FROM objects WHERE id=? LIMIT ?', (num, limit)).fetchall()
                else:
                    w, a = self._token_clause(q, ['name', 'name_en', 'zone_name'])
                    rows = con.execute(
                        f"""SELECT * FROM objects WHERE {w}
                           ORDER BY (name=?) DESC, (name LIKE ?) DESC, has_drops DESC, has_quests DESC LIMIT ?""",
                        (*a, q, pref, limit),
                    ).fetchall()
                return [dict(id=r['id'], name=r['name'], nameEn=r['name_en'], zone=r['zone_name'],
                             hasDrops=bool(r['has_drops']), hasQuests=bool(r['has_quests']))
                        for r in rows]

            def run_spells():
                if is_id:
                    rows = con.execute('SELECT * FROM spells WHERE id=? LIMIT ?', (num, limit)).fetchall()
                else:
                    w, a = self._token_clause(q, ['name', 'description', 'prof_name'])
                    rows = con.execute(
                        f"""SELECT * FROM spells WHERE {w}
                           ORDER BY (name=?) DESC, (name LIKE ?) DESC, is_recipe DESC, is_class_spell DESC, id ASC LIMIT ?""",
                        (*a, q, pref, limit),
                    ).fetchall()
                return [dict(id=r['id'], name=r['name'], subtext=r['subtext'], prof=r['prof_name'],
                             skill=r['skill_req'], classTag=r['class_tag'],
                             className=_spell_class_name(r),
                             learnLv=r['learn_lv'], isRecipe=bool(r['is_recipe']),
                             **(self._recipe_time(r) if r['is_recipe'] else {}),
                             isClassSpell=bool(r['is_class_spell']),
                             craftedItem=r['crafted_item_id'])
                        for r in rows]

            def run_sets():
                if is_id:
                    rows = con.execute('SELECT * FROM item_sets WHERE id=? LIMIT ?', (num, limit)).fetchall()
                else:
                    w, a = self._token_clause(q, ['name', 'source_note', 'spec'])
                    rows = con.execute(
                        f"""SELECT * FROM item_sets WHERE {w}
                           ORDER BY (name=?) DESC, (category='raid_t1') DESC, id ASC LIMIT ?""",
                        (*a, q, limit),
                    ).fetchall()
                return [dict(id=r['id'], name=r['name'], category=r['category'],
                             classTag=r['class_tag'], className=CLASS_ZH.get(r['class_tag'], ''),
                             spec=r['spec'], pieces=len(json.loads(r['item_ids_json'] or '[]')),
                             sourceNote=r['source_note'])
                        for r in rows]

            def run_dungeons():
                w, a = self._token_clause(q, ['name', 'name_en', 'zone', 'id'])
                rows = con.execute(
                    f"""SELECT * FROM dungeons WHERE {w}
                       ORDER BY is_raid DESC, is_new DESC, level_min ASC LIMIT ?""",
                    (*a, limit),
                ).fetchall()
                return [dict(id=r['id'], name=r['name'], nameEn=r['name_en'],
                             levelMin=r['level_min'], levelMax=r['level_max'],
                             isRaid=bool(r['is_raid']), isNew=bool(r['is_new']),
                             zone=r['zone'], bossCount=r['boss_count'], dropCount=r['drop_count'])
                        for r in rows]

            def run_factions():
                if is_id:
                    rows = con.execute('SELECT * FROM factions WHERE id=? LIMIT ?', (num, limit)).fetchall()
                else:
                    w, a = self._token_clause(q, ['name', 'description'])
                    rows = con.execute(
                        f"""SELECT * FROM factions WHERE {w}
                           ORDER BY (grp!='db2') DESC, (name=?) DESC, id ASC LIMIT ?""",
                        (*a, q, limit),
                    ).fetchall()
                return [dict(id=r['id'], name=r['name'], side=r['side'], grp=r['grp'],
                             grpLabel=FACTION_GROUPS.get(r['grp'], '阵营'),
                             desc=r['description'][:120])
                        for r in rows]

            groups = dict(
                items=run_items(),
                quests=run_quests(),
                npcs=run_npcs(),
                objects=run_objects(),
                spells=run_spells(),
                sets=run_sets(),
                dungeons=run_dungeons(),
                factions=run_factions(),
            )
            return dict(q=q, groups=groups)

    def browse(self, tab: str, params: dict, book=None, *, dungeon_matches=None, faction='H') -> dict:
        pg = max(1, _int(params.get('pg'), 1))
        per_page = max(10, min(60, _int(params.get('perPage'), 25)))
        offset = (pg - 1) * per_page
        q = (params.get('q') or '').strip()
        is_id = bool(re.fullmatch(r'#?\d+', q))
        num_id = int(q.lstrip('#')) if is_id else -1
        like = f'%{q}%'
        sort = params.get('sort') or ''
        desc = params.get('desc', '1') != '0'
        direction = 'DESC' if desc else 'ASC'

        with closing(self._conn()) as con:
            if tab in ('gear', 'items'):
                where = ['1=1']
                args = []
                if tab == 'gear':
                    where.append('is_gear=1')
                if q:
                    if is_id:
                        where.append('id=?')
                        args.append(num_id)
                    else:
                        tw, ta = self._token_clause(q, ['name', 'name_en', 'gear_src', 'exchange_cost', 'description'])
                        where.append(f'({tw})')
                        args.extend(ta)
                if params.get('qual') not in (None, ''):
                    where.append('quality=?')
                    args.append(_int(params['qual']))
                if params.get('cls') not in (None, ''):
                    where.append('class_id=?')
                    args.append(_int(params['cls']))
                if params.get('sub') not in (None, ''):
                    where.append('subclass_id=?')
                    args.append(_int(params['sub']))
                if params.get('slot') not in (None, ''):
                    sv = _int(params['slot'])
                    if sv == 5:
                        where.append('inv_type IN (5,20)')
                    elif sv == 15:
                        where.append('inv_type IN (15,26)')
                    else:
                        where.append('inv_type=?')
                        args.append(sv)
                if params.get('bind') not in (None, ''):
                    where.append('bonding=?')
                    args.append(_int(params['bind']))
                if params.get('stat') not in (None, ''):
                    st = _int(params['stat'])
                    where.append("(stat_types_json LIKE ? OR stat_types_json LIKE ? OR stat_types_json LIKE ? OR stat_types_json=?)")
                    args.extend([f'[{st},%', f'%,{st},%', f'%,{st}]', f'[{st}]'])
                if params.get('minLv') not in (None, ''):
                    where.append('req_lv>=?')
                    args.append(_int(params['minLv']))
                if params.get('maxLv') not in (None, ''):
                    where.append('req_lv<=?')
                    args.append(_int(params['maxLv']))
                if params.get('src') == 'drop':
                    where.append('has_drops=1')
                elif params.get('src') == 'vendor':
                    where.append('has_vendors=1')
                elif params.get('src') == 'quest':
                    where.append('has_quests=1')
                elif params.get('src') == 'craft':
                    where.append('has_craft=1')
                elif params.get('src') == 'startq':
                    where.append('start_quest_id>0')
                elif params.get('src') == 'set':
                    where.append('set_id>0')
                if params.get('onAh') == '1' and book:
                    ah_ids = sorted(book.keys())
                    if not ah_ids:
                        return dict(tab=tab, total=0, pg=1, perPage=per_page, rows=[])
                    # Use temp table / IN chunk safely via SQLite carray-free filter
                    ph = ','.join('?' for _ in ah_ids)
                    where.append(f'id IN ({ph})')
                    args.extend(ah_ids)
                # Hide obvious QA test items unless specifically searched
                if not q:
                    where.append("name NOT LIKE '%QATest%' AND name NOT LIKE '%测试%'")
                order_map = {
                    'ilvl': f'ilvl {direction}, quality DESC, id ASC',
                    'qual': f'quality {direction}, ilvl DESC, id ASC',
                    'reqLv': f'req_lv {direction}, ilvl DESC, id ASC',
                    'sell': f'sell_copper {direction}, ilvl DESC, id ASC',
                    'id': f'id {direction}',
                }
                order_sql = order_map.get(sort, 'quality DESC, ilvl DESC, id ASC')
                wsql = ' AND '.join(where)
                total = con.execute(f'SELECT count(*) FROM items WHERE {wsql}', args).fetchone()[0]
                rows = con.execute(
                    f'SELECT * FROM items WHERE {wsql} ORDER BY {order_sql} LIMIT ? OFFSET ?',
                    [*args, per_page, offset],
                ).fetchall()
                return dict(tab=tab, total=total, pg=pg, perPage=per_page,
                            rows=[self._item_summary(r, book) for r in rows])

            if tab == 'quests':
                where = ['1=1']
                args = []
                if q:
                    if is_id:
                        where.append('id=?')
                        args.append(num_id)
                    else:
                        tw, ta = self._token_clause(q, ['name', 'name_en', 'zone_name', 'objectives_text_json'])
                        where.append(f'({tw})')
                        args.extend(ta)
                if params.get('fac') in ('A', 'H', 'N'):
                    where.append('faction=?')
                    args.append(params['fac'])
                if params.get('zone') not in (None, ''):
                    where.append('zone_id=?')
                    args.append(_int(params['zone']))
                if params.get('minLv') not in (None, ''):
                    where.append('quest_lv>=?')
                    args.append(_int(params['minLv']))
                if params.get('maxLv') not in (None, ''):
                    where.append('quest_lv<=?')
                    args.append(_int(params['maxLv']))
                if params.get('chain') == '1':
                    where.append('chain_len>=2')
                if params.get('chainRoot') == '1':
                    where.append('chain_len>=2 AND id=chain_root_id')
                if params.get('dng') == '1':
                    where.append('is_dungeon=1')
                if params.get('rew') == '1':
                    where.append('has_reward_items=1')
                if params.get('rep') == '1':
                    where.append('has_rep_reward=1')
                if params.get('repeat') == '1':
                    where.append('(special_flags & 1)!=0')
                order_map = {
                    'lv': f'quest_lv {direction}, id ASC',
                    'chain': f'chain_len {direction}, quest_lv ASC, id ASC',
                    'xp': f'xp {direction}, quest_lv DESC, id ASC',
                    'id': f'id {direction}',
                }
                order_sql = order_map.get(sort, 'chain_len DESC, quest_lv ASC, id ASC' if params.get('chain') == '1' else 'quest_lv ASC, chain_len DESC, id ASC')
                wsql = ' AND '.join(where)
                total = con.execute(f'SELECT count(*) FROM quests WHERE {wsql}', args).fetchone()[0]
                rows = con.execute(
                    f'SELECT * FROM quests WHERE {wsql} ORDER BY {order_sql} LIMIT ? OFFSET ?',
                    [*args, per_page, offset],
                ).fetchall()
                return dict(tab=tab, total=total, pg=pg, perPage=per_page, rows=[
                    dict(id=r['id'], name=r['name'], nameEn=r['name_en'],
                         lv=r['quest_lv'], reqLv=r['req_lv'], zone=r['zone_name'],
                         faction=r['faction'], classes=_decode_classes(r['req_classes']),
                         xp=r['xp'], money=r['money_copper'],
                         chainLen=r['chain_len'], chainRoot=r['chain_root_id'],
                         isDungeon=bool(r['is_dungeon']), dungeonId=r['dungeon_id'],
                         hasRewards=bool(r['has_reward_items']), hasRep=bool(r['has_rep_reward']),
                         repeatable=bool(r['special_flags'] & 1))
                    for r in rows
                ])

            if tab == 'npcs':
                where = ['1=1']
                args = []
                if q:
                    if is_id:
                        where.append('id=?')
                        args.append(num_id)
                    else:
                        tw, ta = self._token_clause(q, ['name', 'name_en', 'subname', 'zone_name'])
                        where.append(f'({tw})')
                        args.extend(ta)
                if params.get('rank') not in (None, ''):
                    where.append('rank=?')
                    args.append(_int(params['rank']))
                if params.get('zone') not in (None, ''):
                    where.append('zone_id=?')
                    args.append(_int(params['zone']))
                if params.get('friendly') in ('A', 'H', 'AH'):
                    where.append('friendly=?')
                    args.append(params['friendly'])
                elif params.get('friendly') == 'hostile':
                    where.append("friendly=''")
                if params.get('role') == 'drops':
                    where.append('has_drops=1')
                elif params.get('role') == 'vendors':
                    where.append('has_vendors=1')
                elif params.get('role') == 'quests':
                    where.append('has_quests=1')
                order_map = {
                    'lv': f'max_lv {direction}, rank DESC, id ASC',
                    'rank': f'rank {direction}, max_lv DESC, id ASC',
                    'id': f'id {direction}',
                }
                order_sql = order_map.get(sort, 'rank DESC, has_drops DESC, max_lv DESC, id ASC')
                wsql = ' AND '.join(where)
                total = con.execute(f'SELECT count(*) FROM npcs WHERE {wsql}', args).fetchone()[0]
                rows = con.execute(
                    f'SELECT * FROM npcs WHERE {wsql} ORDER BY {order_sql} LIMIT ? OFFSET ?',
                    [*args, per_page, offset],
                ).fetchall()
                return dict(tab=tab, total=total, pg=pg, perPage=per_page, rows=[
                    dict(id=r['id'], name=r['name'], nameEn=r['name_en'], subname=r['subname'],
                         minLv=r['min_lv'], maxLv=r['max_lv'], rank=r['rank'],
                         rankName=NPC_RANKS.get(r['rank'], '普通'), zone=r['zone_name'],
                         friendly=r['friendly'], hasDrops=bool(r['has_drops']),
                         hasVendors=bool(r['has_vendors']), hasQuests=bool(r['has_quests']))
                    for r in rows
                ])

            if tab == 'objects':
                where = ['1=1']
                args = []
                if q:
                    if is_id:
                        where.append('id=?')
                        args.append(num_id)
                    else:
                        tw, ta = self._token_clause(q, ['name', 'name_en', 'zone_name'])
                        where.append(f'({tw})')
                        args.extend(ta)
                if params.get('role') == 'drops':
                    where.append('has_drops=1')
                elif params.get('role') == 'quests':
                    where.append('has_quests=1')
                wsql = ' AND '.join(where)
                total = con.execute(f'SELECT count(*) FROM objects WHERE {wsql}', args).fetchone()[0]
                rows = con.execute(
                    f'SELECT * FROM objects WHERE {wsql} ORDER BY has_drops DESC, has_quests DESC, id ASC LIMIT ? OFFSET ?',
                    [*args, per_page, offset],
                ).fetchall()
                return dict(tab=tab, total=total, pg=pg, perPage=per_page, rows=[
                    dict(id=r['id'], name=r['name'], nameEn=r['name_en'], zone=r['zone_name'],
                         hasDrops=bool(r['has_drops']), hasQuests=bool(r['has_quests']))
                    for r in rows
                ])

            if tab == 'spells':
                where = ['1=1']
                args = []
                if q:
                    if is_id:
                        where.append('id=?')
                        args.append(num_id)
                    else:
                        tw, ta = self._token_clause(q, ['name', 'subtext', 'description', 'prof_name'])
                        where.append(f'({tw})')
                        args.extend(ta)
                skind = params.get('skind') or ''
                if skind == 'recipe':
                    where.append('is_recipe=1')
                elif skind == 'class':
                    where.append('is_class_spell=1')
                if params.get('prof'):
                    where.append('prof_name=?')
                    args.append(params['prof'])
                if params.get('classTag'):
                    where.append("(class_tag=? OR (is_class_spell=1 AND class_tag='' AND instr(learning_json, ?)>0))")
                    args.extend([params['classTag'], json.dumps(params['classTag']) + ':'])
                wsql = ' AND '.join(where)
                order_sql = 'skill_req=0, skill_req ASC, id ASC' if (skind == 'recipe' or params.get('prof')) else (
                    'learn_lv=0, learn_lv ASC, id ASC' if (skind == 'class' or params.get('classTag')) else
                    '(is_recipe AND skill_req>0) DESC, is_class_spell DESC, is_recipe DESC, id ASC'
                )
                total = con.execute(f'SELECT count(*) FROM spells WHERE {wsql}', args).fetchone()[0]
                rows = con.execute(
                    f'SELECT * FROM spells WHERE {wsql} ORDER BY {order_sql} LIMIT ? OFFSET ?',
                    [*args, per_page, offset],
                ).fetchall()
                trainers = _trainer_directory(con)
                # Fetch crafted item icons for recipe rows
                cids = [r['crafted_item_id'] for r in rows if r['crafted_item_id'] > 0]
                cmap = {}
                if cids:
                    ph = ','.join('?' for _ in cids)
                    cmap = {x['id']: dict(x) for x in con.execute(f'SELECT id, name, icon_id, quality FROM items WHERE id IN ({ph})', cids)}
                return dict(tab=tab, total=total, pg=pg, perPage=per_page, rows=[
                    dict(id=r['id'], name=r['name'], subtext=r['subtext'],
                         desc=r['description'][:120], prof=r['prof_name'], skill=r['skill_req'],
                         classTag=r['class_tag'], className=_spell_class_name(r),
                         classTab=r['class_tab'], learnLv=r['learn_lv'],
                         isRecipe=bool(r['is_recipe']), isClassSpell=bool(r['is_class_spell']),
                         **(self._recipe_time(r) if r['is_recipe'] else {}),
                         learning=_learning_preview(con, r, faction, self._cat, book, trainers),
                         crafted=cmap.get(r['crafted_item_id']))
                    for r in rows
                ])

            if tab == 'sets':
                where = ['1=1']
                args = []
                if q:
                    if is_id:
                        where.append('id=?')
                        args.append(num_id)
                    else:
                        where.append('(name LIKE ? OR spec LIKE ? OR source_note LIKE ?)')
                        args.extend([like, like, like])
                if params.get('setCat'):
                    where.append('category=?')
                    args.append(params['setCat'])
                if params.get('classTag'):
                    where.append('class_tag=?')
                    args.append(params['classTag'])
                wsql = ' AND '.join(where)
                total = con.execute(f'SELECT count(*) FROM item_sets WHERE {wsql}', args).fetchone()[0]
                rows = con.execute(
                    f"SELECT * FROM item_sets WHERE {wsql} ORDER BY (category='raid_t1') DESC, (category='pvp') DESC, id ASC LIMIT ? OFFSET ?",
                    [*args, per_page, offset],
                ).fetchall()
                out_rows = []
                for r in rows:
                    iids = json.loads(r['item_ids_json'] or '[]')
                    bonuses = json.loads(r['bonuses_json'] or '[]')
                    sample = []
                    if iids:
                        ph = ','.join('?' for _ in iids[:6])
                        imap = {x['id']: dict(x) for x in con.execute(f'SELECT id, name, icon_id, quality FROM items WHERE id IN ({ph})', iids[:6])}
                        sample = [imap[i] for i in iids[:6] if i in imap]
                    out_rows.append(dict(
                        id=r['id'], name=r['name'], category=r['category'],
                        classTag=r['class_tag'], className=CLASS_ZH.get(r['class_tag'], ''),
                        role=r['role'], spec=r['spec'], armor=r['armor'],
                        pieces=len(iids), bonusCount=len(bonuses),
                        sourceNote=r['source_note'], preview=sample,
                    ))
                return dict(tab=tab, total=total, pg=pg, perPage=per_page, rows=out_rows)

            if tab == 'dungeons':
                where = ['1=1']
                args = []
                if q:
                    where.append('(name LIKE ? OR name_en LIKE ? OR zone LIKE ?)')
                    args.extend([like, like, like])
                dk = params.get('dkind') or ''
                if dk == 'raid':
                    where.append('is_raid=1')
                elif dk == 'dungeon':
                    where.append('is_raid=0')
                elif dk == 'new':
                    where.append('is_new=1')
                wsql = ' AND '.join(where)
                rows = con.execute(
                    f'SELECT * FROM dungeons WHERE {wsql} ORDER BY is_raid DESC, level_min ASC, name ASC',
                    args,
                ).fetchall()
                cards = [
                    dict(id=r['id'], name=r['name'], nameEn=r['name_en'],
                         levelMin=r['level_min'], levelMax=r['level_max'],
                         isRaid=bool(r['is_raid']), isNew=bool(r['is_new']),
                         zone=r['zone'], bossCount=r['boss_count'], dropCount=r['drop_count'],
                         questCount=len(json.loads(r['quests_json'] or '[]')))
                    for r in rows
                ]
                if dungeon_matches is not None:
                    drops = defaultdict(list)
                    for x in con.execute("""SELECT DISTINCT dl.dungeon_id, i.id, i.name, i.quality, i.icon_id, i.ilvl
                                            FROM item_dungeon_loot dl JOIN items i ON dl.item_id=i.id"""):
                        if x['id'] in dungeon_matches:
                            drops[x['dungeon_id']].append(x)
                    cards = [card for card in cards if drops[card['id']]]
                    for card in cards:
                        hits = drops[card['id']]
                        hits.sort(key=lambda x: (dungeon_matches[x['id']]['rank'] or float('inf'),
                                                 -x['quality'], -x['ilvl'], x['id']))
                        card.update(matchCount=len(hits),
                                    rankedCount=sum(1 <= dungeon_matches[x['id']]['rank'] <= 10 for x in hits),
                                    preview=[dict(id=x['id'], name=x['name'], icon=x['icon_id'],
                                                  quality=x['quality'], match=dungeon_matches[x['id']]) for x in hits[:4]])
                    cards.sort(key=lambda c: (-c['matchCount'], -c['rankedCount']))
                return dict(tab=tab, total=len(cards), pg=1, perPage=len(cards) or 1, rows=cards)

            if tab == 'factions':
                where = ['1=1']
                args = []
                if q:
                    if is_id:
                        where.append('id=?')
                        args.append(num_id)
                    else:
                        where.append('(name LIKE ? OR description LIKE ?)')
                        args.extend([like, like])
                if params.get('allFac') != '1' and not q:
                    where.append("grp!='db2'")
                if params.get('side') in ('alliance', 'horde', 'neutral'):
                    where.append('side=?')
                    args.append(params['side'])
                wsql = ' AND '.join(where)
                total = con.execute(f'SELECT count(*) FROM factions WHERE {wsql}', args).fetchone()[0]
                rows = con.execute(
                    f"SELECT * FROM factions WHERE {wsql} ORDER BY (grp!='db2') DESC, grp ASC, id ASC LIMIT ? OFFSET ?",
                    [*args, per_page, offset],
                ).fetchall()
                out_rows = []
                for r in rows:
                    rews = json.loads(r['rewards_json'] or '{}')
                    rcnt = sum(len(v) for v in rews.values() if isinstance(v, list))
                    qcnt = len(json.loads(r['quests_json'] or '[]'))
                    out_rows.append(dict(
                        id=r['id'], name=r['name'], side=r['side'], grp=r['grp'],
                        grpLabel=FACTION_GROUPS.get(r['grp'], '阵营'),
                        desc=r['description'], rewardCount=rcnt, questCount=qcnt,
                    ))
                return dict(tab=tab, total=total, pg=pg, perPage=per_page, rows=out_rows)

        raise ValueError(f'未知数据库分类: {tab}')

    def _build_quest_chain(self, con: sqlite3.Connection, root_id: int, cur_id: int) -> list[dict]:
        """Return ordered steps of the connected quest chain containing `cur_id`."""
        rows = con.execute(
            'SELECT * FROM quests WHERE chain_root_id=? ORDER BY quest_lv ASC, id ASC',
            (root_id,),
        ).fetchall()
        if len(rows) <= 1:
            return []
        by_id = {r['id']: r for r in rows}
        # Build directed edges: pre -> post
        preds: dict[int, set[int]] = defaultdict(set)
        succs: dict[int, set[int]] = defaultdict(set)
        for r in rows:
            qid = r['id']
            for pre in json.loads(r['pre_single_json'] or '[]') + json.loads(r['pre_group_json'] or '[]'):
                if pre in by_id and pre != qid:
                    preds[qid].add(pre)
                    succs[pre].add(qid)
            nxt = r['next_quest_id']
            if nxt in by_id and nxt != qid:
                preds[nxt].add(qid)
                succs[qid].add(nxt)
            bc = r['breadcrumb_for_id']
            if bc in by_id and bc != qid:
                preds[bc].add(qid)
                succs[qid].add(bc)
            for ch in json.loads(r['child_quests_json'] or '[]'):
                if ch in by_id and ch != qid:
                    preds[ch].add(qid)
                    succs[qid].add(ch)

        # If component is huge (>24 nodes, e.g. starter-zone breadcrumb hub), focus on directed lineage of cur_id
        if len(by_id) > 24 and cur_id in by_id:
            keep = {cur_id}
            # Walk ancestors (predecessors)
            q_up = deque([cur_id])
            while q_up and len(keep) < 28:
                u = q_up.popleft()
                for p in sorted(preds[u], key=lambda x: (by_id[x]['quest_lv'] or 999, x)):
                    if p not in keep:
                        keep.add(p)
                        q_up.append(p)
                        if len(keep) >= 28:
                            break
            # Walk descendants (successors)
            q_dn = deque([cur_id])
            while q_dn and len(keep) < 36:
                u = q_dn.popleft()
                for s in sorted(succs[u], key=lambda x: (by_id[x]['quest_lv'] or 999, x)):
                    if s not in keep:
                        keep.add(s)
                        q_dn.append(s)
                        if len(keep) >= 36:
                            break
            by_id = {k: by_id[k] for k in keep}
            preds = defaultdict(set, {k: {p for p in preds[k] if p in keep} for k in keep})
            succs = defaultdict(set, {k: {s for s in succs[k] if s in keep} for k in keep})

        # Kahn's topological sort with level/id tie-breaking
        indeg = {qid: len(preds[qid]) for qid in by_id}
        depth = {qid: 1 for qid in by_id}
        ready = sorted([qid for qid, d in indeg.items() if d == 0],
                       key=lambda x: (by_id[x]['quest_lv'] or 999, x))
        ordered = []
        seen = set()
        while ready:
            u = ready.pop(0)
            if u in seen:
                continue
            seen.add(u)
            ordered.append(u)
            for v in sorted(succs[u], key=lambda x: (by_id[x]['quest_lv'] or 999, x)):
                depth[v] = max(depth[v], depth[u] + 1)
                indeg[v] -= 1
                if indeg[v] <= 0 and v not in seen:
                    ready.append(v)
                    ready.sort(key=lambda x: (depth[x], by_id[x]['quest_lv'] or 999, x))
        # Append any remaining cycle nodes cleanly
        for qid in by_id:
            if qid not in seen:
                ordered.append(qid)

        # Fetch reward item previews for chain steps
        ph = ','.join('?' for _ in ordered)
        rew_by_q: dict[int, list[dict]] = defaultdict(list)
        for rw in con.execute(
            f"""SELECT qr.quest_id, i.id, i.name, i.icon_id, i.quality
                FROM quest_rewards qr JOIN items i ON i.id=qr.item_id
                WHERE qr.quest_id IN ({ph}) ORDER BY i.quality DESC, i.ilvl DESC""",
            ordered,
        ):
            if len(rew_by_q[rw['quest_id']]) < 4:
                rew_by_q[rw['quest_id']].append(dict(
                    id=rw['id'], name=rw['name'], icon=rw['icon_id'], quality=rw['quality']
                ))

        out = []
        for idx, qid in enumerate(ordered, 1):
            r = by_id[qid]
            out.append(dict(
                step=idx, depth=depth[qid], id=qid, name=r['name'],
                lv=r['quest_lv'], reqLv=r['req_lv'], zone=r['zone_name'],
                faction=r['faction'], xp=r['xp'],
                isCurrent=(qid == cur_id),
                isBreadcrumb=bool(r['breadcrumb_for_id']),
                preSingle=[x for x in json.loads(r['pre_single_json'] or '[]') if x in by_id],
                preGroup=[x for x in json.loads(r['pre_group_json'] or '[]') if x in by_id],
                rewards=rew_by_q.get(qid, []),
            ))
        return out

    def _exchange_items(self, con, ids):
        if not ids:
            return []
        ph = ','.join('?' for _ in ids)
        rows = con.execute(f"""SELECT i.id, i.name, i.icon_id, i.quality, i.ilvl, i.inv_type,
                                      s.name AS set_name, s.class_tag, s.spec
                               FROM items i LEFT JOIN item_sets s ON i.set_id=s.id
                               WHERE i.id IN ({ph})""", ids)
        by_id = {r['id']: dict(id=r['id'], name=r['name'], icon=r['icon_id'], quality=r['quality'],
                                ilvl=r['ilvl'], slot=market.INVENTORY_TYPES.get(r['inv_type'], ''),
                                setName=r['set_name'] or '', className=CLASS_ZH.get(r['class_tag'], ''),
                                spec=r['spec'] or '') for r in rows}
        return [by_id[i] for i in ids if i in by_id]

    def detail(self, kind: str, entity_id: str, book=None, cat=None, faction: str = 'H',
               *, vendors=None, by_out=None, fee=None, subcraft: str = 'same', dungeon_matches=None) -> dict:
        items_cat = self._db_items or {}
        def _prof_name_for(sp_row) -> str:
            pn = sp_row['prof_name'] or ''
            if not pn and cat and cat.available:
                crec = cat.recipes_by_spell.get(sp_row['id'])
                if crec and crec.get('slug') in leveling.PROF_BY_SLUG:
                    pn = leveling.PROF_BY_SLUG[crec['slug']][1]
            return pn

        with closing(self._conn()) as con:
            if kind == 'item':
                iid = int(entity_id)
                r = con.execute('SELECT * FROM items WHERE id=?', (iid,)).fetchone()
                if not r:
                    raise KeyError(f'item {iid}')
                base = self._item_summary(r, book)
                ah = book.get(iid) if book else None
                base.update(dict(
                    maxStack=r['max_stack'], delayMs=r['delay_ms'],
                    description=r['description'], startQuestId=r['start_quest_id'],
                    teachesSpellId=r['teaches_spell_id'],
                    effects=json.loads(r['effects_json'] or '[]'),
                    ahMedian=ah['median'] if ah else None,
                    ahLots=ah['lots'] if ah else 0,
                ))
                # Dungeon boss loot
                dng_loot = [dict(x) for x in con.execute(
                    """SELECT dl.dungeon_id AS dungeonId, d.name AS dungeonName, d.is_raid AS isRaid,
                              dl.boss_name AS boss, dl.boss_en AS bossEn, dl.note
                       FROM item_dungeon_loot dl LEFT JOIN dungeons d ON d.id=dl.dungeon_id
                       WHERE dl.item_id=?""", (iid,)
                )]
                # NPC drops
                drops = [dict(
                    id=x['id'], name=x['name'], subname=x['subname'],
                    minLv=x['min_lv'], maxLv=x['max_lv'], rank=x['rank'],
                    rankName=NPC_RANKS.get(x['rank'], '普通'), zone=x['zone_name'],
                    rate=x['rate'],
                ) for x in con.execute(
                    """SELECT n.*, d.rate FROM item_drops d JOIN npcs n ON n.id=d.npc_id
                       WHERE d.item_id=? ORDER BY d.rate DESC, n.rank DESC, n.max_lv DESC LIMIT 50""", (iid,)
                )]
                # Object drops
                obj_drops = [dict(id=x['id'], name=x['name'], zone=x['zone_name'], rate=x['rate'])
                             for x in con.execute(
                                 """SELECT o.*, d.rate FROM item_obj_drops d JOIN objects o ON o.id=d.object_id
                                    WHERE d.item_id=? ORDER BY d.rate DESC, o.id ASC LIMIT 30""", (iid,)
                             )]
                # Containers
                containers = [dict(id=x['id'], name=x['name'], icon=x['icon_id'], quality=x['quality'])
                              for x in con.execute(
                                  """SELECT i.id, i.name, i.icon_id, i.quality FROM item_containers c
                                     JOIN items i ON i.id=c.container_id WHERE c.item_id=? LIMIT 20""", (iid,)
                              )]
                # Vendors
                item_merchants = [dict(
                    id=x['id'], name=x['name'], subname=x['subname'], zone=x['zone_name'],
                    friendly=x['friendly'], price=x['price_copper'], maxStock=x['max_stock'],
                    rep=x['rep_req'], currency=x['currency_text'],
                ) for x in con.execute(
                    """SELECT n.*, v.price_copper, v.max_stock, v.rep_req, v.currency_text
                       FROM item_vendors v JOIN npcs n ON n.id=v.npc_id
                       WHERE v.item_id=? ORDER BY v.price_copper ASC, n.id ASC LIMIT 40""", (iid,)
                )]
                # Quests rewarding this item
                reward_quests = [dict(
                    id=x['id'], name=x['name'], lv=x['quest_lv'], zone=x['zone_name'],
                    faction=x['faction'], chainLen=x['chain_len'], isChoice=bool(x['is_choice']),
                ) for x in con.execute(
                    """SELECT q.*, qr.is_choice FROM quest_rewards qr JOIN quests q ON q.id=qr.quest_id
                       WHERE qr.item_id=? ORDER BY q.quest_lv ASC LIMIT 30""", (iid,)
                )]
                # Quest started by this item
                start_quest = None
                if r['start_quest_id'] > 0:
                    sq = con.execute('SELECT id, name, quest_lv, zone_name, faction, chain_len FROM quests WHERE id=?',
                                     (r['start_quest_id'],)).fetchone()
                    if sq:
                        start_quest = dict(id=sq['id'], name=sq['name'], lv=sq['quest_lv'],
                                           zone=sq['zone_name'], faction=sq['faction'], chainLen=sq['chain_len'])
                # Related quests (objective/source)
                rel_quests = [dict(
                    id=x['id'], name=x['name'], lv=x['quest_lv'], zone=x['zone_name'],
                    faction=x['faction'], chainLen=x['chain_len'], role=x['role'],
                ) for x in con.execute(
                    """SELECT q.*, qi.role FROM quest_items qi JOIN quests q ON q.id=qi.quest_id
                       WHERE qi.item_id=? AND qi.role IN ('objective','source')
                       ORDER BY q.quest_lv ASC LIMIT 30""", (iid,)
                )]
                # Crafted by spells
                crafted_by = []
                for sp in con.execute('SELECT * FROM spells WHERE crafted_item_id=? AND is_recipe=1 LIMIT 12', (iid,)):
                    reags = json.loads(sp['reagents_json'] or '[]')
                    rmap = {}
                    if reags:
                        rids = [a[0] for a in reags]
                        ph = ','.join('?' for _ in rids)
                        rmap = {x['id']: dict(x) for x in con.execute(f'SELECT id, name, icon_id, quality FROM items WHERE id IN ({ph})', rids)}
                    sp_prof = _prof_name_for(sp)
                    src = leveling.recipe_source(cat, sp['id'], faction, book or {}, full=False) if (cat and cat.available) else None
                    econ = engine.craft_economics(
                        reags, iid, sp['crafted_qty_min'],
                        book, items_cat, vendors,
                        prof=sp_prof, spell=sp['id'],
                        by_out=by_out, subcraft=subcraft, fee=fee,
                    ) if reags else None
                    econ_mat_map = {m['id']: m for m in (econ['mats'] if econ else ())}
                    crafted_by.append(dict(
                        id=sp['id'], name=sp['name'], prof=sp_prof, skill=sp['skill_req'],
                        yieldMin=sp['crafted_qty_min'], learn=src, econ=econ,
                        **self._recipe_time(sp),
                        reagents=[dict(id=a[0], qty=a[1],
                                       name=rmap.get(a[0], {}).get('name', f'物品 #{a[0]}'),
                                       icon=rmap.get(a[0], {}).get('icon_id', 0),
                                       quality=rmap.get(a[0], {}).get('quality', 1),
                                       ahLow=book[a[0]]['low'] if (book and a[0] in book) else None,
                                       unitCost=econ_mat_map.get(a[0], {}).get('unitCost'),
                                       cost=econ_mat_map.get(a[0], {}).get('cost'),
                                       source=econ_mat_map.get(a[0], {}).get('source', ''),
                                       missing=bool(econ_mat_map.get(a[0], {}).get('missing')))
                                  for a in reags],
                    ))
                # Used as reagent in spells
                reagent_for = []
                for sp in con.execute(
                    """SELECT id, name, prof_name, skill_req, crafted_item_id FROM spells
                       WHERE is_recipe=1 AND (reagents_json LIKE ? OR reagents_json LIKE ?)
                       ORDER BY prof_name, skill_req LIMIT 40""",
                    (f'%[{iid},%', f'%[{iid}]%'),
                ):
                    out_it = con.execute('SELECT id, name, icon_id, quality FROM items WHERE id=?',
                                         (sp['crafted_item_id'],)).fetchone() if sp['crafted_item_id'] else None
                    reagent_for.append(dict(
                        id=sp['id'], name=sp['name'], prof=sp['prof_name'], skill=sp['skill_req'],
                        **self._recipe_time(sp),
                        output=dict(id=out_it['id'], name=out_it['name'], icon=out_it['icon_id'], quality=out_it['quality']) if out_it else None,
                    ))
                # Teaches spell (recipe scrolls / formulas / patterns / schematics)
                teaches = None
                if r['teaches_spell_id'] > 0:
                    ts = con.execute('SELECT * FROM spells WHERE id=?', (r['teaches_spell_id'],)).fetchone()
                    if ts:
                        t_reags = json.loads(ts['reagents_json'] or '[]')
                        t_rmap = {}
                        if t_reags:
                            rids = [a[0] for a in t_reags]
                            ph = ','.join('?' for _ in rids)
                            t_rmap = {x['id']: dict(x) for x in con.execute(f'SELECT id, name, icon_id, quality FROM items WHERE id IN ({ph})', rids)}
                        t_out_id = int(ts['crafted_item_id'] or 0)
                        t_crafted = None
                        if t_out_id > 0:
                            tcr = con.execute('SELECT * FROM items WHERE id=?', (t_out_id,)).fetchone()
                            if tcr:
                                t_crafted = self._item_summary(tcr, book)
                        t_prof = _prof_name_for(ts)
                        t_econ = engine.craft_economics(
                            t_reags, t_out_id, ts['crafted_qty_min'],
                            book, items_cat, vendors,
                            prof=t_prof, spell=ts['id'],
                            by_out=by_out, subcraft=subcraft, fee=fee,
                        ) if t_reags else None
                        t_emat = {m['id']: m for m in (t_econ['mats'] if t_econ else ())}
                        teaches = dict(
                            id=ts['id'], name=ts['name'], prof=t_prof,
                            skill=ts['skill_req'], craftedItem=t_out_id,
                            yieldMin=ts['crafted_qty_min'], crafted=t_crafted, econ=t_econ,
                            **(self._recipe_time(ts) if ts['is_recipe'] else {}),
                            reagents=[dict(id=a[0], qty=a[1],
                                           name=t_rmap.get(a[0], {}).get('name', f'物品 #{a[0]}'),
                                           icon=t_rmap.get(a[0], {}).get('icon_id', 0),
                                           quality=t_rmap.get(a[0], {}).get('quality', 1),
                                           ahLow=book[a[0]]['low'] if (book and a[0] in book) else None,
                                           unitCost=t_emat.get(a[0], {}).get('unitCost'),
                                           cost=t_emat.get(a[0], {}).get('cost'),
                                           source=t_emat.get(a[0], {}).get('source', ''),
                                           missing=bool(t_emat.get(a[0], {}).get('missing')))
                                      for a in t_reags],
                        )
                # Best crafting economics summary for right-hand sidebar
                craft_summary = None
                cand_econs = [sp for sp in crafted_by if sp.get('econ')]
                if cand_econs:
                    best_sp = max(
                        cand_econs,
                        key=lambda s: (
                            1 if s['econ']['costComplete'] else 0,
                            s['econ']['profit'] if s['econ']['profit'] is not None else -10**12,
                            -(s['econ']['cost'] if s['econ']['cost'] is not None else 10**12),
                        ),
                    )
                    craft_summary = dict(
                        mode='crafted', spellId=best_sp['id'], spellName=best_sp['name'],
                        prof=best_sp['prof'], skill=best_sp['skill'],
                        hasMarket=bool(book), **best_sp['econ'],
                    )
                elif teaches and teaches.get('econ'):
                    craft_summary = dict(
                        mode='recipe', spellId=teaches['id'], spellName=teaches['name'],
                        prof=teaches['prof'], skill=teaches['skill'],
                        outputName=(teaches['crafted']['name'] if teaches.get('crafted') else ''),
                        outputId=(teaches['crafted']['id'] if teaches.get('crafted') else 0),
                        hasMarket=bool(book), **teaches['econ'],
                    )
                # Item set
                item_set = None
                if r['set_id'] > 0:
                    st = con.execute('SELECT * FROM item_sets WHERE id=?', (r['set_id'],)).fetchone()
                    if st:
                        siids = json.loads(st['item_ids_json'] or '[]')
                        sitems = []
                        if siids:
                            ph = ','.join('?' for _ in siids)
                            imap = {x['id']: self._item_summary(x, book) for x in con.execute(f'SELECT * FROM items WHERE id IN ({ph})', siids)}
                            sitems = [imap[i] for i in siids if i in imap]
                        item_set = dict(id=st['id'], name=st['name'], category=st['category'],
                                        bonuses=json.loads(st['bonuses_json'] or '[]'), items=sitems)
                return dict(type='item', item=base, dungeonLoot=dng_loot, drops=drops,
                            exchanges=self._exchange_items(con, self._token_rewards.get(iid)),
                            exchangeTokens=self._exchange_items(con, self._reward_tokens.get(iid)),
                            objectDrops=obj_drops, containers=containers, vendors=item_merchants,
                            rewardQuests=reward_quests, startQuest=start_quest,
                            relatedQuests=rel_quests, craftedBy=crafted_by,
                            reagentFor=reagent_for, teaches=teaches,
                            craftSummary=craft_summary, itemSet=item_set)

            if kind == 'quest':
                qid = int(entity_id)
                r = con.execute('SELECT * FROM quests WHERE id=?', (qid,)).fetchone()
                if not r:
                    raise KeyError(f'quest {qid}')
                started_raw = json.loads(r['started_by_json'] or '{}')
                finished_raw = json.loads(r['finished_by_json'] or '{}')

                def resolve_entities(ids, table):
                    if not ids:
                        return []
                    ph = ','.join('?' for _ in ids)
                    rows = {x['id']: x for x in con.execute(f'SELECT * FROM {table} WHERE id IN ({ph})', ids)}
                    out = []
                    for eid in ids:
                        x = rows.get(eid)
                        if not x:
                            continue
                        point = next((s for s in atlas.spawns(con, x) if s['coords'] and not s.get('entrance')), None)
                        entry = dict(id=eid, name=x['name'], zone=point['zone'] if point else x['zone_name'],
                                     coord=', '.join(map(str, point['coords'][0])) if point else '')
                        if table == 'npcs':
                            entry.update(friendly=x['friendly'], rank=NPC_RANKS.get(x['rank'], ''))
                        out.append(entry)
                    return out

                def resolve_items(ids):
                    if not ids:
                        return []
                    ph = ','.join('?' for _ in ids)
                    m = {x['id']: self._item_summary(x, book) for x in con.execute(f'SELECT * FROM items WHERE id IN ({ph})', ids)}
                    return [m[i] for i in ids if i in m]

                # Resolve objectives
                objs = []
                raw_objectives = json.loads(r['objectives_json'] or '[]')
                for o in raw_objectives:
                    ok, oid, txt = o.get('kind'), o.get('id'), o.get('text', '')
                    if ok == 'npc':
                        nr = con.execute('SELECT name, zone_name FROM npcs WHERE id=?', (oid,)).fetchone()
                        objs.append(dict(kind='npc', id=oid, name=nr['name'] if nr else f'NPC #{oid}',
                                         zone=nr['zone_name'] if nr else '', text=txt))
                    elif ok == 'object':
                        orr = con.execute('SELECT name, zone_name FROM objects WHERE id=?', (oid,)).fetchone()
                        objs.append(dict(kind='object', id=oid, name=orr['name'] if orr else f'物件 #{oid}',
                                         zone=orr['zone_name'] if orr else '', text=txt))
                    elif ok == 'item':
                        ir = con.execute('SELECT * FROM items WHERE id=?', (oid,)).fetchone()
                        objs.append(dict(kind='item', id=oid, name=ir['name'] if ir else f'物品 #{oid}',
                                         icon=ir['icon_id'] if ir else 0, quality=ir['quality'] if ir else 1, text=txt))

                # Rewards
                rew_fixed, rew_choice = [], []
                for rw in con.execute(
                    """SELECT i.*, qr.is_choice FROM quest_rewards qr JOIN items i ON i.id=qr.item_id
                       WHERE qr.quest_id=? ORDER BY qr.is_choice ASC, i.quality DESC, i.ilvl DESC""", (qid,)
                ):
                    item_s = self._item_summary(rw, book)
                    if rw['is_choice']:
                        rew_choice.append(item_s)
                    else:
                        rew_fixed.append(item_s)

                # Rep rewards
                rep_rews = []
                for fid, val in json.loads(r['rep_reward_json'] or '[]'):
                    fr = con.execute('SELECT name FROM factions WHERE id=?', (fid,)).fetchone()
                    rep_rews.append(dict(id=fid, name=fr['name'] if fr else f'声望 #{fid}', value=val))

                # Exclusive / related quests
                excl_ids = json.loads(r['exclusive_to_json'] or '[]')
                excl_qs = []
                if excl_ids:
                    ph = ','.join('?' for _ in excl_ids)
                    excl_qs = [dict(id=x['id'], name=x['name'], lv=x['quest_lv'])
                               for x in con.execute(f'SELECT id, name, quest_lv FROM quests WHERE id IN ({ph})', excl_ids)]

                chain = self._build_quest_chain(con, r['chain_root_id'], qid) if r['chain_len'] >= 2 else []
                src_item = next(iter(resolve_items([r['source_item_id']])), None) if r['source_item_id'] > 0 else None
                dng = None
                if r['dungeon_id']:
                    dr = con.execute('SELECT id, name, level_min, level_max FROM dungeons WHERE id=?', (r['dungeon_id'],)).fetchone()
                    if dr:
                        dng = dict(id=dr['id'], name=dr['name'], levelMin=dr['level_min'], levelMax=dr['level_max'])

                req_sk = json.loads(r['req_skill_json'] or '[]')
                req_skill_text = f"{market.PROFESSIONS.get(req_sk[0], f'技能#{req_sk[0]}')} ({req_sk[1]})" if len(req_sk) >= 2 and req_sk[0] else ''

                return dict(
                    type='quest',
                    quest=dict(
                        id=qid, name=r['name'], nameEn=r['name_en'],
                        lv=r['quest_lv'], reqLv=r['req_lv'], zone=r['zone_name'],
                        faction=r['faction'], classes=_decode_classes(r['req_classes']),
                        xp=r['xp'], money=r['money_copper'],
                        repeatable=bool(r['special_flags'] & 1),
                        sharable=bool(r['quest_flags'] & 8),
                        raid=bool(r['quest_flags'] & 64),
                        epic=bool(r['quest_flags'] & 32),
                        chainLen=r['chain_len'], chainRoot=r['chain_root_id'],
                        objectivesText=json.loads(r['objectives_text_json'] or '[]'),
                        note=r['note'], reqSkill=req_skill_text, dungeon=dng,
                    ),
                    startedBy=dict(
                        npcs=resolve_entities(started_raw.get('npcs', []), 'npcs'),
                        objects=resolve_entities(started_raw.get('objects', []), 'objects'),
                        items=resolve_items(started_raw.get('items', [])),
                    ),
                    finishedBy=dict(
                        npcs=resolve_entities(finished_raw.get('npcs', []), 'npcs'),
                        objects=resolve_entities(finished_raw.get('objects', []), 'objects'),
                    ),
                    sourceItem=src_item,
                    objectives=objs,
                    locations=atlas.quest_locations(con, r, raw_objectives),
                    rewardsFixed=rew_fixed,
                    rewardsChoice=rew_choice,
                    repRewards=rep_rews,
                    exclusiveTo=excl_qs,
                    chain=chain,
                )

            if kind == 'npc':
                nid = int(entity_id)
                r = con.execute('SELECT * FROM npcs WHERE id=?', (nid,)).fetchone()
                if not r:
                    raise KeyError(f'npc {nid}')
                spawns = atlas.spawns(con, r)
                drops = [dict(**self._item_summary(x, book), rate=x['rate']) for x in con.execute(
                    """SELECT i.*, d.rate FROM item_drops d JOIN items i ON i.id=d.item_id
                       WHERE d.npc_id=? ORDER BY i.quality DESC, d.rate DESC, i.ilvl DESC LIMIT 80""", (nid,)
                )]
                sells = [dict(**self._item_summary(x, book), vendorPrice=x['price_copper'],
                              maxStock=x['max_stock'], rep=x['rep_req'], currency=x['currency_text'])
                         for x in con.execute(
                             """SELECT i.*, v.price_copper, v.max_stock, v.rep_req, v.currency_text
                                FROM item_vendors v JOIN items i ON i.id=v.item_id
                                WHERE v.npc_id=? ORDER BY i.class_id ASC, i.quality DESC, i.name ASC LIMIT 120""", (nid,)
                         )]
                q_start = [dict(id=x['id'], name=x['name'], lv=x['quest_lv'], faction=x['faction'],
                                zone=x['zone_name'], chainLen=x['chain_len'])
                           for x in con.execute(
                               """SELECT q.* FROM quest_npcs qn JOIN quests q ON q.id=qn.quest_id
                                  WHERE qn.npc_id=? AND qn.role='start' ORDER BY q.quest_lv ASC LIMIT 60""", (nid,)
                           )]
                q_end = [dict(id=x['id'], name=x['name'], lv=x['quest_lv'], faction=x['faction'],
                              zone=x['zone_name'], chainLen=x['chain_len'])
                         for x in con.execute(
                             """SELECT q.* FROM quest_npcs qn JOIN quests q ON q.id=qn.quest_id
                                WHERE qn.npc_id=? AND qn.role='end' ORDER BY q.quest_lv ASC LIMIT 60""", (nid,)
                         )]
                q_obj = [dict(id=x['id'], name=x['name'], lv=x['quest_lv'], faction=x['faction'],
                              zone=x['zone_name'], chainLen=x['chain_len'])
                         for x in con.execute(
                             """SELECT q.* FROM quest_npcs qn JOIN quests q ON q.id=qn.quest_id
                                WHERE qn.npc_id=? AND qn.role='objective' ORDER BY q.quest_lv ASC LIMIT 40""", (nid,)
                         )]
                return dict(
                    type='npc',
                    npc=dict(id=nid, name=r['name'], nameEn=r['name_en'], subname=r['subname'],
                             minLv=r['min_lv'], maxLv=r['max_lv'], rank=r['rank'],
                             rankName=NPC_RANKS.get(r['rank'], '普通'), zone=r['zone_name'], zoneId=r['zone_id'],
                             friendly=r['friendly']),
                    spawns=spawns, drops=drops, sells=sells,
                    questStarts=q_start, questEnds=q_end, questObjectives=q_obj,
                )

            if kind == 'object':
                oid = int(entity_id)
                r = con.execute('SELECT * FROM objects WHERE id=?', (oid,)).fetchone()
                if not r:
                    raise KeyError(f'object {oid}')
                spawns = atlas.spawns(con, r)
                drops = [self._item_summary(x, book) for x in con.execute(
                    """SELECT i.* FROM item_obj_drops d JOIN items i ON i.id=d.item_id
                       WHERE d.object_id=? ORDER BY i.quality DESC, i.ilvl DESC LIMIT 60""", (oid,)
                )]
                q_links = defaultdict(list)
                for x in con.execute(
                    """SELECT q.*, qo.role FROM quest_objects qo JOIN quests q ON q.id=qo.quest_id
                       WHERE qo.object_id=? ORDER BY q.quest_lv ASC LIMIT 60""", (oid,)
                ):
                    q_links[x['role']].append(dict(id=x['id'], name=x['name'], lv=x['quest_lv'],
                                                   faction=x['faction'], zone=x['zone_name'], chainLen=x['chain_len']))
                return dict(
                    type='object',
                    object=dict(id=oid, name=r['name'], nameEn=r['name_en'], zone=r['zone_name']),
                    spawns=spawns, drops=drops,
                    questStarts=q_links['start'], questEnds=q_links['end'],
                    questObjectives=q_links['objective'],
                )

            if kind == 'spell':
                sid = int(entity_id)
                r = con.execute('SELECT * FROM spells WHERE id=?', (sid,)).fetchone()
                if not r:
                    raise KeyError(f'spell {sid}')
                reags_raw = json.loads(r['reagents_json'] or '[]')
                sp_prof = _prof_name_for(r)
                # Some enchant spells have reagents but no crafted item or profession entry.
                price_reagents = r['is_recipe'] or (r['name'].startswith('附魔') and ' - ' in r['name'])
                craft_econ = engine.craft_economics(
                    reags_raw, r['crafted_item_id'], r['crafted_qty_min'],
                    book, items_cat, vendors,
                    prof=sp_prof, spell=sid,
                    by_out=by_out, subcraft=subcraft, fee=fee,
                ) if (price_reagents and reags_raw) else None
                if craft_econ is not None:
                    craft_econ['hasMarket'] = bool(book)
                econ_mat_map = {m['id']: m for m in (craft_econ['mats'] if craft_econ else ())}
                reags = []
                if reags_raw:
                    rids = [a[0] for a in reags_raw]
                    ph = ','.join('?' for _ in rids)
                    rmap = {x['id']: self._item_summary(x, book) for x in con.execute(f'SELECT * FROM items WHERE id IN ({ph})', rids)}
                    for iid, qty in reags_raw:
                        it = rmap.get(iid, dict(id=iid, name=f'物品 #{iid}', icon=0, quality=1, ahLow=None))
                        em = econ_mat_map.get(iid, {})
                        reags.append({
                            **it, 'qty': qty,
                            'unitCost': em.get('unitCost'),
                            'cost': em.get('cost'),
                            'source': em.get('source', ''),
                            'missing': bool(em.get('missing')),
                        })
                crafted = None
                if r['crafted_item_id'] > 0:
                    cr = con.execute('SELECT * FROM items WHERE id=?', (r['crafted_item_id'],)).fetchone()
                    if cr:
                        crafted = self._item_summary(cr, book)
                skill_src, rec_src = _spell_sources(con, r, faction, cat or self._cat, book, _trainer_directory(con))
                return dict(
                    type='spell', faction=faction, classSource=skill_src,
                    spell=dict(id=sid, name=r['name'], subtext=r['subtext'], description=r['description'],
                               prof=sp_prof, skill=r['skill_req'],
                               classTag=r['class_tag'], className=_spell_class_name(r),
                               classTab=r['class_tab'], learnLv=r['learn_lv'],
                               isRecipe=bool(r['is_recipe']), isClassSpell=bool(r['is_class_spell']),
                               **(self._recipe_time(r) if price_reagents else {}),
                               yieldMin=r['crafted_qty_min'],
                               ranks=json.loads(r['ranks_json'] or '[]')),
                    reagents=reags, crafted=crafted, recipeSource=rec_src,
                    craftEcon=craft_econ,
                )

            if kind == 'set':
                sid = int(entity_id)
                r = con.execute('SELECT * FROM item_sets WHERE id=?', (sid,)).fetchone()
                if not r:
                    raise KeyError(f'set {sid}')
                iids = json.loads(r['item_ids_json'] or '[]')
                pieces = []
                if iids:
                    ph = ','.join('?' for _ in iids)
                    imap = {x['id']: self._item_summary(x, book) for x in con.execute(f'SELECT * FROM items WHERE id IN ({ph})', iids)}
                    pieces = [imap[i] for i in iids if i in imap]
                t05_link = t05.set_link_summary(con, sid, self._item_summary, book=book, vendors=vendors)
                return dict(
                    type='set',
                    set=dict(id=sid, name=r['name'], category=r['category'],
                             classTag=r['class_tag'], className=CLASS_ZH.get(r['class_tag'], ''),
                             role=r['role'], spec=r['spec'], armor=r['armor'],
                             sourceNote=r['source_note'],
                             bonuses=json.loads(r['bonuses_json'] or '[]')),
                    items=pieces,
                    t05Link=t05_link,
                )

            if kind == 'dungeon':
                did = str(entity_id)
                r = con.execute('SELECT * FROM dungeons WHERE id=?', (did,)).fetchone()
                if not r:
                    raise KeyError(f'dungeon {did}')
                bosses_raw = json.loads(r['bosses_json'] or '[]')
                drop_ids = {i for b in bosses_raw for i in b.get('items', [])}
                if dungeon_matches is not None:
                    drop_ids.intersection_update(dungeon_matches)
                rewards = {i for k in drop_ids for i in (dungeon_matches or {}).get(k, {}).get('rewardIds', [])}
                all_iids = list(drop_ids | rewards)
                imap = {}
                if all_iids:
                    ph = ','.join('?' for _ in all_iids)
                    imap = {x['id']: self._item_summary(x, book) for x in con.execute(f'SELECT * FROM items WHERE id IN ({ph})', all_iids)}
                if dungeon_matches is not None:
                    for iid in drop_ids & imap.keys():
                        match = dungeon_matches[iid]
                        imap[iid]['match'] = match
                        if match.get('rewardIds'):
                            imap[iid]['exchanges'] = [
                                dict(id=i, name=imap[i]['name'], quality=imap[i]['quality'], icon=imap[i]['icon'],
                                     match=dungeon_matches[i]) for i in match['rewardIds'] if i in imap
                            ]
                bosses = []
                for b in bosses_raw:
                    loots = [imap[i] for i in dict.fromkeys(b.get('items', [])) if i in drop_ids and i in imap]
                    if dungeon_matches is not None and not loots:
                        continue
                    loots.sort(key=lambda x: (x.get('match', {}).get('rank') or float('inf'),
                                              -x['quality'], -x['ilvl'], x['id']))
                    bosses.append(dict(name=b['name'], nameEn=b.get('nameEn', ''), note=b.get('note', ''), items=loots))
                qids = json.loads(r['quests_json'] or '[]')
                quests = []
                if qids:
                    ph = ','.join('?' for _ in qids)
                    qmap = {x['id']: x for x in con.execute(f'SELECT * FROM quests WHERE id IN ({ph})', qids)}
                    rew_by_q = defaultdict(list)
                    for rw in con.execute(
                        f"""SELECT qr.quest_id, i.id, i.name, i.icon_id, i.quality
                            FROM quest_rewards qr JOIN items i ON i.id=qr.item_id
                            WHERE qr.quest_id IN ({ph}) ORDER BY i.quality DESC, i.ilvl DESC""", qids
                    ):
                        rew_by_q[rw['quest_id']].append(dict(id=rw['id'], name=rw['name'], icon=rw['icon_id'], quality=rw['quality']))
                    for qid in qids:
                        qr = qmap.get(qid)
                        if qr:
                            quests.append(dict(
                                id=qid, name=qr['name'], lv=qr['quest_lv'], reqLv=qr['req_lv'],
                                faction=qr['faction'], xp=qr['xp'], chainLen=qr['chain_len'],
                                note=qr['note'], rewards=rew_by_q.get(qid, [])[:6],
                            ))
                return dict(
                    type='dungeon',
                    dungeon=dict(id=did, name=r['name'], nameEn=r['name_en'],
                                 levelMin=r['level_min'], levelMax=r['level_max'],
                                 isRaid=bool(r['is_raid']), isNew=bool(r['is_new']),
                                 zone=r['zone'], bossCount=r['boss_count'], dropCount=r['drop_count']),
                    bosses=bosses, quests=quests, matchCount=len(drop_ids & imap.keys()) if dungeon_matches is not None else None,
                )

            if kind == 'faction':
                fid = int(entity_id)
                r = con.execute('SELECT * FROM factions WHERE id=?', (fid,)).fetchone()
                if not r:
                    raise KeyError(f'faction {fid}')
                rews_raw = json.loads(r['rewards_json'] or '{}')
                all_iids = list({i for v in rews_raw.values() if isinstance(v, list) for i in v})
                imap = {}
                if all_iids:
                    ph = ','.join('?' for _ in all_iids)
                    imap = {x['id']: self._item_summary(x, book) for x in con.execute(f'SELECT * FROM items WHERE id IN ({ph})', all_iids)}
                tiers = []
                for k in ('neutral', 'friendly', 'honored', 'revered', 'exalted'):
                    if k in rews_raw and rews_raw[k]:
                        its = [imap[i] for i in rews_raw[k] if i in imap]
                        its.sort(key=lambda x: (-x['quality'], -x['ilvl'], x['id']))
                        tiers.append(dict(key=k, label=STANDING_LABELS[k], items=its))
                # Quests granting reputation with this faction
                rep_qs = [dict(id=x['id'], name=x['name'], lv=x['quest_lv'], zone=x['zone_name'],
                               faction=x['faction'], chainLen=x['chain_len'])
                          for x in con.execute(
                              """SELECT * FROM quests WHERE has_rep_reward=1 AND (rep_reward_json LIKE ? OR rep_reward_json LIKE ?)
                                 ORDER BY quest_lv ASC LIMIT 40""",
                              (f'%[{fid},%', f'%[{fid}]%'),
                          )]
                return dict(
                    type='faction',
                    faction=dict(id=fid, name=r['name'], side=r['side'], grp=r['grp'],
                                 grpLabel=FACTION_GROUPS.get(r['grp'], '阵营'),
                                 desc=r['description']),
                    tiers=tiers,
                    npcs=json.loads(r['npcs_json'] or '[]'),
                    specialQuests=json.loads(r['quests_json'] or '[]'),
                    repQuests=rep_qs,
                )

        raise ValueError(f'未知实体类型: {kind}')

    def item_extra_for_tooltip(self, item_id: int) -> dict | None:
        """Fast lookup used to enrich WoW tooltips for any database item (including hotfixed gear)."""
        if not self.path.is_file():
            return None
        try:
            with closing(self._conn()) as con:
                r = con.execute('SELECT * FROM items WHERE id=?', (item_id,)).fetchone()
                if not r:
                    return None
                stats = self._fmt_stats(r)
                effects = json.loads(r['effects_json'] or '[]')
                set_name = ''
                set_bonuses = []
                if r['set_id'] > 0:
                    st = con.execute('SELECT name, bonuses_json FROM item_sets WHERE id=?', (r['set_id'],)).fetchone()
                    if st:
                        set_name = st['name']
                        set_bonuses = json.loads(st['bonuses_json'] or '[]')
                # Fallback craft metadata for items/scrolls present in encyclopedia but absent from leveling catalog
                craft_fb = None
                sp_row = None
                if r['teaches_spell_id'] > 0:
                    sp_row = con.execute('SELECT * FROM spells WHERE id=? AND is_recipe=1', (r['teaches_spell_id'],)).fetchone()
                elif r['has_craft']:
                    sp_row = con.execute('SELECT * FROM spells WHERE crafted_item_id=? AND is_recipe=1 LIMIT 1', (item_id,)).fetchone()
                if sp_row:
                    reags_raw = json.loads(sp_row['reagents_json'] or '[]')
                    if reags_raw:
                        rids = [a[0] for a in reags_raw]
                        ph = ','.join('?' for _ in rids)
                        rmap = {x['id']: x['name'] for x in con.execute(f'SELECT id, name FROM items WHERE id IN ({ph})', rids)}
                        craft_fb = dict(
                            spell=sp_row['id'], prof=sp_row['prof_name'], skill=sp_row['skill_req'],
                            **self._recipe_time(sp_row),
                            yieldMin=max(1, int(sp_row['crafted_qty_min'] or 1)), cd=0,
                            mats=[dict(id=a[0], name=rmap.get(a[0], f'物品 #{a[0]}'), qty=a[1]) for a in reags_raw],
                        )
                        if r['teaches_spell_id'] > 0 and sp_row['crafted_item_id'] > 0:
                            out_r = con.execute('SELECT id, name, quality FROM items WHERE id=?', (sp_row['crafted_item_id'],)).fetchone()
                            if out_r:
                                craft_fb['outputId'] = out_r['id']
                                craft_fb['outputName'] = out_r['name']
                                craft_fb['outputQuality'] = out_r['quality']
                cls_id = r['class_id']
                sub_id = r['subclass_id']
                return dict(
                    name=r['name'],
                    quality=r['quality'],
                    itemLevel=r['ilvl'],
                    reqLevel=r['req_lv'],
                    category=market.CLASSES.get(cls_id, '其它'),
                    subclass=market.SUBCLASSES.get((cls_id, sub_id), ''),
                    slot=market.INVENTORY_TYPES.get(r['inv_type'], ''),
                    bonding=market.BONDINGS.get(r['bonding'], ''),
                    speed=round(r['delay_ms'] / 1000.0, 2) if r['delay_ms'] > 0 else 0,
                    sell=r['sell_copper'],
                    maxStack=r['max_stack'],
                    desc=r['description'],
                    icon=r['icon_id'],
                    stats=stats,
                    armor=r['armor'],
                    dmgMin=r['dmg_min'],
                    dmgMax=r['dmg_max'],
                    dps=r['dps'],
                    effects=effects,
                    gearSrc=r['gear_src'], exchangeCost=r['exchange_cost'],
                    setName=set_name,
                    setBonuses=set_bonuses,
                    startQuestId=r['start_quest_id'],
                    craft=craft_fb,
                )
        except Exception:
            return None

    def t05_guide(self, book: dict | None = None, vendors: dict | None = None, faction: str = 'H') -> dict:
        """Return full 9-class T0.5 acquisition guide with live market pricing."""
        with closing(self._conn()) as con:
            return t05.build_guide(con, self._item_summary, book=book, vendors=vendors, faction=faction)


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='Build local WoW Infinite encyclopedia SQLite index')
    ap.add_argument('--rebuild', action='store_true')
    ns = ap.parse_args()
    if ns.rebuild or not ENCYC_DB.is_file():
        p = build_index(ENCYC_DB)
        enc = Encyclopedia(p)
        ov = enc.overview()
        print('Built:', p, f'({p.stat().st_size / 1024 / 1024:.2f} MB)')
        print('Counts:', ov['counts'])
    else:
        enc = Encyclopedia(ENCYC_DB)
        print('Existing:', ENCYC_DB, enc.overview()['counts'])
