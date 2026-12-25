"""Character snapshot codec (GVCHAR1), asset valuation, live cooldown tracker,
and personalized gold-making & gear-upgrade advisor for WoW Infinite (1.60.1).
"""
from __future__ import annotations

import base64
from collections import defaultdict
import json
from math import ceil
import re
import time
from typing import Any

import engine
import enchants
import halls
import leveling
import market
import wow3d
from item_prices import no_vendor_ids, sell_price

GVCHAR_PREFIX = 'GVCHAR1.'
WOW_GETTIME_WRAP_SEC = 4294967  # round(2**32 / 1000) = 4294967.296s (~49.71 days)
MAX_TRADE_CD_SEC = 86400 * 14   # No Classic / Infinite trade skill cooldown exceeds 14 days

RACE_TOKEN_MAP = {
    'human': 'human',
    'orc': 'orc',
    'nightelf': 'nightelf',
    'scourge': 'undead',
    'undead': 'undead',
    'dwarf': 'dwarf',
    'tauren': 'tauren',
    'troll': 'troll',
    'gnome': 'gnome',
}
RACE_ZH = {
    'human': '人类', 'orc': '兽人', 'nightelf': '暗夜精灵', 'undead': '亡灵',
    'dwarf': '矮人', 'tauren': '牛头人', 'troll': '巨魔', 'gnome': '侏儒',
}
FACTION_ZH = {'Alliance': '联盟', 'Horde': '部落', 'Neutral': '中立'}

PROF_KEY_TO_ZH = {
    'alchemy': '炼金术', 'blacksmithing': '锻造', 'enchanting': '附魔',
    'engineering': '工程学', 'herbalism': '草药学', 'leatherworking': '制皮',
    'mining': '采矿', 'skinning': '剥皮', 'tailoring': '裁缝',
    'cooking': '烹饪', 'firstaid': '急救', 'first-aid': '急救',
    'fishing': '钓鱼', 'poisons': '毒药',
}
PROF_ZH_TO_KEY = {v: k for k, v in PROF_KEY_TO_ZH.items() if k != 'first-aid'}
PROF_KEY_TO_LEVEL_SLUG = {
    'alchemy': 'alchemy', 'blacksmithing': 'blacksmithing', 'enchanting': 'enchanting',
    'engineering': 'engineering', 'herbalism': 'herbalism', 'leatherworking': 'leatherworking',
    'mining': 'mining', 'skinning': 'skinning', 'tailoring': 'tailoring',
    'cooking': 'cooking', 'firstaid': 'first-aid', 'first-aid': 'first-aid',
    'fishing': 'fishing', 'poisons': 'poisons',
}
PRIMARY_PROFS = frozenset({
    'alchemy', 'blacksmithing', 'enchanting', 'engineering',
    'herbalism', 'leatherworking', 'mining', 'skinning', 'tailoring',
})
REACTION_ZH = {1: '仇恨', 2: '敌对', 3: '冷淡', 4: '中立', 5: '友善', 6: '尊敬', 7: '崇敬', 8: '崇拜'}
POWER_TYPE_ZH = {0: '法力值', 1: '怒气', 2: '集中值', 3: '能量'}

ALL_GEAR_SLOTS = [
    'head', 'neck', 'shoulder', 'back', 'chest', 'shirt', 'tabard', 'wrist',
    'hands', 'waist', 'legs', 'feet', 'finger1', 'finger2', 'trinket1', 'trinket2',
    'main', 'off', 'ranged',
]
SLOT_LABELS_FULL = {
    **halls.SLOT_LABELS,
    'shirt': '衬衣',
    'tabard': '战袍',
}

# Verified Infinite 1.60.1 Cooldown Recipes & Items
# (id, kind, profKey, name, durSec, cdGroup, minSkill, outputId, mats[(iid, qty)])
TRACKED_CDS: list[dict[str, Any]] = [
    dict(id=18560,   k='s', prof='tailoring',      n='月布',          dur=342000, group='mooncloth',   minSk=250, out=14342,  mats=[(14256, 2)]),
    dict(id=17187,   k='s', prof='alchemy',        n='转化：奥金',    dur=169200, group='cat_169200s', minSk=275, out=12360,  mats=[(12359, 1), (12363, 1)]),
    dict(id=1317279, k='s', prof='alchemy',        n='转化：军团石',  dur=169200, group='cat_169200s', minSk=300, out=251290, mats=[(248819, 1), (251291, 1)]),
    dict(id=17559,   k='s', prof='alchemy',        n='转化：点气成火', dur=82800,  group='cat_82800s',  minSk=275, out=7078,   mats=[(7082, 1)]),
    dict(id=17560,   k='s', prof='alchemy',        n='转化：点火成土', dur=82800,  group='cat_82800s',  minSk=275, out=7076,   mats=[(7078, 1)]),
    dict(id=17561,   k='s', prof='alchemy',        n='转化：转土成水', dur=82800,  group='cat_82800s',  minSk=275, out=7080,   mats=[(7076, 1)]),
    dict(id=17562,   k='s', prof='alchemy',        n='转化：点水成气', dur=82800,  group='cat_82800s',  minSk=275, out=7082,   mats=[(7080, 1)]),
    dict(id=17563,   k='s', prof='alchemy',        n='转化：死灵化水', dur=82800,  group='cat_82800s',  minSk=275, out=7080,   mats=[(12808, 1)]),
    dict(id=17564,   k='s', prof='alchemy',        n='转化：水转死灵', dur=82800,  group='cat_82800s',  minSk=275, out=12808,  mats=[(7080, 1)]),
    dict(id=17565,   k='s', prof='alchemy',        n='转化：生命归土', dur=82800,  group='cat_82800s',  minSk=275, out=7076,   mats=[(12803, 1)]),
    dict(id=17566,   k='s', prof='alchemy',        n='转化：土转生命', dur=82800,  group='cat_82800s',  minSk=275, out=12803,  mats=[(7076, 1)]),
    dict(id=11479,   k='s', prof='alchemy',        n='点铁成金',      dur=3600,   group='trans_metal', minSk=225, out=3577,   mats=[(3575, 1)]),
    dict(id=11480,   k='s', prof='alchemy',        n='转化秘银',      dur=3600,   group='trans_metal', minSk=225, out=6037,   mats=[(3860, 1)]),
    dict(id=25146,   k='s', prof='alchemy',        n='转化：元素火焰', dur=600,    group='cat_600s',    minSk=300, out=7068,   mats=[(7077, 1)]),
    dict(id=15846,   k='i', prof='leatherworking', n='筛盐器（精炼石中盐）', dur=259200, group='salt_shaker', minSk=250, out=15409, mats=[(8150, 1)]),
    dict(id=17716,   k='i', prof='engineering',    n='雪王9000型',    dur=86400,  group='snowmaster',  minSk=190, out=17202,  mats=[]),
]
TRACKED_CD_BY_KEY = {f"{c['k']}:{c['id']}": c for c in TRACKED_CDS}

# Stat Priority & WCL Top-10 Threshold Audit (same-basis equipped gear stats)
STAT_AUDIT_META: dict[str, dict[str, Any]] = {
    'hitP':      dict(name='命中',       isPct=True,  desc='物理攻击命中几率；未命中会直接损失整次伤害，团本优先补齐'),
    'critP':     dict(name='暴击',       isPct=True,  desc='物理暴击造成双倍伤害并触发多项职业核心天赋'),
    'shitP':     dict(name='法术命中',   isPct=True,  desc='减少首领战法术抵抗，避免白读条与浪费法力'),
    'scritP':    dict(name='法术暴击',   isPct=True,  desc='提高法术暴击伤害/治疗并触发火法、奶骑等回蓝增伤天赋'),
    'spTotal':   dict(name='法术强度',   isPct=False, desc='装备自带法伤与法术强度合计（含本专精主系法伤）'),
    'healTotal': dict(name='治疗效果',   isPct=False, desc='装备自带治疗效果与通用法术强度合计，直接决定治疗量'),
    'apTotal':   dict(name='攻击强度',   isPct=False, desc='装备自带攻击强度与远程攻击强度合计'),
    'ap':        dict(name='攻击强度',   isPct=False, desc='直接提高近战与技能伤害（含野性攻强）'),
    'def':       dict(name='防御技能',   isPct=False, desc='坦克降低被首领暴击、碾压与命中的核心生存属性'),
    'armor':     dict(name='护甲',       isPct=False, desc='装备护甲总和，直接降低承受的物理伤害'),
    'str':       dict(name='力量',       isPct=False, desc='力量职业主属性，提高近战攻击强度与盾牌格挡值'),
    'agi':       dict(name='敏捷',       isPct=False, desc='提高攻击强度、物理暴击几率与躲闪几率'),
    'int':       dict(name='智力',       isPct=False, desc='提高法力上限与法术暴击几率，保障续航'),
    'spi':       dict(name='精神',       isPct=False, desc='提高战斗外与回蓝天赋下的法力恢复速度'),
    'sta':       dict(name='耐力',       isPct=False, desc='提高生命值上限，增强副本与团本容错率'),
    'mp5':       dict(name='每5秒回蓝',  isPct=False, desc='战斗中持续恢复法力，长线治疗与输出不断蓝'),
}

SPEC_STAT_PRIORITY: dict[tuple[str, str], list[str]] = {
    ('WARRIOR', 'Arms'):          ['hitP', 'critP', 'str', 'agi', 'ap', 'sta'],
    ('WARRIOR', 'Fury'):          ['hitP', 'critP', 'str', 'agi', 'ap', 'sta'],
    ('WARRIOR', 'Protection'):    ['def', 'sta', 'armor', 'hitP', 'str', 'agi', 'critP', 'ap'],
    ('PALADIN', 'Holy'):          ['healTotal', 'int', 'scritP', 'mp5', 'spi', 'sta'],
    ('PALADIN', 'Protection'):    ['def', 'sta', 'armor', 'spTotal', 'hitP', 'int', 'str', 'critP'],
    ('PALADIN', 'Retribution'):   ['hitP', 'critP', 'str', 'spTotal', 'ap', 'int', 'sta', 'mp5'],
    ('HUNTER',  'BeastMastery'):  ['hitP', 'critP', 'agi', 'apTotal', 'sta', 'int'],
    ('HUNTER',  'Marksmanship'):  ['hitP', 'critP', 'agi', 'apTotal', 'sta', 'int'],
    ('HUNTER',  'Survival'):      ['hitP', 'critP', 'agi', 'apTotal', 'sta', 'int'],
    ('ROGUE',   'Assassination'): ['hitP', 'critP', 'agi', 'ap', 'sta'],
    ('ROGUE',   'Combat'):        ['hitP', 'critP', 'agi', 'ap', 'str', 'sta'],
    ('ROGUE',   'Subtlety'):      ['hitP', 'critP', 'agi', 'ap', 'sta'],
    ('PRIEST',  'Discipline'):    ['healTotal', 'spi', 'int', 'mp5', 'scritP', 'sta'],
    ('PRIEST',  'Holy'):          ['healTotal', 'spi', 'int', 'mp5', 'scritP', 'sta'],
    ('PRIEST',  'Shadow'):        ['shitP', 'spTotal', 'scritP', 'int', 'spi', 'mp5', 'sta'],
    ('SHAMAN',  'Elemental'):     ['shitP', 'spTotal', 'scritP', 'int', 'sta', 'spi'],
    ('SHAMAN',  'Enhancement'):   ['hitP', 'critP', 'str', 'agi', 'ap', 'int', 'sta'],
    ('SHAMAN',  'Restoration'):   ['healTotal', 'int', 'mp5', 'spi', 'sta'],
    ('MAGE',    'Arcane'):        ['shitP', 'spTotal', 'scritP', 'int', 'sta', 'spi'],
    ('MAGE',    'Fire'):          ['shitP', 'spTotal', 'scritP', 'int', 'sta', 'spi'],
    ('MAGE',    'Frost'):         ['shitP', 'spTotal', 'scritP', 'int', 'sta', 'spi'],
    ('WARLOCK', 'Affliction'):    ['shitP', 'spTotal', 'scritP', 'int', 'sta', 'spi', 'mp5'],
    ('WARLOCK', 'Demonology'):    ['shitP', 'spTotal', 'scritP', 'int', 'sta', 'spi', 'mp5'],
    ('WARLOCK', 'Destruction'):   ['shitP', 'spTotal', 'scritP', 'int', 'sta', 'spi'],
    ('DRUID',   'Balance'):       ['shitP', 'spTotal', 'scritP', 'int', 'spi', 'sta'],
    ('DRUID',   'Feral'):         ['hitP', 'critP', 'agi', 'str', 'ap', 'sta', 'int'],
    ('DRUID',   'Guardian'):      ['sta', 'armor', 'def', 'agi', 'hitP', 'str', 'critP', 'ap'],
    ('DRUID',   'Restoration'):   ['healTotal', 'spi', 'int', 'mp5', 'sta'],
}

_GEAR_STAT_ID_MAP = {
    3: 'agi', 4: 'str', 5: 'int', 6: 'spi', 7: 'sta',
    12: 'def', 16: 'hitP', 17: 'hitP', 18: 'shitP',
    19: 'critP', 20: 'critP', 21: 'scritP',
    31: 'hitP', 32: 'critP',
    38: 'ap', 39: 'rap', 41: 'heal', 42: 'spdmg',
    43: 'mp5', 45: 'sp', 50: 'armor',
    84: 'sd_holy', 85: 'sd_fire', 86: 'sd_nature',
    87: 'sd_frost', 88: 'sd_shadow', 89: 'sd_arcane',
}
# Rating divisors matching Infinite 1.60.1 / StatThrData (note: 37=Expertise is NOT hit)
_GEAR_RATING_DIV = {
    12: 1.0, 16: 10.0, 17: 10.0, 18: 8.0, 19: 14.0, 20: 14.0, 21: 14.0, 31: 10.0, 32: 14.0,
}
_EFFECT_SKIP_KW = ('击中时', '被击中', '有几率', '可能', '有时', '持续', '对亡灵', '对恶魔')


def _sum_equipped_gear_stats(gear_resolved: dict[str, dict], *, caster: bool, schools: list[str]) -> dict[str, float]:
    """Sum intrinsic passive gear stats across 17 combat slots (same basis as WCL StatThrData)."""
    tot: dict[str, float] = defaultdict(float)
    for sk in halls.DISPLAY_SLOTS:
        it = gear_resolved.get(sk)
        if not it:
            continue
        tot['armor'] += float(it.get('armor') or 0)
        for st in (it.get('stats') or []):
            sid = int(st.get('id') or 0)
            key = _GEAR_STAT_ID_MAP.get(sid)
            if not key:
                continue
            val = float(st.get('val') or 0)
            if sid in _GEAR_RATING_DIV:
                val = val / _GEAR_RATING_DIV[sid]
            tot[key] += val
        passive_effs = [
            ef for ef in (it.get('effects') or [])
            if isinstance(ef, list) and len(ef) >= 2 and str(ef[0]) == '装备'
            and not any(w in str(ef[1]) for w in _EFFECT_SKIP_KW)
        ]
        if passive_effs:
            for ek, ev in halls._parse_effect_stats(passive_effs).items():
                mapped = (ek + 'P') if ek in ('hit', 'crit', 'shit', 'scrit') else ('ap' if ek == 'fap' else ek)
                tot[mapped] += float(ev)

    sd = max((tot.get(f'sd_{sch}', 0.0) for sch in schools), default=0.0)
    tot['spTotal'] = tot['sp'] + tot['spdmg'] + sd
    tot['healTotal'] = tot['heal'] + tot['sp']
    tot['apTotal'] = tot['ap'] + tot['rap']
    if caster:
        tot['shitP'] += tot['hitP']
        tot['scritP'] += tot['critP']
    return tot


def _build_stat_audit(
    cls_u: str,
    sdef: dict,
    lvl: int,
    gear_resolved: dict[str, dict],
    hd: dict,
    learned_talents: dict[str, tuple[int, int]] | None = None,
) -> dict:
    """Build spec-ordered stat priority & WCL top-10 pass/fail audit."""
    spec_id = sdef['id']
    thr_root = hd.get('statThresholds') or {}
    thr_spec = (thr_root.get('specs') or {}).get(cls_u, {}).get(spec_id) or {}
    caster = bool(thr_spec.get('caster', sdef.get('style') in ('caster', 'caster_shield') and sdef.get('role') != 'tank'))
    schools = list(thr_spec.get('schools') or [])

    cur_map = _sum_equipped_gear_stats(gear_resolved, caster=caster, schools=schools)

    # Normalize WCL thresholds into the same unified stat keys
    raw_thr = {e['k']: (float(e['avg']), float(e['lo']), float(e['hi'])) for e in (thr_spec.get('stats') or [])}
    norm_thr: dict[str, tuple[float, float, float]] = {}
    if sdef['role'] == 'heal' and ('heal' in raw_thr or 'sp' in raw_thr):
        a1, l1, h1 = raw_thr.pop('heal', (0.0, 0.0, 0.0))
        a2, l2, h2 = raw_thr.pop('sp', (0.0, 0.0, 0.0))
        norm_thr['healTotal'] = (a1 + a2, l1 + l2, h1 + h2)
    elif 'sp' in raw_thr or 'spdmg' in raw_thr:
        a1, l1, h1 = raw_thr.pop('sp', (0.0, 0.0, 0.0))
        a2, l2, h2 = raw_thr.pop('spdmg', (0.0, 0.0, 0.0))
        norm_thr['spTotal'] = (a1 + a2, l1 + l2, h1 + h2)
    if cls_u == 'HUNTER' and ('ap' in raw_thr or 'rap' in raw_thr):
        a1, l1, h1 = raw_thr.pop('ap', (0.0, 0.0, 0.0))
        a2, l2, h2 = raw_thr.pop('rap', (0.0, 0.0, 0.0))
        norm_thr['apTotal'] = (a1 + a2, l1 + l2, h1 + h2)
    for k, vals in raw_thr.items():
        if k in STAT_AUDIT_META:
            norm_thr[k] = vals

    # Filter out negligible noise stats (e.g. 0.1% crit on Resto Druid or 0.7 mp5 on Arcane Mage)
    valid_thr: dict[str, tuple[float, float, float]] = {}
    for k, (avg, lo, hi) in norm_thr.items():
        meta = STAT_AUDIT_META.get(k)
        if not meta:
            continue
        min_avg = 0.8 if meta['isPct'] else 2.0
        if avg >= min_avg:
            valid_thr[k] = (avg, lo, hi)

    priority_keys = list(SPEC_STAT_PRIORITY.get((cls_u, spec_id)) or [])
    ordered_keys: list[str] = []
    for k in priority_keys:
        if k in valid_thr or (not valid_thr and k in STAT_AUDIT_META):
            ordered_keys.append(k)
    for k in valid_thr:
        if k not in ordered_keys:
            ordered_keys.append(k)

    items: list[dict] = []
    met_cnt = close_cnt = short_cnt = core_total = core_met = 0
    for idx, k in enumerate(ordered_keys, 1):
        meta = STAT_AUDIT_META[k]
        is_pct = bool(meta['isPct'])
        raw_cur = float(cur_map.get(k, 0.0))
        cur_v = round(raw_cur, 1) if is_pct else int(round(raw_cur))
        is_core = idx <= 3
        if k in valid_thr:
            avg, lo, hi = valid_thr[k]
            tgt_v = round(avg, 1) if is_pct else int(round(avg))
            lo_v = round(lo, 1) if is_pct else int(round(lo))
            hi_v = round(hi, 1) if is_pct else int(round(hi))
            ratio = (raw_cur / avg) if avg > 0 else 1.0
            tol = 0.05 if is_pct else 0.5
            diff_v = round(cur_v - tgt_v, 1) if is_pct else int(cur_v - tgt_v)
            if ratio >= 0.98 or raw_cur >= avg - tol:
                status, status_lbl = 'met', '已达标'
                met_cnt += 1
                if is_core:
                    core_met += 1
            elif ratio >= 0.80:
                status, status_lbl = 'close', '接近达标'
                close_cnt += 1
            else:
                status, status_lbl = 'short', '未达标'
                short_cnt += 1
            if is_core:
                core_total += 1
            items.append(dict(
                key=k,
                priority=idx,
                name=meta['name'],
                desc=meta['desc'],
                isPct=is_pct,
                isCore=is_core,
                hasTarget=True,
                cur=cur_v,
                target=tgt_v,
                lo=lo_v,
                hi=hi_v,
                diff=diff_v,
                ratio=round(ratio, 3),
                pct=round(ratio * 100.0, 1),
                status=status,
                statusLabel=status_lbl,
            ))
        else:
            items.append(dict(
                key=k,
                priority=idx,
                name=meta['name'],
                desc=meta['desc'],
                isPct=is_pct,
                isCore=is_core,
                hasTarget=False,
                cur=cur_v,
                target=0,
                lo=0,
                hi=0,
                diff=0,
                ratio=0.0,
                pct=0.0,
                status='info',
                statusLabel='参考',
            ))

    total_scored = met_cnt + close_cnt + short_cnt
    if total_scored == 0:
        overall = 'info'
    elif core_met == core_total and met_cnt >= max(1, ceil(total_scored * 0.7)):
        overall = 'met'
    elif any(x['isCore'] and x['status'] == 'short' for x in items):
        overall = 'short'
    else:
        overall = 'close'

    return dict(
        available=bool(items),
        cls=cls_u,
        spec=spec_id,
        specName=sdef['name'],
        role=sdef['role'],
        isMaxLevel=lvl >= 60,
        sampleCount=int(thr_spec.get('n') or 0),
        topN=int(thr_spec.get('top') or 10),
        sourceMeta=thr_root.get('meta') or {},
        priorityText=' > '.join(x['name'] for x in items),
        totalCount=total_scored,
        metCount=met_cnt,
        closeCount=close_cnt,
        shortCount=short_cnt,
        coreTotal=core_total,
        coreMet=core_met,
        overallStatus=overall,
        items=items,
        conversions=_build_stat_conversions(cls_u, sdef, learned_talents or {}),
        note='统计口径：身上穿戴装备自带常驻属性（不含附魔、套装加成、天赋与 BUFF），对标无限服 60 级团本 WCL 同专精前 10 名平均水平',
    )


# ---------- Class & Spec Primary Stat Conversion Formulas (Infinite 1.60.1 Lv.60) ----------

_CLASS_BASE_CONV: dict[str, dict[str, list[str]]] = {
    'WARRIOR': dict(
        str=['+2 近战攻强', '+0.05 盾牌格挡值（20力=+1）'],
        agi=['+0.05% 物理暴击（20敏=1%）', '+0.05% 躲闪（20敏=1%）', '+2 护甲（不加攻强）'],
        sta=['+10 生命值'],
        int=['无战斗收益（无蓝条，仅加速武器熟练度）'],
        spi=['仅加速脱战回血（战斗中无收益）'],
    ),
    'PALADIN': dict(
        str=['+2 近战攻强', '+0.05 盾牌格挡值（20力=+1）'],
        agi=['+0.05% 物理暴击（20敏=1%）', '+0.05% 躲闪（~20敏=1%）', '+2 护甲（不加攻强）'],
        sta=['+10 生命值'],
        int=['+15 法力值', '+0.034% 法术暴击（29.5智=1%，全职业最高）'],
        spi=['非施法每2秒回蓝约 +0.20'],
    ),
    'HUNTER': dict(
        str=['+1 近战攻强（不加远程攻强）'],
        agi=['+2 远程攻强 · +1 近战攻强', '+0.019% 暴击（53敏=1%）', '+0.038% 躲闪（26.5敏=1%）· +2 护甲'],
        sta=['+10 生命值', '宠物额外继承 +2 生命值'],
        int=['+15 法力值（无基础法暴）'],
        spi=['非施法每2秒回蓝约 +0.20'],
    ),
    'ROGUE': dict(
        str=['+1 近战攻强'],
        agi=['+1 近战攻强', '+0.034% 物理暴击（29敏=1%）', '+0.069% 躲闪（14.5敏=1%）· +2 护甲'],
        sta=['+10 生命值'],
        int=['无战斗收益（能量职业无蓝条）'],
        spi=['仅加速脱战回血（战斗中无收益）'],
    ),
    'PRIEST': dict(
        str=['+1 近战攻强（法系无实战收益）'],
        agi=['+2 护甲 · 少量躲闪（法系无输出收益）'],
        sta=['+10 生命值'],
        int=['+15 法力值', '+0.017% 法术暴击（59.2智=1%）'],
        spi=['非施法每2秒回蓝约 +0.25'],
    ),
    'SHAMAN': dict(
        str=['+2 近战攻强', '+0.05 盾牌格挡值（20力=+1）'],
        agi=['+0.05% 物理暴击（20敏=1%）', '+0.05% 躲闪（20敏=1%）', '+2 护甲（不加攻强）'],
        sta=['+10 生命值'],
        int=['+15 法力值', '+0.017% 法术暴击（59.2智=1%）'],
        spi=['非施法每2秒回蓝约 +0.20'],
    ),
    'MAGE': dict(
        str=['+1 近战攻强（法系无实战收益）'],
        agi=['+2 护甲 · 少量躲闪（法系无输出收益）'],
        sta=['+10 生命值'],
        int=['+15 法力值', '+0.017% 法术暴击（59.5智=1%）'],
        spi=['非施法每2秒回蓝约 +0.25'],
    ),
    'WARLOCK': dict(
        str=['+1 近战攻强（法系无实战收益）'],
        agi=['+2 护甲 · 少量躲闪（法系无输出收益）'],
        sta=['+10 生命值（生命分流血蓝转化基础）'],
        int=['+15 法力值', '+0.0165% 法术暴击（60.6智=1%）'],
        spi=['非施法每2秒回蓝约 +0.20'],
    ),
    'DRUID': dict(
        str=['+2 近战攻强（人/熊/猫形态均生效）'],
        agi=['+0.05% 物理暴击（20敏=1%）', '+0.05% 躲闪（20敏=1%）', '+2 护甲（仅猫形态加攻强）'],
        sta=['+10 生命值'],
        int=['+15 法力值', '+0.017% 法术暴击（60智=1%）'],
        spi=['非施法每2秒回蓝约 +0.20'],
    ),
}

# Spec-specific base overrides (e.g. Druid forms, Warrior DPS vs Tank)
_SPEC_BASE_OVERRIDES: dict[tuple[str, str], dict[str, list[str]]] = {
    ('WARRIOR', 'Arms'): dict(str=['+2 近战攻强（核心主属性）']),
    ('WARRIOR', 'Fury'): dict(str=['+2 近战攻强（核心主属性）']),
    ('WARRIOR', 'Protection'): dict(
        str=['+2 近战攻强', '+0.05 盾牌格挡值（20力=+1，加成盾牌猛击）'],
        sta=['+10 生命值（坦克核心生存属性）'],
    ),
    ('DRUID', 'Feral'): dict(
        str=['+2 近战攻强（猎豹形态主力攻强）'],
        agi=['+1 近战攻强（猎豹形态专属）', '+0.05% 物理暴击（20敏=1%）', '+0.05% 躲闪（20敏=1%）· +2 护甲'],
    ),
    ('DRUID', 'Guardian'): dict(
        str=['+2 近战攻强（熊/巨熊形态仇恨攻强）'],
        agi=['+0.05% 躲闪（20敏=1%）', '+0.05% 物理暴击（20敏=1%）', '+2 护甲（熊形态不加攻强，不吃巨熊护甲倍率）'],
        sta=['+10 生命值（巨熊形态耐力+25%，折合 +12.5 血）'],
    ),
    ('DRUID', 'Balance'): dict(
        sta=['+10 生命值（枭兽形态装备护甲 +360%）'],
    ),
}

# Which primary stats are core ('primary') vs useful ('useful') per spec
_SPEC_STAT_TIERS: dict[tuple[str, str], tuple[set[str], set[str]]] = {
    ('WARRIOR', 'Arms'):          ({'str', 'agi'}, {'str', 'agi', 'sta'}),
    ('WARRIOR', 'Fury'):          ({'str', 'agi'}, {'str', 'agi', 'sta'}),
    ('WARRIOR', 'Protection'):    ({'sta', 'str', 'agi'}, {'str', 'agi', 'sta'}),
    ('PALADIN', 'Holy'):          ({'int'}, {'int', 'spi', 'sta'}),
    ('PALADIN', 'Protection'):    ({'sta', 'int'}, {'sta', 'int', 'str', 'agi', 'spi'}),
    ('PALADIN', 'Retribution'):   ({'str', 'int'}, {'str', 'int', 'agi', 'sta', 'spi'}),
    ('HUNTER',  'BeastMastery'):  ({'agi'}, {'agi', 'int', 'sta', 'spi'}),
    ('HUNTER',  'Marksmanship'):  ({'agi', 'int'}, {'agi', 'int', 'sta', 'spi'}),
    ('HUNTER',  'Survival'):      ({'agi'}, {'agi', 'str', 'int', 'sta', 'spi'}),
    ('ROGUE',   'Assassination'): ({'agi'}, {'agi', 'str', 'sta'}),
    ('ROGUE',   'Combat'):        ({'agi'}, {'agi', 'str', 'sta'}),
    ('ROGUE',   'Subtlety'):      ({'agi'}, {'agi', 'str', 'sta'}),
    ('PRIEST',  'Discipline'):    ({'int', 'spi'}, {'int', 'spi', 'sta'}),
    ('PRIEST',  'Holy'):          ({'int', 'spi'}, {'int', 'spi', 'sta'}),
    ('PRIEST',  'Shadow'):        ({'int', 'spi'}, {'int', 'spi', 'sta'}),
    ('SHAMAN',  'Elemental'):     ({'int'}, {'int', 'spi', 'sta'}),
    ('SHAMAN',  'Enhancement'):   ({'str', 'int'}, {'str', 'int', 'agi', 'sta', 'spi'}),
    ('SHAMAN',  'Restoration'):   ({'int', 'spi'}, {'int', 'spi', 'sta'}),
    ('MAGE',    'Arcane'):        ({'int'}, {'int', 'spi', 'sta'}),
    ('MAGE',    'Fire'):          ({'int'}, {'int', 'spi', 'sta'}),
    ('MAGE',    'Frost'):         ({'int'}, {'int', 'spi', 'sta'}),
    ('WARLOCK', 'Affliction'):    ({'int', 'sta'}, {'int', 'sta', 'spi'}),
    ('WARLOCK', 'Demonology'):    ({'int', 'sta'}, {'int', 'sta', 'spi'}),
    ('WARLOCK', 'Destruction'):   ({'int', 'sta'}, {'int', 'sta', 'spi'}),
    ('DRUID',   'Balance'):       ({'int'}, {'int', 'spi', 'sta'}),
    ('DRUID',   'Feral'):         ({'str', 'agi'}, {'str', 'agi', 'sta', 'int'}),
    ('DRUID',   'Guardian'):      ({'sta', 'agi', 'str'}, {'sta', 'agi', 'str', 'int'}),
    ('DRUID',   'Restoration'):   ({'int', 'spi'}, {'int', 'spi', 'sta'}),
}

# Infinite 1.60.1 spec/class talent conversion rules:
# (stat_key, talent_name, max_rank, full_desc, per_rank_scale_fmt_or_None)
# If per_rank_scale is (val_at_max, unit_fmt), displays exact current-rank value when partially learned.
_SPEC_TALENT_CONVS: dict[tuple[str, str], list[tuple[str, str, int, str, tuple[float, str] | None]]] = {
    ('PALADIN', 'Holy'): [
        ('int', '神圣智慧', 5, '智力上限 +10%', (10.0, '智力上限 +{:.0f}%')),
        ('spi', '敬畏', 2, '施法时保持 30% 精神回蓝', (30.0, '施法保持 {:.0f}% 精神回蓝')),
    ],
    ('PALADIN', 'Protection'): [
        ('str', '神圣之力', 5, '力量总值 +10%', (10.0, '力量 +{:.0f}%')),
        ('int', '神圣智慧', 5, '智力上限 +10%', (10.0, '智力上限 +{:.0f}%')),
    ],
    ('PALADIN', 'Retribution'): [
        ('str', '神圣之力', 5, '力量总值 +10%', (10.0, '力量 +{:.0f}%')),
        ('int', '光芒勇士', 5, '1 智力额外 +0.60 法术伤害', (0.60, '1 智力额外 +{:.2f} 法伤')),
    ],
    ('HUNTER', 'BeastMastery'): [
        ('spi', '野兽戒律', 2, '施法时保持 50% 精神回蓝', (50.0, '施法保持 {:.0f}% 精神回蓝')),
    ],
    ('HUNTER', 'Marksmanship'): [
        ('int', '精确瞄准', 5, '1 智力额外 +1.00 攻击强度', (1.00, '1 智力额外 +{:.2f} 攻强')),
        ('spi', '急速恢复', 2, '毒蛇钉刺期间施法保持 50%/100% 回蓝', None),
    ],
    ('HUNTER', 'Survival'): [
        ('agi', '闪电反射', 5, '敏捷总值 +15%', (15.0, '敏捷 +{:.0f}%')),
        ('spi', '游刃有余', 2, '技能暴击后施法保持 50% 回蓝', None),
    ],
    ('PRIEST', 'Discipline'): [
        ('int', '心灵之力', 5, '智力总值 +10%', (10.0, '智力 +{:.0f}%')),
        ('spi', '冥想', 3, '施法时保持 50% 精神回蓝', None),
        ('spi', '精神指引', 5, '1 精神额外 +0.25 治疗 / +0.08 法伤', (0.25, '1 精神额外 +{:.2f} 治疗')),
    ],
    ('PRIEST', 'Holy'): [
        ('int', '心灵之力', 5, '智力总值 +10%', (10.0, '智力 +{:.0f}%')),
        ('spi', '精神指引', 5, '1 精神额外 +0.25 治疗 / +0.08 法伤', (0.25, '1 精神额外 +{:.2f} 治疗')),
        ('spi', '冥想', 3, '施法时保持 50% 精神回蓝', None),
    ],
    ('PRIEST', 'Shadow'): [
        ('int', '心灵之力', 5, '智力总值 +10%', (10.0, '智力 +{:.0f}%')),
        ('spi', '黑暗启发', 5, '触发全队精神 +15%', (15.0, '触发全队精神 +{:.0f}%')),
        ('spi', '精神分流', 5, '触发精神 +100% 且施法保持 50% 回蓝', None),
        ('spi', '冥想', 3, '施法时保持 50% 精神回蓝', None),
    ],
    ('SHAMAN', 'Elemental'): [
        ('int', '先祖知识', 5, '智力总值 +10%', (10.0, '智力 +{:.0f}%')),
    ],
    ('SHAMAN', 'Enhancement'): [
        ('sta', '坚韧', 5, '耐力总值 +10%', (10.0, '耐力 +{:.0f}%')),
        ('int', '聪慧', 3, '1 智力额外 +1.50 攻击强度', (1.50, '1 智力额外 +{:.2f} 攻强')),
        ('int', '精神敏锐', 2, '1 智力额外 +0.30 法伤和治疗', (0.30, '1 智力额外 +{:.2f} 法伤/治疗')),
        ('int', '先祖知识', 5, '智力总值 +10%', (10.0, '智力 +{:.0f}%')),
    ],
    ('SHAMAN', 'Restoration'): [
        ('int', '先祖知识', 5, '智力总值 +10%', (10.0, '智力 +{:.0f}%')),
        ('spi', '全神贯注', 3, '施法时保持 50% 精神回蓝', None),
    ],
    ('MAGE', 'Arcane'): [
        ('int', '奥术心智', 5, '智力总值 +10%', (10.0, '智力 +{:.0f}%')),
        ('int', '奥术充沛', 3, '1 智力额外 +0.75 护甲', (0.75, '1 智力额外 +{:.2f} 护甲')),
        ('int', '奥术冲击', 1, '每层 1 智力 +0.12 法伤（4层 +0.48）', None),
        ('spi', '奥术冥想', 3, '施法时保持 50% 精神回蓝', None),
    ],
    ('MAGE', 'Fire'): [
        ('int', '奥术心智', 5, '智力总值 +10%', (10.0, '智力 +{:.0f}%')),
        ('spi', '奥术冥想', 3, '施法时保持 50% 精神回蓝', None),
    ],
    ('MAGE', 'Frost'): [
        ('int', '奥术心智', 5, '智力总值 +10%', (10.0, '智力 +{:.0f}%')),
        ('spi', '奥术冥想', 3, '施法时保持 50% 精神回蓝', None),
    ],
    ('WARLOCK', 'Affliction'): [
        ('sta', '恶魔之拥', 5, '耐力总值 +15%（折合 +11.5 血/耐）', (15.0, '耐力 +{:.0f}%')),
    ],
    ('WARLOCK', 'Demonology'): [
        ('sta', '恶魔之拥', 5, '耐力总值 +15%（折合 +11.5 血/耐）', (15.0, '耐力 +{:.0f}%')),
    ],
    ('WARLOCK', 'Destruction'): [
        ('sta', '恶魔之拥', 5, '耐力总值 +15%（折合 +11.5 血/耐）', (15.0, '耐力 +{:.0f}%')),
    ],
    ('DRUID', 'Balance'): [
        ('int', '野性之心', 5, '智力总值 +10%', (10.0, '智力 +{:.0f}%')),
        ('spi', '反射', 3, '施法时保持 50% 精神回蓝', None),
    ],
    ('DRUID', 'Feral'): [
        ('str', '野性之心', 5, '猎豹形态力量 +10%（折合 +2.2 攻强/力）', (10.0, '猫形态力量 +{:.0f}%')),
        ('int', '自然本能', 2, '1 智力额外 +0.25 治疗效果', (0.25, '1 智力额外 +{:.2f} 治疗')),
    ],
    ('DRUID', 'Guardian'): [
        ('sta', '野性之心', 5, '熊/巨熊形态耐力再 +20%', (20.0, '熊形态耐力 +{:.0f}%')),
        ('int', '自然本能', 2, '1 智力额外 +0.25 治疗效果', (0.25, '1 智力额外 +{:.2f} 治疗')),
    ],
    ('DRUID', 'Restoration'): [
        ('int', '野性之心', 5, '智力总值 +10%', (10.0, '智力 +{:.0f}%')),
        ('spi', '生命之魂', 3, '精神总值 +15%', (15.0, '精神 +{:.0f}%')),
        ('spi', '反射', 3, '施法时保持 50% 精神回蓝', None),
    ],
}

_PRIMARY_STAT_ORDER = [
    ('str', '1 力量'),
    ('agi', '1 敏捷'),
    ('sta', '1 耐力'),
    ('int', '1 智力'),
    ('spi', '1 精神'),
]


def _build_stat_conversions(cls_u: str, sdef: dict, learned_talents: dict[str, tuple[int, int]]) -> dict:
    """Build Lv.60 Infinite 1.60.1 primary stat & rating conversion reference for class+spec."""
    spec_id = sdef['id']
    cdef = halls.CLASS_BY_ID[cls_u]
    base = dict(_CLASS_BASE_CONV.get(cls_u, {}))
    base.update(_SPEC_BASE_OVERRIDES.get((cls_u, spec_id), {}))
    primary_set, useful_set = _SPEC_STAT_TIERS.get((cls_u, spec_id), (set(), {'str', 'agi', 'sta', 'int', 'spi'}))

    tal_by_stat: dict[str, list[dict]] = defaultdict(list)
    for sk, tname, max_rk, full_desc, per_scale in _SPEC_TALENT_CONVS.get((cls_u, spec_id), ()):
        cur_rk, actual_max = learned_talents.get(tname, (0, max_rk))
        eff_max = actual_max or max_rk
        if cur_rk > 0 and per_scale and cur_rk < eff_max:
            cur_val = per_scale[0] * cur_rk / eff_max
            txt = f"{tname} ({cur_rk}/{eff_max})：当前 {per_scale[1].format(cur_val)}（满点：{full_desc}）"
        elif cur_rk > 0:
            txt = f"{tname} ({cur_rk}/{eff_max})：{full_desc}"
        else:
            txt = f"{tname}（满{eff_max}点）：{full_desc}"
        tal_by_stat[sk].append(dict(
            name=tname, curRank=cur_rk, maxRank=eff_max, active=cur_rk > 0, text=txt,
        ))

    primary_rows = []
    for sk, lbl in _PRIMARY_STAT_ORDER:
        primary_rows.append(dict(
            key=sk,
            label=lbl,
            isPrimary=sk in primary_set,
            useful=sk in useful_set,
            effects=list(base.get(sk) or ()),
            talents=tal_by_stat.get(sk, []),
        ))

    # Role-ordered Infinite 1.60.1 Level 60 CombatRatings.txt conversions (fid=1391669)
    role = sdef['role']
    if role == 'tank':
        ratings = [
            '1 防御等级 = +1 防御技能',
            '12 躲闪等级 = 1% 躲闪',
            '15 招架等级 = 1% 招架',
            '5 格挡等级 = 1% 格挡',
            '10 命中等级 = 1% 命中',
            '14 暴击等级 = 1% 暴击',
        ]
    elif role == 'heal':
        ratings = [
            '14 暴击等级 = 1% 法术暴击',
            '10 急速等级 = 1% 施法急速',
            '10 命中等级 = 1% 法术命中',
        ]
    elif sdef.get('style') in ('caster', 'caster_shield'):
        ratings = [
            '10 命中等级 = 1% 法术命中',
            '14 暴击等级 = 1% 法术暴击',
            '10 急速等级 = 1% 施法急速',
        ]
    else:
        ratings = [
            '10 命中等级 = 1% 物理命中',
            '14 暴击等级 = 1% 物理暴击',
            '10 急速等级 = 1% 攻击急速',
            '12 躲闪等级 = 1% 躲闪',
        ]

    return dict(
        title=f"{cdef['name']} · {sdef['name']}（60级属性换算）",
        primary=primary_rows,
        ratings=ratings,
    )


# ---------- GVCHAR1 Codec ----------

def gvchar_checksum(body: str) -> str:
    """DJB2-24 checksum matching GoldveinSync.lua exactly."""
    h = 5381
    for b in body.encode('utf-8'):
        h = (h * 33 + b) % 16777216
    return f'{h:06x}'


def encode_gvchar(payload: dict) -> str:
    """Encode character snapshot dict into GVCHAR1.<Base64URL>.<DJB24> string."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    b64 = base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')
    body = GVCHAR_PREFIX + b64
    return f'{body}.{gvchar_checksum(body)}'


def decode_gvchar(raw: str | dict) -> dict:
    """Decode & validate GVCHAR1 string or raw JSON snapshot dict."""
    if isinstance(raw, dict):
        data = raw
    else:
        s = re.sub(r'\s+', '', str(raw or ''))
        if not s:
            raise ValueError('导入字符串不能为空')
        if s.startswith('{'):
            try:
                data = json.loads(raw if isinstance(raw, str) else s)
            except Exception as e:
                raise ValueError('JSON 格式解析失败') from e
        elif s.startswith(GVCHAR_PREFIX):
            parts = s.split('.')
            if len(parts) != 3:
                raise ValueError('GVCHAR1 字符串段数异常，请检查是否复制完整')
            body = f'{parts[0]}.{parts[1]}'
            if gvchar_checksum(body) != parts[2].lower():
                raise ValueError('GVCHAR1 校验和失败：字符串可能被截断或修改，请在游戏内输入 /gv 重新全选复制')
            b64 = parts[1]
            pad = '=' * ((4 - len(b64) % 4) % 4)
            try:
                decoded = base64.urlsafe_b64decode(b64 + pad).decode('utf-8')
                data = json.loads(decoded)
            except Exception as e:
                raise ValueError('GVCHAR1 载荷解码失败') from e
        else:
            raise ValueError('请粘贴由 GoldveinSync 插件 /gv 生成的 GVCHAR1. 开头字符串')

    if not isinstance(data, dict):
        raise ValueError('角色数据结构无效')

    cls_u = str(data.get('cls') or '').upper()
    if cls_u not in halls.CLASS_BY_ID:
        raise ValueError(f'无法识别的职业标识：{cls_u or "空"}')

    name = str(data.get('name') or '').strip()
    if not name:
        raise ValueError('角色名称缺失')

    return _normalize_payload(data, cls_u, name)


def _int(v, default=0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _float(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _sanitize_cd_ready_at(ready_at: int, ref_ts: int) -> int:
    """Repair WoW uint32 GetTime() rollover (+4294967s / ~49.71 days) in exported cooldowns."""
    if ready_at <= 0:
        return 0
    if ref_ts <= 0:
        return ready_at
    rem = ready_at - ref_ts
    if rem > MAX_TRADE_CD_SEC + 3600:
        if 3_500_000 <= rem <= WOW_GETTIME_WRAP_SEC + MAX_TRADE_CD_SEC + 3600:
            fixed = ready_at - WOW_GETTIME_WRAP_SEC
            if fixed > ref_ts and (fixed - ref_ts) <= MAX_TRADE_CD_SEC + 3600:
                return fixed
        return 0
    return ready_at


def _normalize_payload(d: dict, cls_u: str, name: str) -> dict:
    race_tok = str(d.get('race') or 'Human').strip()
    race_base = RACE_TOKEN_MAP.get(race_tok.lower(), '')
    sex = _int(d.get('sex'), 2)
    sex = 3 if sex == 3 else 2
    if race_base:
        race3d = f"{race_base}_{'f' if sex == 3 else 'm'}"
    else:
        race3d = wow3d.DEFAULT_CLASS_RACE.get(cls_u, 'human_m')
        race_base = race3d.split('_')[0]
    if race3d not in wow3d.RACE_BY_ID:
        race3d = wow3d.DEFAULT_CLASS_RACE.get(cls_u, 'human_m')

    lvl = max(1, min(60, _int(d.get('lvl'), 60)))
    gold = max(0, _int(d.get('gold'), 0))

    # Normalize gear dict
    gear_in = d.get('gear') if isinstance(d.get('gear'), dict) else {}
    gear: dict[str, dict] = {}
    for sk in ALL_GEAR_SLOTS:
        ent = gear_in.get(sk)
        if isinstance(ent, dict):
            iid = _int(ent.get('id') or ent.get('itemId'))
            if iid > 0:
                dur = ent.get('d')
                dur_pair = [max(0, _int(dur[0])), max(0, _int(dur[1]))] if isinstance(dur, list) and len(dur) >= 2 else None
                gear[sk] = dict(id=iid, e=max(0, _int(ent.get('e') or ent.get('enchantId'))), d=dur_pair)
        elif isinstance(ent, int) and ent > 0:
            gear[sk] = dict(id=ent, e=0, d=None)

    def _norm_items(box: Any) -> dict:
        if not isinstance(box, dict):
            return dict(items=[], slots=0, free=0, at=0, gold=0, count=0, totalBuyout=0)
        rows = []
        for row in (box.get('items') or []):
            if isinstance(row, list) and len(row) >= 2:
                iid = _int(row[0])
                qty = max(1, _int(row[1], 1))
                if iid > 0:
                    rows.append([iid, qty] + [_int(x) for x in row[2:5]])
        return dict(
            items=rows,
            slots=max(0, _int(box.get('slots'))),
            free=max(0, _int(box.get('free'))),
            at=max(0, _int(box.get('at'))),
            gold=max(0, _int(box.get('gold'))),
            count=max(0, _int(box.get('count'))),
            totalBuyout=max(0, _int(box.get('totalBuyout'))),
        )

    profs_in = d.get('profs') if isinstance(d.get('profs'), dict) else {}
    profs: dict[str, dict] = {}
    for pk, pv in profs_in.items():
        nk = str(pk).lower().replace('-', '')
        if nk == 'firstaid' or nk in PROF_KEY_TO_ZH:
            if isinstance(pv, dict):
                profs[nk] = dict(
                    r=max(0, _int(pv.get('r'))),
                    m=max(0, _int(pv.get('m'), 300)),
                    n=str(pv.get('n') or PROF_KEY_TO_ZH.get(nk, pk)),
                )

    recipes_in = d.get('recipes') if isinstance(d.get('recipes'), dict) else {}
    recipes: dict[str, list[int]] = {}
    for pk, rlist in recipes_in.items():
        nk = str(pk).lower().replace('-', '')
        if isinstance(rlist, list):
            clean = sorted({x for x in (_int(v) for v in rlist) if x > 0})
            if clean:
                recipes[nk] = clean

    export_at = _int(d.get('at')) or int(time.time())
    cds_out = []
    for cd in (d.get('cds') or []):
        if isinstance(cd, dict) and _int(cd.get('id')) > 0:
            kind = 'i' if str(cd.get('k')) == 'i' else 's'
            cid = _int(cd.get('id'))
            meta = TRACKED_CD_BY_KEY.get(f'{kind}:{cid}')
            raw_dur = max(0, _int(cd.get('dur')))
            if raw_dur > MAX_TRADE_CD_SEC:
                raw_dur = 0
            eff_dur = max(raw_dur, meta['dur']) if meta else raw_dur
            ready_at = _sanitize_cd_ready_at(max(0, _int(cd.get('readyAt'))), export_at)
            cds_out.append(dict(
                k=kind,
                id=cid,
                n=str(cd.get('n') or ''),
                prof=str(cd.get('prof') or '').lower().replace('-', ''),
                known=1 if _int(cd.get('known')) else 0,
                readyAt=ready_at,
                dur=eff_dur,
            ))

    talents_out = []
    for t in (d.get('talents') or []):
        if isinstance(t, list) and len(t) >= 4:
            ti, row, col, rk = _int(t[0]), _int(t[1]), _int(t[2]), _int(t[3])
            spid = _int(t[4]) if len(t) >= 5 else 0
            if 1 <= ti <= 3 and rk > 0:
                talents_out.append([ti, row, col, rk, spid])

    reps_out = []
    for r in (d.get('reps') or []):
        if isinstance(r, list) and len(r) >= 5:
            reps_out.append([_int(r[0]), str(r[1]), _int(r[2], 4), _int(r[3]), max(1, _int(r[4], 1))])

    curr_out = []
    for c in (d.get('currencies') or []):
        if isinstance(c, list) and len(c) >= 3 and _int(c[2]) > 0:
            curr_out.append([_int(c[0]), str(c[1]), _int(c[2])])

    locks_out = []
    for lk in (d.get('lockouts') or []):
        if isinstance(lk, dict) and lk.get('n'):
            locks_out.append(dict(
                n=str(lk.get('n')),
                id=_int(lk.get('id')),
                resetAt=max(0, _int(lk.get('resetAt'))),
                raid=1 if _int(lk.get('raid')) else 0,
                maxP=max(0, _int(lk.get('maxP'))),
                killed=max(0, _int(lk.get('killed'))),
                total=max(0, _int(lk.get('total'))),
                diff=str(lk.get('diff') or ''),
            ))

    stats_in = d.get('stats') if isinstance(d.get('stats'), dict) else {}
    res_in = stats_in.get('res') if isinstance(stats_in.get('res'), list) else [0, 0, 0, 0, 0]
    stats = dict(
        hp=max(0, _int(stats_in.get('hp'))),
        mp=max(0, _int(stats_in.get('mp'))),
        pt=max(0, _int(stats_in.get('pt'))),
        str=_int(stats_in.get('str')),
        agi=_int(stats_in.get('agi')),
        sta=_int(stats_in.get('sta')),
        int=_int(stats_in.get('int')),
        spi=_int(stats_in.get('spi')),
        armor=_int(stats_in.get('armor')),
        ap=_int(stats_in.get('ap')),
        rap=_int(stats_in.get('rap')),
        crit=round(_float(stats_in.get('crit')), 2),
        rcrit=round(_float(stats_in.get('rcrit')), 2),
        scrit=round(_float(stats_in.get('scrit')), 2),
        sp=_int(stats_in.get('sp')),
        heal=_int(stats_in.get('heal')),
        dodge=round(_float(stats_in.get('dodge')), 2),
        parry=round(_float(stats_in.get('parry')), 2),
        block=round(_float(stats_in.get('block')), 2),
        res=[_int(x) for x in (res_in + [0, 0, 0, 0, 0])[:5]],
    )

    return dict(
        v=_int(d.get('v'), 1),
        ver=str(d.get('ver') or '1.0.0'),
        at=export_at,
        name=name,
        realm=str(d.get('realm') or '无限服').strip(),
        fac=str(d.get('fac') or ''),
        cls=cls_u,
        race=race_base,
        raceZh=RACE_ZH.get(race_base, race_tok),
        sex=sex,
        race3d=race3d,
        lvl=lvl,
        xp=max(0, _int(d.get('xp'))),
        xpMax=max(0, _int(d.get('xpMax'))),
        rested=max(0, _int(d.get('rested'))),
        zone=str(d.get('zone') or ''),
        guild=str(d.get('guild') or ''),
        gold=gold,
        played=max(0, _int(d.get('played'))),
        gear=gear,
        stats=stats,
        talents=talents_out,
        bags=_norm_items(d.get('bags')),
        bank=_norm_items(d.get('bank')),
        mail=_norm_items(d.get('mail')),
        auctions=_norm_items(d.get('auctions')),
        profs=profs,
        recipes=recipes,
        cds=cds_out,
        reps=reps_out,
        currencies=curr_out,
        lockouts=locks_out,
    )


# ---------- Talents & Spec Detection ----------

def _map_talents_and_spec(cls_u: str, raw_talents: list, hl: halls.Halls,
                          gear_resolved: dict[str, dict]) -> tuple[dict, str]:
    tclass = hl.talents_class(cls_u)
    trees = tclass.get('trees') or []
    ranks_3 = [[0] * len(tr.get('nodes') or []) for tr in trees]

    # Build fast lookup maps per tree: spellId -> (ti, ni) and (row, col) -> (ti, ni)
    by_spell: dict[int, tuple[int, int]] = {}
    by_cell: dict[tuple[int, int, int], int] = {}
    for ti, tr in enumerate(trees):
        for ni, nd in enumerate(tr.get('nodes') or []):
            sp = int(nd.get('spellId') or 0)
            if sp > 0:
                by_spell[sp] = (ti, ni)
            for rsp in (nd.get('rankSpells') or []):
                if int(rsp or 0) > 0:
                    by_spell[int(rsp)] = (ti, ni)
            by_cell[(ti, int(nd.get('row') or 0), int(nd.get('col') or 0))] = ni

    for ent in raw_talents:
        ti1, row, col, rk, spid = ent[0], ent[1], ent[2], ent[3], ent[4]
        ti = ti1 - 1
        ni = None
        if spid > 0 and spid in by_spell:
            ti, ni = by_spell[spid]
        elif (ti, row, col) in by_cell:
            ni = by_cell[(ti, row, col)]
        if ni is not None and 0 <= ti < len(trees) and 0 <= ni < len(ranks_3[ti]):
            max_rk = int(trees[ti]['nodes'][ni].get('max') or 5)
            ranks_3[ti][ni] = max(ranks_3[ti][ni], min(max_rk, rk))

    pts = [sum(a) for a in ranks_3]
    total_pts = sum(pts)
    gif2 = halls.encode_gif2(cls_u, ranks_3) if total_pts > 0 else ''

    # Detect best matching spec
    specs = halls.SPEC_DEFS[cls_u]
    detected = specs[0]['id']
    if total_pts > 0:
        max_ti = max(range(3), key=lambda i: pts[i])
        cands = [s for s in specs if s['tree'] == max_ti]
        if len(cands) == 1:
            detected = cands[0]['id']
        elif cls_u == 'DRUID' and max_ti == 1:
            # Distinguish Guardian (Bear) vs Feral (Cat) by checking Thick Hide / Feral Instinct / tank stats
            def_bonus = sum(1 for it in gear_resolved.values()
                            if it and any(st.get('id') in (12, 13, 14) for st in (it.get('stats') or [])))
            detected = 'Guardian' if def_bonus >= 3 else 'Feral'
    else:
        # Fallback heuristic from equipped weapon/shield when no talents spent
        off_item = gear_resolved.get('off')
        main_item = gear_resolved.get('main')
        if cls_u == 'WARRIOR':
            if off_item and off_item.get('subName') == '盾牌':
                detected = 'Protection'
            elif main_item and main_item.get('invType') == 17:
                detected = 'Arms'
            else:
                detected = 'Fury'

    learned_talents: dict[str, tuple[int, int]] = {}
    for ti, tr in enumerate(trees):
        nodes = tr.get('nodes') or []
        for ni, rk in enumerate(ranks_3[ti]):
            if rk > 0 and ni < len(nodes):
                nm = str(nodes[ni].get('name') or '')
                mx = int(nodes[ni].get('max') or 5)
                if nm:
                    learned_talents[nm] = (rk, mx)

    trees_summary = [
        dict(name=tr.get('name', f'天赋树 {i + 1}'), pts=pts[i], icon=tr.get('icon', 0))
        for i, tr in enumerate(trees)
    ]
    return dict(
        pts=pts,
        totalPts=total_pts,
        gif2=gif2,
        summary='/'.join(str(x) for x in pts),
        treesSummary=trees_summary,
    ), detected, learned_talents


# ---------- Heuristic Fallback Item Scorer ----------

def _approx_item_score(it: dict, role: str, bis_top: list[dict]) -> float:
    """Estimate a comparable score for an equipped item not present in Top-10."""
    if not it:
        return 0.0
    ilvl = float(it.get('ilvl') or 1)
    qual = int(it.get('quality') or 1)
    q_mult = {0: 0.35, 1: 0.5, 2: 0.78, 3: 0.96, 4: 1.12, 5: 1.25}.get(qual, 0.8)
    stat_sum = 0.0
    for st in (it.get('stats') or []):
        sid = int(st.get('id') or 0)
        val = float(st.get('val') or 0)
        if role == 'tank' and sid in (7, 12, 13, 14, 15, 48, 50):
            stat_sum += val * 1.4
        elif role == 'heal' and sid in (5, 6, 41, 43, 45):
            stat_sum += val * 1.3
        else:
            stat_sum += val * 1.0
    dps = float(it.get('dps') or 0)
    raw = ilvl * 0.85 * q_mult + stat_sum * 0.45 + dps * 1.2

    # Anchor scale relative to #10 item so non-top10 items always stay cleanly ranked below #10
    if bis_top:
        floor_sc = float(bis_top[-1].get('score') or 0)
        floor_ilvl = max(1.0, float(bis_top[-1].get('ilvl') or 50))
        if floor_sc > 0:
            ratio = min(0.92, max(0.15, (ilvl / floor_ilvl) * q_mult * 0.85))
            return round(min(floor_sc * 0.94, max(raw, floor_sc * ratio)), 1)
    return round(raw, 1)


def _is_ah_buyable_gear(it: dict) -> bool:
    """True if item is BoE / crafted / available on AH right now."""
    if not it:
        return False
    bonding = str(it.get('bonding') or '')
    if it.get('ahLow') and it['ahLow'] > 0 and '拾取后绑定' not in bonding:
        return True
    if any(s.get('kind') == 'craft' for s in (it.get('sources') or [])) and '拾取后绑定' not in bonding:
        return True
    return False


def _is_raid_source(it: dict) -> bool:
    if not it:
        return False
    for s in (it.get('sources') or []):
        if s.get('kind') == 'raid':
            return True
        txt = str(s.get('text') or '')
        if any(kw in txt for kw in halls.RAID_SRC_KW):
            return True
    return False


# ---------- Master Analyzer ----------

def analyze_character(
    raw_or_dict: str | dict,
    *,
    enc,
    hl: halls.Halls,
    book: dict | None,
    plans: tuple | list,
    items_db: dict,
    spells_db: dict,
    recipes: list[dict],
    vendors: dict,
    cat,
    cfg: dict,
    faction_hint: str = 'H',
    spec_override: str = '',
    stage_override: str = '',
) -> dict:
    """Analyze an imported character snapshot and return inspection + gold & gear recs."""
    ch = decode_gvchar(raw_or_dict)
    now_ts = int(time.time())
    book = book or {}
    plans = [p for p in plans if not p.get('vendor') or p['id'] not in no_vendor_ids()]
    cls_u = ch['cls']
    cdef = halls.CLASS_BY_ID[cls_u]
    fee_pct = float(cfg.get('fee', engine.DEFAULTS['fee']))
    net_mult = max(0.0, (100.0 - fee_pct) / 100.0)

    # 1. Batch-resolve all equipped, inventory, CD, and learned-recipe item IDs in one DB roundtrip
    all_iids: set[int] = set()
    for ent in ch['gear'].values():
        all_iids.add(ent['id'])
    for box_k in ('bags', 'bank', 'mail', 'auctions'):
        for row in ch[box_k]['items']:
            all_iids.add(row[0])
    for cd in TRACKED_CDS:
        all_iids.add(cd['out'])
        for mi, _ in cd['mats']:
            all_iids.add(mi)
    # Also Salt Shaker -> Cured Rugged Hide check
    all_iids.update((8150, 15409, 8171, 15407, 17202))

    # Map recipes by spell ID & profession
    rec_by_spell = {r['spell']: r for r in recipes}
    for sp_list in ch['recipes'].values():
        for sid in sp_list:
            r = rec_by_spell.get(sid)
            if r:
                all_iids.add(r['output'])
            elif sid in spells_db and spells_db[sid].get('crafted_item_id'):
                all_iids.add(int(spells_db[sid]['crafted_item_id']))

    resolved = hl.resolve_items(sorted(all_iids), book)
    imap: dict[int, dict] = resolved['items']
    sets_info: dict[int, dict] = resolved['sets']

    # Build enchantId -> enchant meta map from halls
    hd = hl.ensure_ready()
    ench_dict = hd.get('enchantsDict') or {}
    ench_by_eid: dict[int, dict] = {}
    for ed in ench_dict.values():
        eid = int(ed.get('enchantId') or 0)
        if eid > 0 and eid not in ench_by_eid:
            ench_by_eid[eid] = ed

    # 2. Enrich equipped gear + compute avg iLvl & set progress
    gear_slots_out: dict[str, dict] = {}
    gear_resolved_map: dict[str, dict] = {}
    loadout3d: dict[str, dict] = {}
    gigp_slots: dict[str, dict] = {}
    ilvls: list[int] = []
    epic_cnt = rare_cnt = eq_cnt = total_gear_armor = 0
    set_counts: dict[int, int] = defaultdict(int)

    for sk in ALL_GEAR_SLOTS:
        raw_g = ch['gear'].get(sk)
        if not raw_g:
            gear_slots_out[sk] = dict(slot=sk, slotLabel=SLOT_LABELS_FULL[sk], item=None,
                                      enchantId=0, enchantName='', enchantEffect='', durability=None)
            continue
        iid = raw_g['id']
        it = imap.get(iid)
        eid = raw_g['e']
        ed = ench_by_eid.get(eid) if eid > 0 else None
        gear_slots_out[sk] = dict(
            slot=sk,
            slotLabel=SLOT_LABELS_FULL[sk],
            item=it or dict(id=iid, name=items_db.get(iid, {}).get('name', f'物品 #{iid}'), quality=1, ilvl=0, icon=0),
            enchantId=eid,
            enchantName=ed.get('name', f'附魔 #{eid}') if ed else (f'附魔 #{eid}' if eid > 0 else ''),
            enchantEffect=ed.get('effect', '') if ed else '',
            durability=raw_g.get('d'),
        )
        if it:
            gear_resolved_map[sk] = it
            loadout3d[sk] = dict(itemId=iid, invType=int(it.get('invType') or 0))
            if sk in halls.GIGP_SLOTS:
                gigp_slots[sk] = dict(itemId=iid, enchantId=eid)
                eq_cnt += 1
                if it.get('ilvl', 0) > 0:
                    ilvls.append(int(it['ilvl']))
                q = int(it.get('quality') or 0)
                if q >= 4:
                    epic_cnt += 1
                elif q == 3:
                    rare_cnt += 1
                total_gear_armor += int(it.get('armor') or 0)
                if it.get('setId', 0) > 0:
                    set_counts[int(it['setId'])] += 1

    avg_ilvl = round(sum(ilvls) / len(ilvls), 1) if ilvls else 0.0
    active_sets = []
    for sid, cnt in sorted(set_counts.items(), key=lambda x: -x[1]):
        sinfo = sets_info.get(sid)
        if sinfo:
            active_sets.append(dict(
                id=sid, name=sinfo['name'], have=cnt, total=len(sinfo.get('itemIds') or []),
                bonuses=sinfo.get('bonuses') or [],
            ))

    # 3. Map talents & determine active spec + target gear stage
    talents_out, detected_spec, learned_talents = _map_talents_and_spec(cls_u, ch['talents'], hl, gear_resolved_map)
    valid_specs = {s['id']: s for s in halls.SPEC_DEFS[cls_u]}
    active_spec = spec_override if spec_override in valid_specs else detected_spec
    sdef = valid_specs[active_spec]

    if ch['lvl'] >= 58:
        default_stage = 'p1' if (epic_cnt >= 3 or avg_ilvl >= 60) else 'pre'
    elif ch['lvl'] >= 48:
        default_stage = 'lv50'
    elif ch['lvl'] >= 38:
        default_stage = 'lv40'
    elif ch['lvl'] >= 28:
        default_stage = 'lv30'
    else:
        default_stage = 'lv20'
    active_stage = stage_override if stage_override in halls.STAGE_IDS else default_stage

    gigp1_code = halls.encode_gigp1(cls_u, active_spec, gigp_slots, f"{ch['name']}·当前装备")

    # 4. Inventory Valuation & Owned-Material Map (bags + bank + mail + AH)
    owned_mats: dict[int, int] = defaultdict(int)  # usable materials across bags + bank + mail
    inv_rows: list[dict] = []
    bag_val = bank_val = mail_val = junk_val = 0
    junk_items: list[dict] = []
    vendor_better: list[dict] = []
    sell_ah_cands: list[dict] = []

    def _item_meta(iid: int) -> tuple[str, int, int, str, str, int, float, int]:
        it = imap.get(iid)
        ref = items_db.get(iid, {})
        bk = book.get(iid, {})
        name = (it or {}).get('name') or bk.get('name') or ref.get('name') or f'物品 #{iid}'
        icon = int((it or {}).get('icon') or bk.get('icon') or (cat.item_icon(iid) if (cat and getattr(cat, 'available', False)) else 0) or 0)
        qual = int((it or {}).get('quality') if it is not None else (bk.get('quality', ref.get('quality', 1))))
        cat_name = (it or {}).get('className') or bk.get('category') or market.CLASSES.get(ref.get('class_id', -1), '其它')
        sub_name = (it or {}).get('subName') or bk.get('sub') or ''
        # Prefer explicit in-game quotes, then the encyclopedia's dynamic equipment prices.
        cached = bk.get('sell') if bk.get('sellSource') not in ('wowdb', '未知') else None
        sell_u = sell_price(iid, cached, (it or {}).get('sell'), bk.get('sell'), ref.get('sell_price_copper'))
        ah_low = float(bk.get('low') or 0) if bk.get('levels') else 0.0
        ah_units = int(bk.get('units') or 0)
        return name, icon, qual, cat_name, sub_name, sell_u, ah_low, ah_units

    loc_labels = {'bag': '随身背包', 'bank': '银行仓库', 'mail': '邮箱附件', 'ah': '拍卖行在售'}
    for box_k, loc_k in (('bags', 'bag'), ('bank', 'bank'), ('mail', 'mail'), ('auctions', 'ah')):
        for row in ch[box_k]['items']:
            iid = row[0]
            qty = row[1]
            name, icon, qual, cat_name, sub_name, sell_u, ah_low, ah_units = _item_meta(iid)
            if loc_k == 'ah':
                buyout_u = row[2] if len(row) >= 3 else 0
                bid_u = row[3] if len(row) >= 4 else 0
                tl = row[4] if len(row) >= 5 else 0
                total_v = buyout_u * qty if buyout_u > 0 else round((ah_low or sell_u) * qty)
                inv_rows.append(dict(
                    loc='ah', locLabel=loc_labels['ah'], id=iid, name=name, icon=icon, quality=qual,
                    category=cat_name, subName=sub_name, qty=qty, bound=False,
                    ahUnit=round(ah_low), sellUnit=sell_u, noVendorValue=iid in no_vendor_ids(),
                    buyoutUnit=buyout_u, bidUnit=bid_u, timeLeft=tl,
                    totalVal=total_v, suggest='在售挂单', suggestTag='active',
                ))
                continue

            bound = bool(row[2]) if len(row) >= 3 else False
            if not bound:
                bonding_str = str((imap.get(iid) or {}).get('bonding') or '')
                if '拾取后绑定' in bonding_str or '任务物品' in bonding_str:
                    bound = True

            # Materials in bags/bank/mail count toward craftable inventory (even Soulbound like Primal/etc.)
            owned_mats[iid] += qty

            if qual == 0 and sell_u > 0:
                total_v = sell_u * qty
                junk_val += total_v
                suggest, stag = '灰色清包', 'junk'
                junk_items.append(dict(id=iid, name=name, icon=icon, quality=0, qty=qty, loc=loc_k,
                                       locLabel=loc_labels[loc_k], totalVal=total_v))
            elif bound:
                total_v = sell_u * qty
                suggest, stag = '绑定自用', 'bound'
            else:
                ah_net_u = ah_low * net_mult if ah_low > 0 else 0.0
                if ah_net_u > sell_u and ah_low > 0:
                    total_v = round(ah_net_u * qty)
                    suggest = '高价挂AH' if total_v >= 5000 else '可挂AH'
                    stag = 'ah'
                    if total_v >= 2000:
                        sell_ah_cands.append(dict(
                            id=iid, name=name, icon=icon, quality=qual, qty=qty, loc=loc_k,
                            locLabel=loc_labels[loc_k], ahUnit=round(ah_low), netUnit=round(ah_net_u),
                            sellUnit=sell_u, totalVal=total_v, ahUnits=ah_units,
                        ))
                elif sell_u > 0:
                    total_v = sell_u * qty
                    if ah_low > 0 and sell_u >= ah_net_u:
                        suggest, stag = '卖店更赚', 'vendor'
                        if total_v >= 500:
                            vendor_better.append(dict(
                                id=iid, name=name, icon=icon, quality=qual, qty=qty, loc=loc_k,
                                locLabel=loc_labels[loc_k], ahUnit=round(ah_low), sellUnit=sell_u,
                                totalVal=total_v,
                            ))
                    else:
                        suggest, stag = '卖店估值', 'hold'
                else:
                    total_v = 0
                    suggest, stag = '暂无报价', 'hold'

                if loc_k == 'bag':
                    bag_val += total_v
                elif loc_k == 'bank':
                    bank_val += total_v
                elif loc_k == 'mail':
                    mail_val += total_v

            inv_rows.append(dict(
                loc=loc_k, locLabel=loc_labels[loc_k], id=iid, name=name, icon=icon, quality=qual,
                category=cat_name, subName=sub_name, qty=qty, bound=bound,
                ahUnit=round(ah_low), sellUnit=sell_u, noVendorValue=iid in no_vendor_ids(), totalVal=total_v,
                suggest=suggest, suggestTag=stag,
            ))

    inv_rows.sort(key=lambda r: (-r['totalVal'], -r['quality'], r['id']))
    sell_ah_cands.sort(key=lambda r: -r['totalVal'])
    vendor_better.sort(key=lambda r: -r['totalVal'])
    junk_items.sort(key=lambda r: -r['totalVal'])

    cash_gold = ch['gold']
    mail_gold = ch['mail']['gold']
    ah_active_total = ch['auctions']['totalBuyout']
    if ah_active_total == 0 and ch['auctions']['items']:
        ah_active_total = sum(r['totalVal'] for r in inv_rows if r['loc'] == 'ah')
    total_net_worth = cash_gold + mail_gold + ah_active_total + bag_val + bank_val + mail_val + junk_val

    assets_out = dict(
        cashGold=cash_gold,
        mailGold=mail_gold,
        ahActiveTotal=ah_active_total,
        bagUnboundVal=bag_val,
        bankUnboundVal=bank_val,
        mailUnboundVal=mail_val,
        junkVendorVal=junk_val,
        totalNetWorth=total_net_worth,
        bagSlots=ch['bags']['slots'],
        bagFree=ch['bags']['free'],
        bankSlots=ch['bank']['slots'],
        bankFree=ch['bank']['free'],
        mailCount=ch['mail']['count'],
        ahCount=len(ch['auctions']['items']),
        totalItemRows=len(inv_rows),
        items=inv_rows,
    )

    # 5. Live Cooldowns & Exact Cooldown Profit Calculation
    plans_by_spell: dict[int, dict] = {}
    for p in plans:
        if p.get('kind') == 'craft' and p.get('spell'):
            sp = int(p['spell'])
            if sp not in plans_by_spell or p.get('profit', 0) > plans_by_spell[sp].get('profit', 0):
                plans_by_spell[sp] = p

    learned_all: set[int] = set()
    for rlist in ch['recipes'].values():
        learned_all.update(rlist)

    def _unit_buy_cost(iid: int, qty: int) -> int | None:
        """Conservative market cost to acquire qty units (min of AH depth vs NPC offer)."""
        info = book.get(iid)
        offer = vendors.get(iid)
        res = engine.buy(info.get('levels', ()) if info else (), qty, offer)
        if res is not None:
            return int(res[0])
        if info and info.get('low', 0) > 0:
            return round(info['low'] * qty)
        return None

    def _eval_cd_econ(cd_meta: dict) -> tuple[int, int, int, bool, list[dict], str]:
        """Return (profit, cost, revenue, matsOwned, matsDetail, extraNote)."""
        out_id = cd_meta.get('out', 0)
        mats_spec = cd_meta.get('mats') or []
        mats_detail = []
        all_owned = True
        mat_cost = 0
        cost_known = True
        for mi, mq in mats_spec:
            mn, mico, mqual, _, _, _, mah, _ = _item_meta(mi)
            have = owned_mats.get(mi, 0)
            miss = max(0, mq - have)
            if miss > 0:
                all_owned = False
            mc = _unit_buy_cost(mi, mq)
            if mc is None:
                cost_known = False
            else:
                mat_cost += mc
            mats_detail.append(dict(id=mi, name=mn, icon=mico, quality=mqual,
                                    need=mq, owned=have, missing=miss, ahLow=round(mah)))

        # Prefer engine plan profit when available for exact fee/depth calculation
        if cd_meta.get('k') == 's' and cd_meta['id'] in plans_by_spell:
            pl = plans_by_spell[cd_meta['id']]
            runs = max(1, int(pl.get('runs') or 1))
            unit_profit = round(pl.get('profit', 0) / runs)
            unit_cost = round(pl.get('cost', 0) / runs)
            unit_rev = unit_cost + unit_profit
            return unit_profit, unit_cost, unit_rev, all_owned, mats_detail, ''

        # Direct book valuation (covers Salt Shaker & CD recipes outside top plans)
        if out_id <= 0:
            return 0, 0, 0, all_owned, mats_detail, ''
        _, _, _, _, _, out_sell, out_low, _ = _item_meta(out_id)
        rev = max(round(out_low * net_mult), out_sell) if (out_low > 0 or out_sell > 0) else 0
        extra_note = ''

        # Special bonus for Salt Shaker (15846): compare direct Refined Deeprock Salt vs Cured Rugged Hide
        if cd_meta.get('k') == 'i' and cd_meta['id'] == 15846:
            hide_bk = book.get(8171)
            cured_bk = book.get(15407)
            if hide_bk and hide_bk.get('low') and cured_bk and cured_bk.get('low'):
                hide_cost = _unit_buy_cost(8171, 1) or round(hide_bk['low'])
                cured_rev = round(cured_bk['low'] * net_mult)
                cured_prof = cured_rev - (mat_cost + hide_cost)
                direct_prof = rev - mat_cost
                if cured_prof > direct_prof:
                    extra_note = f"进阶：配合硬甲毛皮做「熟化毛皮」净利可达 {round(cured_prof / 10000, 1)} 金"
                    rev = cured_rev - hide_cost

        profit = (rev - mat_cost) if (rev > 0 and cost_known) else 0
        return profit, (mat_cost if cost_known else 0), rev, all_owned, mats_detail, extra_note

    cd_map: dict[str, dict] = {}
    # Seed from addon-reported CDs
    for raw_cd in ch['cds']:
        ck = f"{raw_cd['k']}:{raw_cd['id']}"
        meta = TRACKED_CD_BY_KEY.get(ck)
        if not meta:
            rec = rec_by_spell.get(raw_cd['id']) if raw_cd['k'] == 's' else None
            meta = dict(
                id=raw_cd['id'], k=raw_cd['k'], prof=raw_cd['prof'] or (PROF_ZH_TO_KEY.get(rec['prof'], '') if rec else ''),
                n=raw_cd['n'] or (rec['title'] if rec else f"冷却 #{raw_cd['id']}"),
                dur=raw_cd['dur'] or (rec['cd'] if rec else 86400),
                group=(rec.get('cdGroup') or ck) if rec else ck,
                minSk=rec['skill'] if rec else 0,
                out=rec['output'] if rec else 0,
                mats=rec['mats'] if rec else [],
            )
        cd_map[ck] = dict(meta=meta, known=bool(raw_cd['known'] or (raw_cd['k'] == 's' and raw_cd['id'] in learned_all)),
                          readyAt=raw_cd['readyAt'], dur=raw_cd['dur'] or meta['dur'], reported=True)

    # Also auto-infer core CDs from character's professions if addon didn't include them yet
    for meta in TRACKED_CDS:
        ck = f"{meta['k']}:{meta['id']}"
        if ck in cd_map:
            continue
        pinfo = ch['profs'].get(meta['prof'])
        if pinfo and pinfo['r'] >= meta['minSk']:
            cd_map[ck] = dict(meta=meta, known=(meta['k'] == 's' and meta['id'] in learned_all),
                              readyAt=0, dur=meta['dur'], reported=False)

    scanned_profs = set(ch['recipes'].keys())
    cooldowns_list: list[dict] = []
    for ck, entry in cd_map.items():
        meta = entry['meta']
        ready_at = entry['readyAt']
        rem_sec = max(0, ready_at - now_ts) if ready_at > 0 else 0
        ready = (rem_sec == 0)
        profit, cost, rev, mats_owned, mats_detail, extra_note = _eval_cd_econ(meta)
        out_id = meta.get('out', 0)
        oname, oico, oqual = '', 0, 1
        if out_id > 0:
            oname, oico, oqual, _, _, _, _, _ = _item_meta(out_id)
        prof_scanned = (meta['prof'] in scanned_profs) if meta['k'] == 's' else False
        known_flag = bool(entry['known'])
        usable_now = ready and (known_flag or not prof_scanned)
        cooldowns_list.append(dict(
            key=ck, kind=meta['k'], id=meta['id'], name=meta['n'],
            prof=meta['prof'], profZh=PROF_KEY_TO_ZH.get(meta['prof'], meta['prof'] or '专业'),
            known=known_flag, profScanned=prof_scanned,
            ready=ready, usableNow=usable_now, remSec=rem_sec, readyAt=ready_at, dur=entry['dur'],
            cdGroup=meta.get('group') or ck,
            outputId=out_id, outputName=oname, outputIcon=oico, outputQuality=oqual,
            profit=profit, cost=cost, revenue=rev,
            matsOwned=mats_owned, matsDetail=mats_detail, extraNote=extra_note,
            isBestInGroup=False,
        ))

    # Propagate shared cooldown state within each cdGroup (e.g., all 23h elemental transmutes share one CD)
    by_grp: dict[str, list[dict]] = defaultdict(list)
    for cd in cooldowns_list:
        by_grp[cd['cdGroup']].append(cd)
    for grp_list in by_grp.values():
        max_ready_at = max((x['readyAt'] for x in grp_list), default=0)
        grp_rem = max(0, max_ready_at - now_ts) if max_ready_at > 0 else 0
        for x in grp_list:
            if grp_rem > 0:
                x['readyAt'] = max(x['readyAt'], max_ready_at)
                x['remSec'] = max(x['remSec'], grp_rem)
                x['ready'] = False
                x['usableNow'] = False
        grp_list.sort(key=lambda x: (-x['profit'], 0 if x['known'] else 1))
        if grp_list:
            grp_list[0]['isBestInGroup'] = True

    cooldowns_list.sort(key=lambda x: (
        0 if (x['usableNow'] and x['isBestInGroup'] and x['profit'] > 0)
        else (1 if (x['usableNow'] and x['profit'] > 0)
        else (2 if (x['known'] and not x['ready']) else (3 if x['ready'] else 4))),
        -x['profit'],
        x['remSec'],
    ))

    # Build spell -> CD state lookup so bagCraftOps & profCraftKnown NEVER recommend on-CD spells
    cd_by_spell: dict[int, dict] = {x['id']: x for x in cooldowns_list if x['kind'] == 's'}

    # Deduplicated ready profit total (ONLY count actually known/usable & profitable ready groups!)
    ready_cd_count = 0
    ready_cd_profit = 0
    for glist in by_grp.values():
        usable_ready = [x for x in glist if x['usableNow'] and x['profit'] > 0]
        if usable_ready:
            ready_cd_count += 1
            ready_cd_profit += usable_ready[0]['profit']

    # 6. Personalized Gold-Making Recommendations (4 Pillars)
    char_prof_zh_map: dict[str, int] = {}
    for pk, pv in ch['profs'].items():
        zh = PROF_KEY_TO_ZH.get(pk)
        if zh:
            char_prof_zh_map[zh] = pv['r']

    # Pillar 1: Best CD op per shared group (prefer player's known CD when scanned, note better unlearned alt)
    cd_ops = []
    for grp, glist in by_grp.items():
        best_any = glist[0]
        if best_any['profit'] <= 0:
            continue
        usable_pool = [x for x in glist if (x['known'] or not x['profScanned']) and x['profit'] > 0]
        if usable_pool:
            pick = usable_pool[0]
            alt_hint = ''
            if best_any['id'] != pick['id'] and best_any['profit'] > pick['profit'] + 5000:
                alt_hint = f"同CD最高利为「{best_any['name']}」，比你已学的「{pick['name']}」每次多赚 {round((best_any['profit'] - pick['profit']) / 10000, 1)} 金"
            cd_ops.append({**pick, 'needsLearn': False, 'altHint': alt_hint})
        elif best_any['profit'] >= 5000:
            # Entire shared CD group is unlearned (and profession was scanned): show as learnable CD hint only
            cd_ops.append({**best_any, 'usableNow': False, 'needsLearn': True, 'altHint': '当前专业尚未学会此冷却配方，可考虑补学'})
    cd_ops.sort(key=lambda x: (0 if x.get('usableNow') else (1 if not x.get('needsLearn') else 2), -x['profit'], x['remSec']))

    # Pillar 2: Bag/Bank Ready-to-Craft ops (materials ALREADY owned in bags+bank+mail!)
    bag_craft_ops = []
    fac_code = 'A' if ch['fac'] == 'Alliance' else ('H' if ch['fac'] == 'Horde' else faction_hint)
    for rec in recipes:
        if rec['prof'] not in char_prof_zh_map:
            continue
        p_rank = char_prof_zh_map[rec['prof']]
        if rec['skill'] > p_rank:
            continue
        sp = int(rec['spell'])
        # Never recommend crafting a spell that is currently on cooldown or a non-best shared-CD sibling
        cd_st = cd_by_spell.get(sp)
        if cd_st and (not cd_st['ready'] or not cd_st['isBestInGroup']):
            continue
        mats = rec.get('mats') or []
        if not mats:
            continue
        max_runs = min(owned_mats.get(mi, 0) // mq for mi, mq in mats)
        if max_runs <= 0:
            continue
        if rec.get('cd') and rec['cd'] > 0:
            max_runs = 1
        oid = rec['output']
        oname, oico, oqual, _, _, osell, oah, ounits = _item_meta(oid)
        ym = max(1, int(rec.get('yieldMin') or 1))
        # Net output value per run vs direct sale value of owned mats (opportunity cost!)
        out_net_u = max(oah * net_mult if oah > 0 else 0.0, float(osell))
        if out_net_u <= 0:
            continue
        out_rev_run = round(out_net_u * ym)
        mat_opp_run = 0
        mat_names = []
        for mi, mq in mats:
            mn, _, _, _, _, msell, mah, _ = _item_meta(mi)
            mat_names.append(f'{mn}×{mq}')
            mat_val_u = max(mah * net_mult if mah > 0 else 0.0, float(msell))
            mat_opp_run += round(mat_val_u * mq)
        unit_profit = out_rev_run - mat_opp_run
        if unit_profit <= 500:  # Ignore tiny <5s margins
            continue
        pk = PROF_ZH_TO_KEY.get(rec['prof'], '')
        scanned = pk in ch['recipes']
        is_learned = (sp in ch['recipes'].get(pk, [])) if scanned else None
        # For CD recipes that are unlearned when scanned, skip in ready-to-craft list
        if cd_st and is_learned is False:
            continue
        learn_src = None
        if is_learned is False and cat and cat.available:
            learn_src = leveling.recipe_source(cat, sp, fac_code, book, full=False)
        bag_craft_ops.append(dict(
            spell=sp, title=rec['title'], id=oid, name=oname, icon=oico, quality=oqual,
            prof=rec['prof'], skill=rec['skill'], yieldMin=ym,
            craftableRuns=max_runs, unitProfit=unit_profit, totalProfit=unit_profit * max_runs,
            outRevRun=out_rev_run, matOppRun=mat_opp_run,
            matsText=' + '.join(mat_names),
            learned=is_learned, learn=learn_src,
            exitLabel='挂AH' if (oah * net_mult > osell) else '卖店',
            ahUnits=ounits,
        ))
    bag_craft_ops.sort(key=lambda x: (0 if x['learned'] is not False else 1, -x['totalProfit']))
    bag_craft_ops = bag_craft_ops[:12]

    # Pillar 3: Profession-Specific High-Profit Crafts (Known vs Recommended to Learn)
    prof_craft_known: list[dict] = []
    prof_craft_learn: list[dict] = []
    unscanned_profs: list[str] = []
    for pk, pv in ch['profs'].items():
        if pk in PRIMARY_PROFS and pk not in ch['recipes']:
            unscanned_profs.append(PROF_KEY_TO_ZH.get(pk, pk))

    craft_plans = [p for p in plans if p.get('kind') == 'craft' and p.get('prof') in char_prof_zh_map
                   and p.get('econProfit', p.get('profit', 0)) > 0]
    craft_plans.sort(key=lambda p: (-p.get('econProfit', p.get('profit', 0)), -p.get('gph', 0)))

    for p in craft_plans:
        prof_zh = p['prof']
        p_rank = char_prof_zh_map.get(prof_zh, 0)
        if int(p.get('skill') or 0) > p_rank:
            continue
        pk = PROF_ZH_TO_KEY.get(prof_zh, '')
        scanned = pk in ch['recipes']
        sp = int(p.get('spell') or 0)
        is_learned = (sp in ch['recipes'].get(pk, [])) if scanned else None
        cd_st = cd_by_spell.get(sp)
        # Never recommend an on-cooldown recipe (or non-best shared-CD sibling) as "immediately craftable"
        if is_learned is not False and cd_st and (not cd_st['ready'] or not cd_st['isBestInGroup']):
            continue
        runs = max(1, int(p.get('runs') or 1))
        unit_cost = max(1, round(p['cost'] / runs))
        unit_profit = round(p['profit'] / runs)
        affordable = p['cost'] <= cash_gold
        max_aff_runs = min(runs, cash_gold // unit_cost) if cash_gold >= unit_cost else 0
        pname, pico, pqual, _, _, _, _, _ = _item_meta(p['id'])
        row = dict(
            spell=sp, id=p['id'], name=pname, icon=pico, quality=pqual,
            prof=prof_zh, skill=p.get('skill', 0), cd=p.get('cd') or 0,
            runs=runs, qty=p.get('qty', runs), cost=p['cost'],
            profit=p['profit'], econProfit=p.get('econProfit', p['profit']),
            unitProfit=unit_profit, gph=p.get('gph', 0), roi=p.get('roi', 0),
            timeSec=p.get('timeSec', 0), grade=p.get('grade', ''), dailySold=p.get('dailySold'),
            exit='卖店' if p.get('vendor') else '挂AH', affordable=affordable, maxAffordableRuns=max_aff_runs,
            learned=is_learned, learn=p.get('learn'),
        )
        if is_learned is False:
            # Estimate payback runs if recipe has vendor/AH price
            rec_price = 0
            lr = p.get('learn') or {}
            if lr.get('buyCost') and lr['buyCost'] > 0:
                rec_price = int(lr['buyCost'])
            elif lr.get('vendorPrice') and lr['vendorPrice'] > 0:
                rec_price = int(lr['vendorPrice'])
            elif lr.get('ahPrice') and lr['ahPrice'] > 0:
                rec_price = round(float(lr['ahPrice']))
            row['recipePrice'] = rec_price
            row['paybackRuns'] = ceil(rec_price / unit_profit) if (rec_price > 0 and unit_profit > 0) else 0
            if len(prof_craft_learn) < 10:
                prof_craft_learn.append(row)
        else:
            if len(prof_craft_known) < 12:
                prof_craft_known.append(row)

    # Pillar 4: Budget-Matched Flips & Vendor Arbitrage (within character's cash!)
    budget_cap = max(cash_gold, 50000)  # At least 5g floor so broke alts still see starter ideas
    budget_flips = []
    for p in plans:
        if p.get('kind') not in ('flip', 'vendor'):
            continue
        if p.get('econProfit', p.get('profit', 0)) <= 0:
            continue
        if p['cost'] <= budget_cap:
            pname, pico, pqual, _, _, _, _, _ = _item_meta(p['id'])
            budget_flips.append(dict(
                kind=p['kind'], id=p['id'], name=pname, icon=pico, quality=pqual,
                qty=p.get('qty', 1), cost=p['cost'], profit=p['profit'],
                econProfit=p.get('econProfit', p['profit']), roi=p.get('roi', 0),
                gph=p.get('gph', 0), grade=p.get('grade', ''), dailySold=p.get('dailySold'),
                exit='卖店' if p.get('vendor') else '挂AH', affordable=p['cost'] <= cash_gold,
            ))
    budget_flips.sort(key=lambda x: (-x['econProfit'], -x['gph']))
    budget_flips = budget_flips[:10]

    # Profession leveling hints (any primary prof < 300)
    prof_level_hints = []
    for pk, pv in ch['profs'].items():
        if pk in PRIMARY_PROFS and pv['r'] < 300:
            prof_level_hints.append(dict(
                key=pk, name=PROF_KEY_TO_ZH.get(pk, pv['n']),
                slug=PROF_KEY_TO_LEVEL_SLUG.get(pk, pk),
                rank=pv['r'], max=pv['m'], gap=300 - pv['r'],
            ))

    bag_craft_total = sum(x['totalProfit'] for x in bag_craft_ops[:5])
    liquidate_total = sum(x['totalVal'] for x in sell_ah_cands[:15])

    top_actions = []
    if ready_cd_count > 0 and ready_cd_profit > 0:
        top_actions.append(f'{ready_cd_count} 项专业冷却已就绪，立即可赚约 {round(ready_cd_profit / 10000, 1)} 金')
    if bag_craft_ops:
        top_actions.append(f'背包/银行现有材料可直接加工 {len(bag_craft_ops)} 种配方，预计增利 {round(bag_craft_total / 10000, 1)} 金')
    if liquidate_total >= 10000:
        top_actions.append(f'未绑定高价值库存可直挂 AH 变现约 {round(liquidate_total / 10000, 1)} 金')
    if junk_val >= 2000:
        top_actions.append(f'清理灰色垃圾可直接卖店回血 {round(junk_val / 10000, 1)} 金')

    gold_recs = dict(
        summary=dict(
            readyCdCount=ready_cd_count,
            readyCdProfit=ready_cd_profit,
            bagCraftCount=len(bag_craft_ops),
            bagCraftProfit=bag_craft_total,
            liquidateCount=len(sell_ah_cands),
            liquidateTotal=liquidate_total,
            junkTotal=junk_val,
            cashGold=cash_gold,
            unscannedProfs=unscanned_profs,
            headlines=top_actions,
        ),
        cdOps=cd_ops,
        bagCraftOps=bag_craft_ops,
        bagLiquidateOps=dict(
            sellAh=sell_ah_cands[:15],
            vendorBetter=vendor_better[:10],
            junk=dict(count=len(junk_items), totalVal=junk_val, items=junk_items[:10]),
        ),
        profCraftKnown=prof_craft_known,
        profCraftLearn=prof_craft_learn,
        budgetFlips=budget_flips,
        profLevelHints=prof_level_hints,
    )

    # 7. Personalized Gear Upgrade Recommendations & Enchant Audit
    bis_data = hl.gear_bis(cls_u, active_spec, active_stage, book)
    bis_pre_data = hl.gear_bis(cls_u, active_spec, 'pre', book) if active_stage == 'p1' else bis_data

    main_eq = gear_resolved_map.get('main')
    main_is_2h = bool(main_eq and main_eq.get('invType') == 17)
    bis_main_2h = bool(bis_data['slots'].get('main') and bis_data['slots']['main'][0].get('invType') == 17)

    equipped_ids_all = {it['id'] for it in gear_resolved_map.values() if it}
    upgrade_slots: list[dict] = []
    buyable_upgrades: list[dict] = []
    bis_matched = 0

    for sk in halls.DISPLAY_SLOTS:
        # Skip offhand when spec is 2H and player uses 2H
        if sk == 'off' and bis_main_2h and (main_is_2h or not gear_resolved_map.get('off')):
            continue
        ranked = bis_data['slots'].get(sk) or []
        pre_ranked = bis_pre_data['slots'].get(sk) or []
        if not ranked:
            continue

        cur_it = gear_resolved_map.get(sk)
        cur_id = cur_it['id'] if cur_it else 0
        # Exclude paired unique ring/trinket already equipped in sibling slot
        sibling_id = 0
        if sk == 'finger1':
            sibling_id = (gear_resolved_map.get('finger2') or {}).get('id', 0)
        elif sk == 'finger2':
            sibling_id = (gear_resolved_map.get('finger1') or {}).get('id', 0)
        elif sk == 'trinket1':
            sibling_id = (gear_resolved_map.get('trinket2') or {}).get('id', 0)
        elif sk == 'trinket2':
            sibling_id = (gear_resolved_map.get('trinket1') or {}).get('id', 0)

        cur_rank = 0
        cur_score = 0.0
        for cand in ranked:
            if cand['id'] == cur_id:
                cur_rank = int(cand['rank'])
                cur_score = float(cand.get('score') or 0)
                break
        if cur_id > 0 and cur_rank == 0:
            # Check pre_ranked score if available
            for cand in pre_ranked:
                if cand['id'] == cur_id:
                    cur_score = float(cand.get('score') or 0)
                    break
            if cur_score <= 0:
                cur_score = _approx_item_score(cur_it, sdef['role'], ranked)

        # Pick best valid #1 target for this slot (not duplicate unique sibling)
        best_target = next((c for c in ranked if not (c['id'] == sibling_id and c.get('unique'))), ranked[0])
        best_score = float(best_target.get('score') or 0)
        score_gap = max(0.0, round(best_score - cur_score, 1))
        ilvl_gap = max(0, int(best_target.get('ilvl') or 0) - int((cur_it or {}).get('ilvl') or 0))

        if cur_id == best_target['id'] or cur_rank == 1:
            status = 'bis'
            bis_matched += 1
        elif 2 <= cur_rank <= 3:
            status = 'strong'
        elif cur_id == 0:
            status = 'empty'
        else:
            status = 'upgrade'

        # Gather up to 3 distinct upgrade candidates strictly better than current item
        cands_out: list[dict] = []
        seen_cids: set[int] = {cur_id}

        def _eligible_cand(c: dict) -> bool:
            if c['id'] in seen_cids:
                return False
            if c['id'] == sibling_id and (c.get('unique') or sk.startswith(('finger', 'trinket'))):
                return False
            if cur_rank > 0 and c.get('rank', 99) >= cur_rank and c in ranked:
                return False
            if cur_id > 0 and float(c.get('score') or 0) <= cur_score and c['id'] != best_target['id']:
                return False
            return True

        # Candidate A: Best immediately buyable / craftable AH upgrade
        buy_cand = None
        for pool in (ranked, pre_ranked):
            for c in pool:
                if _eligible_cand(c) and _is_ah_buyable_gear(c):
                    buy_cand = c
                    break
            if buy_cand:
                break
        if buy_cand:
            seen_cids.add(buy_cand['id'])
            ah_p = round(float(buy_cand['ahLow'])) if buy_cand.get('ahLow') else 0
            c_obj = dict(
                **buy_cand,
                recType='buy',
                recLabel='AH/制造直购' if ah_p > 0 else '专业制造',
                ahPrice=ah_p,
                affordable=bool(ah_p > 0 and ah_p <= cash_gold),
                deltaScore=round(max(0.0, float(buy_cand.get('score') or 0) - cur_score), 1),
            )
            cands_out.append(c_obj)
            if ah_p > 0 and status != 'bis':
                buyable_upgrades.append({**c_obj, 'slotKey': sk, 'slotLabel': halls.SLOT_LABELS[sk]})

        # Candidate B: Best Non-Raid / Dungeon / Quest stepping stone (when targeting P1 raid)
        if active_stage == 'p1':
            pre_cand = None
            for pool in (pre_ranked, ranked):
                for c in pool:
                    if _eligible_cand(c) and not _is_raid_source(c):
                        pre_cand = c
                        break
                if pre_cand:
                    break
            if pre_cand:
                seen_cids.add(pre_cand['id'])
                cands_out.append(dict(
                    **pre_cand,
                    recType='pre',
                    recLabel='团本前/副本',
                    ahPrice=round(float(pre_cand['ahLow'])) if pre_cand.get('ahLow') else 0,
                    affordable=bool(pre_cand.get('ahLow') and pre_cand['ahLow'] <= cash_gold),
                    deltaScore=round(max(0.0, float(pre_cand.get('score') or 0) - cur_score), 1),
                ))

        # Candidate C: Top BiS target for activeStage
        for c in ranked:
            if len(cands_out) >= 3:
                break
            if _eligible_cand(c):
                seen_cids.add(c['id'])
                cands_out.append(dict(
                    **c,
                    recType='bis',
                    recLabel=f"阶段 #{c['rank']} BiS",
                    ahPrice=round(float(c['ahLow'])) if c.get('ahLow') else 0,
                    affordable=bool(c.get('ahLow') and c['ahLow'] <= cash_gold),
                    deltaScore=round(max(0.0, float(c.get('score') or 0) - cur_score), 1),
                ))

        priority = score_gap + (1000.0 if status == 'empty' else 0.0) + ilvl_gap * 2.5
        if status == 'bis':
            priority = -1.0
        elif status == 'strong':
            priority *= 0.4

        upgrade_slots.append(dict(
            slot=sk,
            slotLabel=halls.SLOT_LABELS[sk],
            status=status,
            curItem=cur_it,
            curRank=cur_rank,
            curScore=round(cur_score, 1),
            bestScore=round(best_score, 1),
            scoreGap=score_gap,
            ilvlGap=ilvl_gap,
            priority=round(priority, 1),
            candidates=cands_out,
        ))

    upgrade_slots.sort(key=lambda x: (-x['priority'], halls.DISPLAY_SLOTS.index(x['slot'])))
    buyable_upgrades.sort(key=lambda x: (0 if x['affordable'] else 1, -x['deltaScore']))

    # Compare compatible enchants against the actual gear, even in a leveling stage.
    ench_audit: list[dict] = []
    missing_ench = subopt_ench = ok_ench = 0
    for sk in halls.DISPLAY_SLOTS:
        cur_slot = gear_slots_out.get(sk)
        if not cur_slot or sk not in gear_resolved_map:
            continue
        if sk == 'off' and main_is_2h:
            continue
        recommendation = enchants.recommend(hd, cdef, sdef, ch['lvl'], sk, cur_slot['item'],
                                            cat, book, vendors)
        if not recommendation:
            continue
        cur_eid = int(cur_slot.get('enchantId') or 0)
        choices = [recommendation['recEnchant'], *recommendation['altEnchants']]
        current = next((e for e in choices if e['enchantId'] == cur_eid), None)
        if cur_eid == 0:
            est = 'missing'
            missing_ench += 1
        elif current:
            est = 'ok'
            ok_ench += 1
            cur_slot.update(enchantName=current['name'], enchantEffect=current['effect'])
        else:
            est = 'suboptimal'
            subopt_ench += 1
        ench_audit.append(dict(
            slot=sk,
            slotLabel=halls.SLOT_LABELS[sk],
            itemName=cur_slot['item']['name'],
            itemId=cur_slot['item']['id'],
            itemIcon=cur_slot['item'].get('icon', 0),
            itemQuality=cur_slot['item'].get('quality', 1),
            status=est,
            curEnchantId=cur_eid,
            curEnchantName=cur_slot.get('enchantName', ''),
            curEnchantEffect=cur_slot.get('enchantEffect', ''),
            **recommendation,
        ))
    ench_audit.sort(key=lambda x: (0 if x['status'] == 'missing' else (1 if x['status'] == 'suboptimal' else 2)))

    gear_recs = dict(
        cls=cls_u,
        spec=active_spec,
        specName=sdef['name'],
        stage=active_stage,
        stageName=next((s['name'] for s in halls.STAGES if s['id'] == active_stage), active_stage),
        bisMatched=bis_matched,
        totalSlots=len(upgrade_slots),
        emptyCount=sum(1 for x in upgrade_slots if x['status'] == 'empty'),
        upgradeCount=sum(1 for x in upgrade_slots if x['status'] in ('empty', 'upgrade')),
        buyableNow=buyable_upgrades[:8],
        slots=upgrade_slots,
        enchants=dict(
            missingCount=missing_ench,
            suboptimalCount=subopt_ench,
            okCount=ok_ench,
            items=ench_audit,
        ),
    )

    # 7b. Stat Priority & WCL Top-10 Threshold Audit (same-basis equipped gear stats)
    stat_audit = _build_stat_audit(cls_u, sdef, ch['lvl'], gear_resolved_map, hd, learned_talents)
    if ch['lvl'] >= 60 and stat_audit['available']:
        short_cores = [x for x in stat_audit['items'] if x['isCore'] and x['status'] == 'short']
        if short_cores:
            sc0 = short_cores[0]
            gap_txt = f"{abs(sc0['diff']):.1f}%" if sc0['isPct'] else str(abs(sc0['diff']))
            top_actions.append(f"核心属性「{sc0['name']}」距团本前10基准差 {gap_txt}，建议优先补齐")

    # 8. Details Tab (Professions + Learned Recipes, Reputations, Currencies, Lockouts)
    profs_detail = []
    for pk, pv in sorted(ch['profs'].items(), key=lambda kv: (0 if kv[0] in PRIMARY_PROFS else 1, -kv[1]['r'], kv[0])):
        r_ids = ch['recipes'].get(pk) or []
        r_rows = []
        for sid in r_ids:
            rec = rec_by_spell.get(sid)
            sp_row = spells_db.get(sid)
            oid = rec['output'] if rec else (int(sp_row['crafted_item_id']) if sp_row else 0)
            oname, oico, oqual = '', 0, 1
            if oid > 0:
                oname, oico, oqual, _, _, _, _, _ = _item_meta(oid)
            r_rows.append(dict(
                spell=sid,
                name=(rec['title'] if rec else (sp_row['name'] if sp_row else f'配方 #{sid}')),
                outputId=oid,
                outputName=oname,
                icon=oico,
                quality=oqual,
                skill=rec['skill'] if rec else 0,
            ))
        r_rows.sort(key=lambda x: (-x['skill'], x['spell']))
        profs_detail.append(dict(
            key=pk,
            name=PROF_KEY_TO_ZH.get(pk, pv['n']),
            slug=PROF_KEY_TO_LEVEL_SLUG.get(pk, pk),
            rank=pv['r'],
            max=pv['m'],
            isPrimary=pk in PRIMARY_PROFS,
            scanned=pk in ch['recipes'],
            learnedCount=len(r_rows),
            learnedRecipes=r_rows,
        ))

    reps_detail = []
    for fid, rname, react, rcur, rmax in ch['reps']:
        pct = round(min(100.0, max(0.0, rcur * 100.0 / max(1, rmax))), 1)
        reps_detail.append(dict(
            id=fid, name=rname, reaction=react, reactionZh=REACTION_ZH.get(react, '中立'),
            cur=rcur, max=rmax, pct=pct,
        ))
    reps_detail.sort(key=lambda x: (-x['reaction'], -x['pct'], x['name']))

    lockouts_detail = []
    for lk in ch['lockouts']:
        rem = max(0, lk['resetAt'] - now_ts)
        lockouts_detail.append(dict(**lk, remSec=rem, active=rem > 0))
    lockouts_detail.sort(key=lambda x: (-x['raid'], x['remSec']))

    return dict(
        profile=dict(
            name=ch['name'],
            realm=ch['realm'],
            fac=ch['fac'],
            facZh=FACTION_ZH.get(ch['fac'], ch['fac'] or '未知阵营'),
            cls=cls_u,
            className=cdef['name'],
            classColor=cdef['color'],
            race=ch['race'],
            raceZh=ch['raceZh'],
            sex=ch['sex'],
            race3d=ch['race3d'],
            lvl=ch['lvl'],
            xp=ch['xp'],
            xpMax=ch['xpMax'],
            rested=ch['rested'],
            zone=ch['zone'],
            guild=ch['guild'],
            gold=cash_gold,
            played=ch['played'],
            exportedAt=ch['at'],
            addonVer=ch['ver'],
            detectedSpec=detected_spec,
            activeSpec=active_spec,
            activeSpecName=sdef['name'],
            activeRole=sdef['role'],
            defaultStage=default_stage,
            activeStage=active_stage,
            specs=[dict(id=s['id'], name=s['name'], role=s['role']) for s in halls.SPEC_DEFS[cls_u]],
            stages=halls.STAGES,
            cacheStatus=dict(
                bankAt=ch['bank']['at'],
                mailAt=ch['mail']['at'],
                ahAt=ch['auctions']['at'],
                recipeProfs=[PROF_KEY_TO_ZH.get(pk, pk) for pk in ch['recipes']],
            ),
        ),
        stats=dict(
            **ch['stats'],
            powerTypeZh=POWER_TYPE_ZH.get(ch['stats']['pt'], '能量'),
            avgIlvl=avg_ilvl,
            equippedCount=eq_cnt,
            epicCount=epic_cnt,
            rareCount=rare_cnt,
            totalGearArmor=total_gear_armor,
        ),
        talents=talents_out,
        gear=dict(
            slots=gear_slots_out,
            loadout3d=loadout3d,
            gigp1=gigp1_code,
            sets=active_sets,
        ),
        assets=assets_out,
        cooldowns=dict(
            readyCount=ready_cd_count,
            totalCount=len(cooldowns_list),
            readyProfitTotal=ready_cd_profit,
            items=cooldowns_list,
        ),
        goldRecs=gold_recs,
        gearRecs=gear_recs,
        statAudit=stat_audit,
        details=dict(
            profs=profs_detail,
            reps=reps_detail,
            currencies=[dict(id=c[0], name=c[1], qty=c[2]) for c in ch['currencies']],
            lockouts=lockouts_detail,
        ),
    )


# ---------- Built-in Sample Character (Genuine GVCHAR1 String) ----------

def make_sample_gvchar(hl: halls.Halls) -> str:
    """Build a realistic Lv 60 Horde Arms Warrior GVCHAR1 string for instant preview."""
    now_ts = int(time.time())
    # Pull real Warrior talent nodes from Halls so GIF2 mapping is 100% authentic
    tc = hl.talents_class('WARRIOR')
    trees = tc.get('trees') or []
    sample_talents = []
    # Pick first WCL Arms plan if available, else spend 31/20/0 across nodes
    arms_plan = next((p for p in (tc.get('plans') or []) if p.get('spec') == 'Arms' and p.get('gif2')), None)
    if arms_plan and trees:
        try:
            _, ranks_3 = halls.decode_gif2(arms_plan['gif2'], 'WARRIOR')
            for ti in range(min(3, len(trees))):
                nodes = trees[ti].get('nodes') or []
                for ni, rk in enumerate(ranks_3[ti]):
                    if rk > 0 and ni < len(nodes):
                        nd = nodes[ni]
                        sample_talents.append([ti + 1, nd['row'], nd['col'], rk, int(nd.get('spellId') or 0)])
        except Exception:
            sample_talents = []

    payload = {
        'v': 1,
        'ver': '1.0.0',
        'at': now_ts,
        'name': '铁血战魂',
        'realm': '无限服-一区',
        'fac': 'Horde',
        'cls': 'WARRIOR',
        'race': 'Orc',
        'sex': 2,
        'lvl': 60,
        'xp': 0,
        'xpMax': 0,
        'rested': 0,
        'zone': '奥格瑞玛',
        'guild': '金脉商行',
        'gold': 3864215,  # 386金 42银 15铜
        'played': 428600,
        'gear': {
            'head':     {'id': 12640, 'e': 2543, 'd': [96, 100]},  # 狮心头盔
            'neck':     {'id': 22340, 'e': 0},                     # 迅捷坠饰 (缺附魔!)
            'shoulder': {'id': 20212, 'e': 0, 'd': [75, 80]},      # 污染者的板甲护肩 (缺附魔!)
            'back':     {'id': 20068, 'e': 849},                   # 亡灵卫兵披风
            'chest':    {'id': 13944, 'e': 1891, 'd': [112, 120]}, # 墓碑胸甲 (待升级!)
            'wrist':    {'id': 13400, 'e': 0, 'd': [48, 50]},      # 虐待者臂铠 (缺附魔!)
            'hands':    {'id': 272095, 'e': 927, 'd': [50, 50]},   # 袭击者手甲
            'waist':    {'id': 20204, 'e': 0, 'd': [45, 45]},      # 污染者的板甲束带
            'legs':     {'id': 22672, 'e': 0, 'd': [95, 100]},     # 哨兵的板甲护腿 (缺附魔!)
            'feet':     {'id': 14616, 'e': 0, 'd': [62, 65]},      # 血链战靴 (缺附魔!)
            'finger1':  {'id': 12548, 'e': 0},                     # 麦格尼的意志
            'finger2':  {'id': 17713, 'e': 0},                     # 黑石戒指
            'trinket1': {'id': 13965, 'e': 0},                     # 黑手饰物
            'trinket2': {'id': 11815, 'e': 0},                     # 正义之手
            'main':     {'id': 13505, 'e': 1900, 'd': [115, 120]}, # 瑞文戴尔之剑 + 十字军
            'ranged':   {'id': 18323, 'e': 664},                   # 萨特强弓 + 狙击瞄准镜
        },
        'stats': {
            'hp': 4380, 'mp': 100, 'pt': 1,
            'str': 312, 'agi': 148, 'sta': 286, 'int': 41, 'spi': 56,
            'armor': 4920, 'ap': 915, 'rap': 245,
            'crit': 24.85, 'rcrit': 9.4, 'scrit': 3.5, 'sp': 0, 'heal': 0,
            'dodge': 6.82, 'parry': 9.15, 'block': 5.0,
            'res': [35, 15, 0, 10, 0],
        },
        'talents': sample_talents,
        'bags': {
            'items': [
                [14256, 6, 0],   # 恶魔布 x6 (月布材料齐!)
                [12359, 4, 0],   # 瑟银锭 x4
                [12363, 2, 0],   # 奥术水晶 x2 (奥金材料齐!)
                [248819, 1, 0],  # 邪能水晶 x1
                [251291, 1, 0],  # 沉重的瑟银锭 x1 (军团石材料齐!)
                [13465, 20, 0],  # 山鼠草 x20
                [13464, 20, 0],  # 黄金参 x20
                [14047, 40, 0],  # 符文布 x40
                [12811, 1, 0],   # 正义宝珠 x1
                [4865, 14, 0],   # 破烂的毛皮 x14 (灰色垃圾)
            ],
            'slots': 80,
            'free': 28,
        },
        'bank': {
            'items': [
                [13466, 18, 0],  # 瘟疫花 x18
                [13467, 16, 0],  # 冰盖草 x16
                [13468, 2, 0],   # 黑莲花 x2
                [12808, 4, 0],   # 死灵精华 x4
                [7078, 3, 0],    # 火焰精华 x3
                [12655, 5, 0],   # 魔化瑟银锭 x5
                [14342, 2, 0],   # 月布 x2 (库存高价!)
            ],
            'slots': 96,
            'free': 41,
            'at': now_ts - 1800,
        },
        'mail': {
            'items': [[12360, 1, 0]],  # 奥金锭 x1
            'gold': 425000,            # 42金50银
            'count': 2,
            'at': now_ts - 900,
        },
        'auctions': {
            'items': [[14342, 2, 285000, 260000, 32000]],
            'totalBuyout': 570000,
            'at': now_ts - 600,
        },
        'profs': {
            'alchemy':   {'r': 300, 'm': 300, 'n': '炼金术'},
            'tailoring': {'r': 300, 'm': 300, 'n': '裁缝'},
            'firstaid':  {'r': 300, 'm': 300, 'n': '急救'},
            'cooking':   {'r': 285, 'm': 300, 'n': '烹饪'},
        },
        'recipes': {
            'alchemy': [17187, 17563, 17559, 11479, 17573, 17571, 17556, 17553, 11457, 17552],
            'tailoring': [18560, 18401, 18402, 18445, 18455],
        },
        'cds': [
            {'k': 's', 'id': 18560,   'n': '月布',          'prof': 'tailoring', 'known': 1, 'readyAt': 0,             'dur': 342000},
            {'k': 's', 'id': 17187,   'n': '转化：奥金',    'prof': 'alchemy',   'known': 1, 'readyAt': 0,             'dur': 169200},
            {'k': 's', 'id': 1317279, 'n': '转化：军团石',  'prof': 'alchemy',   'known': 0, 'readyAt': 0,             'dur': 169200},
            {'k': 's', 'id': 17563,   'n': '转化：死灵化水', 'prof': 'alchemy',   'known': 1, 'readyAt': now_ts + 21400, 'dur': 82800},
        ],
        'reps': [
            [729, '霜狼氏族',   8, 1000, 1000],
            [529, '银色黎明',   7, 14200, 21000],
            [609, '塞纳里奥议会', 6, 7800, 12000],
            [576, '木喉要塞',   5, 4100, 6000],
            [76,  '奥格瑞玛',   7, 9200, 21000],
        ],
        'currencies': [],
        'lockouts': [
            {'n': '海加尔峰', 'id': 8419204, 'resetAt': now_ts + 172800, 'raid': 1, 'maxP': 20, 'killed': 4, 'total': 5, 'diff': '20人团队'},
            {'n': '奥妮克希亚的巢穴', 'id': 8419288, 'resetAt': now_ts + 86400, 'raid': 1, 'maxP': 20, 'killed': 1, 'total': 1, 'diff': '20人团队'},
        ],
    }
    return encode_gvchar(payload)
