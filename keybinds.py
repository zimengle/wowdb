"""Action Bar & Keybind Recommendation Engine + GVKEY1 / WTF / Macro Exporter for WoW Infinite (1.60.1).

Covers all 9 classes and all 28 canonical specs with ergonomic, muscle-memory-consistent
3-bar (36-slot) layouts, 3 keybind presets, verified 1.60.1 spell IDs & icons, practical
Chinese macros, and multi-channel in-game import (GVKEY1 addon string, native /run chat
script, and bindings-cache.wtf download).
"""
from __future__ import annotations

import base64
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import threading

import halls
from paths import BASE, CLIENT, DB

# ---------- Action Bar Definitions (WoW 1.60.1 Native Blizzard Mapping) ----------

BAR_DEFS = [
    dict(id=1, name='主动作条（Bar 1）', short='动作条 1', cmdPrefix='ACTIONBUTTON',
         slotBase=0, desc='高频核心循环、触发技、打断、位移、控场、主爆发与第一保命'),
    dict(id=2, name='左下动作条（Bar 2）', short='动作条 2', cmdPrefix='MULTIACTIONBAR1BUTTON',
         slotBase=60, desc='次级保命、驱散辅助、AOE、副循环、减速控场与急救大招'),
    dict(id=3, name='右下动作条（Bar 3）', short='动作条 3', cmdPrefix='MULTIACTIONBAR2BUTTON',
         slotBase=48, desc='常驻姿态/光环/图腾/Buff、爆发饰品、药水、召唤复活与坐骑'),
]

ROLE_META = {
    'core':      dict(label='核心循环', color='#f0b95b'),
    'burst':     dict(label='爆发大招', color='#ff6e5c'),
    'interrupt': dict(label='打断/嘲讽/急救', color='#ff9d42'),
    'mobility':  dict(label='位移/机动', color='#4fd6ff'),
    'cc':        dict(label='控场/减速', color='#c58cff'),
    'def':       dict(label='保命/减伤', color='#52d9af'),
    'aoe':       dict(label='AOE/群体', color='#ff84b8'),
    'dispel':    dict(label='驱散/辅助', color='#7ce87c'),
    'buff':      dict(label='Buff/形态/图腾', color='#7aa8ff'),
    'util':      dict(label='实用/饰品/坐骑', color='#9daec0'),
}

# 3 Ergonomic Keybind Presets (each maps bar 1..3 -> 12 WoW key tokens)
KEY_PRESETS = [
    dict(
        id='ergo',
        name='左手黄金区（推荐）',
        desc='解放 Q/E 作为高频技能键（A/D 设为左右平移），36 个键位全在左手舒适触达范围内，跨全职业保持一致肌肉记忆。',
        bars={
            1: ['1', '2', '3', '4', '5', 'Q', 'E', 'R', 'F', 'G', 'T', '`'],
            2: ['Z', 'X', 'C', 'V', 'SHIFT-1', 'SHIFT-2', 'SHIFT-3', 'SHIFT-4', 'SHIFT-Q', 'SHIFT-E', 'SHIFT-R', 'SHIFT-F'],
            3: ['ALT-1', 'ALT-2', 'ALT-3', 'ALT-4', 'ALT-Q', 'ALT-E', 'F1', 'F2', 'F3', 'F4', 'SHIFT-SPACE', 'SHIFT-G'],
        },
        strafeTip='建议在游戏按键设置中将 A / D 设为「向左平移 / 向右平移」，腾出 Q / E 放高频战斗技能。',
    ),
    dict(
        id='mouse',
        name='鼠标侧键流（M4/M5）',
        desc='将打断/位移或控场/爆发交给鼠标大拇指侧键（BUTTON4 / BUTTON5），大幅减轻左手按组合键压力，适合多技能职业。',
        bars={
            1: ['1', '2', '3', '4', '5', 'Q', 'E', 'R', 'F', 'BUTTON4', 'BUTTON5', '`'],
            2: ['Z', 'X', 'C', 'V', 'G', 'T', 'SHIFT-1', 'SHIFT-2', 'SHIFT-3', 'SHIFT-Q', 'SHIFT-E', 'CTRL-BUTTON4'],
            3: ['ALT-1', 'ALT-2', 'ALT-3', 'ALT-4', 'SHIFT-4', 'SHIFT-R', 'F1', 'F2', 'F3', 'F4', 'SHIFT-SPACE', 'CTRL-BUTTON5'],
        },
        strafeTip='BUTTON4 / BUTTON5 对应鼠标前后侧键；若侧键被系统占用，可在鼠标驱动中恢复默认前进/后退键。',
    ),
    dict(
        id='classic',
        name='保留 Q/E 平移（原版手型）',
        desc='完整保留原版 W/A/S/D + Q/E 移动习惯，使用 1–6、R/F/G/T/V/Z/X/C/` 与 Shift/Alt 组合覆盖全部核心技能。',
        bars={
            1: ['1', '2', '3', '4', '5', '6', 'R', 'F', 'G', 'T', 'V', '`'],
            2: ['Z', 'X', 'C', 'SHIFT-1', 'SHIFT-2', 'SHIFT-3', 'SHIFT-4', 'SHIFT-5', 'SHIFT-R', 'SHIFT-F', 'SHIFT-G', 'SHIFT-T'],
            3: ['ALT-1', 'ALT-2', 'ALT-3', 'ALT-4', 'ALT-R', 'ALT-F', 'F1', 'F2', 'F3', 'F4', 'SHIFT-SPACE', 'CTRL-1'],
        },
        strafeTip='无需改动 Q/E 平移习惯，上手零适应成本；熟练后可随时切换到「左手黄金区」。',
    ),
]
PRESET_BY_ID = {p['id']: p for p in KEY_PRESETS}

# Muscle-memory rules displayed to the user
MUSCLE_MEMORY_RULES = [
    dict(keys='1 · 2 · 3 · 4', role='core', title='核心常规循环', desc='最常按的填充/主力输出或主治疗放食指到无名指自然落点，久刷不累手'),
    dict(keys='5 · Q · E', role='core', title='高频瞬发与触发', desc='斩杀、核心触发技（压制/复仇/飞弹/冰枪/猛禽）、高优先级瞬发衔接'),
    dict(keys='R', role='interrupt', title='全职业统一：打断 / 嘲讽 / 救急', desc='拳击、反制、脚踢、震击、嘲讽、瞬发救急治疗，食指一伸立刻反应'),
    dict(keys='F', role='mobility', title='全职业统一：位移 / 机动 / 脱仇', desc='冲锋、拦截、闪现、疾跑、假死、自由祝福、野性冲锋、渐隐'),
    dict(keys='G', role='cc', title='全职业统一：核心控场 / 昏迷', desc='制裁、变羊、恐惧、肾击、驱散射击、冰环、重击、心灵尖啸'),
    dict(keys='T', role='burst', title='全职业统一：核心爆发大招', desc='鲁莽、死亡之愿、剑刃乱舞、狂野怒火、奥术强化、燃烧、能量灌注、狂暴'),
    dict(keys='`（波浪号）', role='def', title='全职业统一：第一保命底牌', desc='盾墙、无敌、冰箱、闪避、威慑、树皮术、真言术：盾，左手一抬即按'),
    dict(keys='Z · X · C · V', role='aoe', title='副保命 · 驱散 · AOE', desc='Z/X 放二段保命，C 统一放驱散/战吼/生命分流，V 统一放核心 AOE 技能'),
    dict(keys='Alt+1~4 · F1~F4 · Shift+Space', role='buff', title='姿态 / Buff / 坐骑', desc='Alt+1~4 放姿态光环图腾与常驻 Buff，Alt+Q/E 放饰品药水，Shift+Space 全职业统一上马/跑路'),
]


def _slot(name: str, role: str, tip: str, *, spell_id: int = 0, macro_name: str = '', macro_body: str = '',
          kind: str = 'spell', fallback_icon: int = 0) -> dict:
    return dict(
        name=name, role=role, tip=tip, spellId=spell_id,
        macroName=macro_name, macroBody=macro_body, kind=kind, fallbackIcon=fallback_icon,
    )


def _trinket_slot(tip: str = '一键同步开启饰品栏 13/14 爆发') -> dict:
    return _slot(
        '饰品爆发', 'util', tip, kind='macro', fallback_icon=134400,
        macro_name='GV饰品爆发',
        macro_body='#showtooltip\n/use 13\n/use 14',
    )


def _potion_slot(name: str = '生命/法力药水', tip: str = '预留大红/大蓝/糖/绷带急救药水格') -> dict:
    return _slot(name, 'util', tip, kind='util', fallback_icon=134831)


def _mount_slot(name: str = '坐骑 / 跑路', spell_id: int = 0, tip: str = '全职业统一 Shift+Space 上马或切加速形态') -> dict:
    return _slot(name, 'util', tip, spell_id=spell_id, kind='spell' if spell_id else 'util', fallback_icon=132261)


def _mark_slot(tip: str = '一键给当前目标标记骷髅，方便集火') -> dict:
    return _slot(
        '目标标记(骷髅)', 'util', tip, kind='macro', fallback_icon=132212,
        macro_name='GV标骷髅',
        macro_body='/script SetRaidTarget("target", 8)',
    )


def _fury_keys(preset: str) -> dict[int, list[str]]:
    # Keep the rotation and stance controls on fixed bars 2 and 3.
    # Only change the keys needed for thumb buttons or Q/E strafing.
    # 鲁莽挥击 / 乘胜追击 / 破胆怒吼 / 刺耳怒吼
    utility = {
        'ergo': ['V', 'SHIFT-4', 'G', 'SHIFT-G'],
        'mouse': ['F', 'V', 'G', 'SHIFT-G'],
        'classic': ['SHIFT-4', 'SHIFT-5', 'SHIFT-G', 'SHIFT-R'],
    }[preset]
    finish = ['V', 'G'] if preset == 'classic' else ['E', 'Q']
    reaction = ['BUTTON4', 'BUTTON5'] if preset == 'mouse' else ['R', 'F']
    return {
        1: ['5', *utility, 'T', 'SHIFT-T', 'SHIFT-F', 'SHIFT-V', 'CTRL-G', 'ALT-5', 'ALT-G'],
        2: ['1', '2', '3', '4', *finish, *reaction, '`', 'X', 'C', 'Z'],
        3: ['ALT-1', 'ALT-2', 'R' if preset == 'mouse' else 'SHIFT-2', 'ALT-4', 'SHIFT-Z', 'SHIFT-X',
            'ALT-3', 'SHIFT-1', 'SHIFT-3', 'ALT-X', 'SHIFT-SPACE', 'SHIFT-C'],
    }


# ---------- All 28 Canonical Specs Across All 9 Classes (WoW Infinite 1.60.1) ----------
# Each spec defines:
#   summary: ergonomic design notes
#   stanceNote: optional stance/form paging note
#   bars: { 1: [12 slots], 2: [12 slots], 3: [12 slots] }

SPEC_LAYOUTS: dict[str, dict[str, dict]] = {
    # ==================== 1. WARRIOR 战士 ====================
    'WARRIOR': {
        'Arms': dict(
            summary='武器战核心是「致死打击 + 压制 + 猛击/穿刺打击 + 斩杀」，1–5 顺手衔接普攻节奏；Q 放顺劈/旋风多目标切换，E 放高优先穿刺打击，R 宏整合拳击/盾击打断，F 脱战冲锋/战斗拦截一体的经典手势。',
            stanceNote='战士主动作条（Bar 1）会随战斗/防御/狂暴姿态自动翻页：导入时请先切到常用战斗姿态，或直接搭配 Bar 2/3 的不翻页姿态宏使用。',
            bars={
                1: [
                    _slot('致死打击', 'core', '武器核心主力技，卡 CD 使用并附带减治疗', macro_name='GV致死', macro_body='#showtooltip 致死打击\n/startattack\n/cast 致死打击'),
                    _slot('压制', 'core', '目标闪避立刻点亮，极高暴击收益（切战斗姿态）', macro_name='GV压制', macro_body='#showtooltip 压制\n/startattack\n/cast [nostance:1] 战斗姿态; 压制'),
                    _slot('猛击', 'core', '紧贴平砍落地后施放，高怒气泄怒主力'),
                    _slot('撕裂', 'core', '保持流血持续伤害，长血量目标优先挂满'),
                    _slot('斩杀', 'core', '目标血量低于 20% 倾泻全部怒气收尾'),
                    _slot('旋风斩', 'aoe', '切狂暴姿态近身顺发 AOE，双目标以上极强', macro_name='GV旋风', macro_body='#showtooltip 旋风斩\n/startattack\n/cast [nostance:3] 狂暴姿态; 旋风斩'),
                    _slot('穿刺打击', 'core', '无限服武器系新技：对巨人/龙类优先于猛击施放', spell_id=1310222),
                    _slot('拳击', 'interrupt', '统一 R 键打断施法；持盾自动用盾击', macro_name='GV打断', macro_body='#showtooltip\n/stopcasting\n/cast [stance:3] 拳击; [equipped:盾牌] 盾击; 狂暴姿态'),
                    _slot('冲锋', 'mobility', '统一 F 键：脱战冲锋，战斗中自动切狂暴姿态拦截', macro_name='GV冲锋拦截', macro_body='#showtooltip [combat] 拦截; 冲锋\n/startattack\n/cast [combat,nostance:3] 狂暴姿态\n/cast [combat] 拦截; 冲锋'),
                    _slot('破胆怒吼', 'cc', '统一 G 键群体恐惧控场（先停手防打醒）', macro_name='GV破胆', macro_body='#showtooltip 破胆怒吼\n/stopattack\n/cast 破胆怒吼'),
                    _slot('横扫攻击', 'burst', '统一 T 键武器核心双目标爆发，接旋风斩/致死伤害爆炸'),
                    _slot('狂暴之怒', 'def', '统一 ` 键秒解恐惧并获取受击怒气', macro_name='GV狂暴之怒', macro_body='#showtooltip 狂暴之怒\n/cast [nostance:3] 狂暴姿态\n/cast 狂暴之怒'),
                ],
                2: [
                    _slot('盾墙', 'def', '紧急 60% 高额减伤保命底牌'),
                    _slot('反击风暴', 'def', '被多只近战围殴时开启，反伤极高'),
                    _slot('战斗怒吼', 'dispel', '统一 C 键全程保持攻强团队 Buff'),
                    _slot('顺劈斩', 'aoe', '统一 V 键多目标泄怒替代英勇打击'),
                    _slot('英勇打击', 'core', '单体怒气溢出（>60 怒）时排队泄怒'),
                    _slot('破甲攻击', 'core', '团本开怪帮叠 5 层破甲，显著提升全团物理输出'),
                    _slot('乘胜追击', 'core', '无限服击杀后免费回血斩击，练级刷怪神技', spell_id=402927),
                    _slot('鲁莽挥击', 'burst', '无限服狂怒/武器爆发顺发技，CD 好即打', spell_id=1329555),
                    _slot('断筋', 'cc', '黏人减速并可高怒气触发风怒/乱舞'),
                    _slot('雷霆一击', 'aoe', '大幅降低敌人攻速，保命与群拉实用'),
                    _slot('血性狂暴', 'burst', '战斗前或断怒时瞬间补充怒气'),
                    _slot('鲁莽', 'burst', '15 秒 100% 暴击爆发大招（注意增伤风险）'),
                ],
                3: [
                    _slot('战斗姿态', 'buff', '日常输出与压制/冲锋姿态'),
                    _slot('防御姿态', 'buff', '减伤、嘲讽与紧急切盾救场'),
                    _slot('狂暴姿态', 'buff', '暴击加成、旋风斩、拦截与拳击姿态'),
                    _slot('挫志怒吼', 'buff', '降低周围敌人近战攻强，减轻坦克压力'),
                    _trinket_slot('开启爆发饰品配横扫/鲁莽'),
                    _potion_slot('强效怒气/大红药水', '放强效怒气药水或特效治疗药水'),
                    _slot('缴械', 'cc', '鼠标指向优先缴械敌方近战武器', macro_name='GV缴械', macro_body='#showtooltip 缴械\n/cast [@mouseover,harm,nodead][] 缴械'),
                    _slot('嘲讽', 'interrupt', '应急副坦接怪，支持鼠标指向嘲讽', macro_name='GV嘲讽', macro_body='#showtooltip 嘲讽\n/cast [nostance:2] 防御姿态\n/cast [@mouseover,harm,nodead][] 嘲讽'),
                    _slot('射击', 'util', '远程引怪开怪拉距离'),
                    _slot('绷带 / 食物', 'util', '脱战快速恢复，减少停顿', kind='util', fallback_icon=133685),
                    _mount_slot(),
                    _mark_slot(),
                ],
            },
        ),
        'Fury': dict(
            summary='单体和多目标都用嗜血、旋风斩。怒气有余再排下一刀，单体用英勇打击，多目标换顺劈斩。进入斩杀期，优先把怒气留给斩杀。',
            stanceNote='脱战切到狂暴姿态再导入，勾选按键、技能和配套宏。冲锋后可先打嗜血，再用旋风斩宏切回狂暴姿态。需要切姿态时，切好后再按一次。',
            keys={preset: _fury_keys(preset) for preset in ('ergo', 'mouse', 'classic')},
            strafeTips={
                'mouse': '侧键 M4 / M5 对应 BUTTON4 / BUTTON5。Q / E 已分配技能，建议把 A / D 设为左右平移。',
                'classic': '本方案不占用 Q / E。若之前导入过其他方案，请在游戏里确认 Q / E 仍绑定左右平移。',
            },
            barDescriptions={
                1: '随姿态翻页 · 狂暴姿态下的爆发、控场和辅助技能',
                2: '固定 · 输出、打断、冲锋和回怒，切姿态后键位不变',
                3: '固定 · 姿态、压制、应急防御和消耗品',
            },
            bars={
                1: [
                    _slot('破甲攻击', 'core', '团队分配你叠破甲时使用，留意仇恨'),
                    _slot('鲁莽挥击', 'burst', '点出天赋后使用，让接下来的近战攻击额外回怒', spell_id=1329555),
                    _slot('乘胜追击', 'core', '击杀后亮起时使用，打伤害并回血', spell_id=402927),
                    _slot('破胆怒吼', 'cc', '群恐前停止普攻，避免立刻打醒目标', macro_name='GV破胆', macro_body='#showtooltip 破胆怒吼\n/stopattack\n/cast 破胆怒吼'),
                    _slot('刺耳怒吼', 'cc', '点出天赋后可减速周围敌人'),
                    _slot('死亡之愿', 'burst', '提高物理伤害并免疫恐惧，注意额外承伤'),
                    _slot('鲁莽', 'burst', '留给需要集中爆发的阶段，注意额外承伤'),
                    _trinket_slot('独立开启可用饰品，按战斗节奏配合死亡之愿'),
                    _slot('猛击', 'core', '需要站定读条，移动中优先用瞬发技能', spell_id=1310200),
                    _slot('挑战怒吼', 'interrupt', '紧急群嘲，接怪前先确认自己能扛住'),
                    _slot('投掷', 'util', '装备投掷武器时远程引怪，使用弓枪时换成对应的射击技能', spell_id=2764),
                    _mark_slot(),
                ],
                2: [
                    _slot('嗜血', 'core', '贴身后开启普攻并打嗜血，不强制切姿态', macro_name='GV嗜血', macro_body='#showtooltip 嗜血\n/startattack\n/cast 嗜血'),
                    _slot('旋风斩', 'core', '单体和群体都用。冲锋或压制后，先切回狂暴姿态，再按一次出招', macro_name='GV旋风', macro_body='#showtooltip 旋风斩\n/startattack\n/cast [nostance:3] 狂暴姿态; 旋风斩'),
                    _slot('英勇打击', 'core', '单体泄怒，替换下一次普攻。怒气紧张时留给嗜血和旋风斩'),
                    _slot('顺劈斩', 'aoe', '多目标时替代英勇打击，附近有受控目标时慎用'),
                    _slot('斩杀', 'core', '目标生命值低于 20% 时收尾，减少英勇打击和顺劈斩'),
                    _slot('断筋', 'cc', '单体减速，追击时贴住目标'),
                    _slot('拳击', 'interrupt', '狂暴姿态直接拳击，其他姿态持盾用盾击，双持则先切狂暴再按一次', macro_name='GV打断', macro_body='#showtooltip\n/stopcasting\n/cast [stance:3] 拳击; [equipped:盾牌] 盾击; 狂暴姿态'),
                    _slot('拦截', 'mobility', '脱战冲锋，战斗中拦截。若先切了姿态，再按一次突进', macro_name='GV狂怒突进', macro_body='#showtooltip [combat] 拦截; 冲锋\n/cast [nocombat,nostance:1] 战斗姿态; [nocombat] 冲锋; [nostance:3] 狂暴姿态; 拦截'),
                    _slot('狂暴之怒', 'def', '解恐惧或提前免疫恐惧，必要时先切狂暴姿态', macro_name='GV狂暴之怒', macro_body='#showtooltip 狂暴之怒\n/cast [nostance:3] 狂暴姿态\n/cast 狂暴之怒'),
                    _slot('血性狂暴', 'burst', '消耗生命补怒，起手缺怒或断怒时使用'),
                    _slot('战斗怒吼', 'buff', '开怪后记得补吼，维持队伍攻强加成'),
                    _slot('狂暴姿态', 'buff', '冲锋、压制或临时接怪后回到输出姿态，切换前留意怒气损失'),
                ],
                3: [
                    _slot('战斗姿态', 'buff', '冲锋、压制、反击风暴使用的姿态'),
                    _slot('防御姿态', 'buff', '临时接怪、缴械或持盾防御'),
                    _slot('压制', 'core', '敌人躲闪后，低怒时切战斗姿态，再按一次压制', macro_name='GV压制', macro_body='#showtooltip 压制\n/startattack\n/cast [nostance:1] 战斗姿态; 压制'),
                    _slot('嘲讽', 'interrupt', '应急接怪，优先嘲讽鼠标指向的敌人', macro_name='GV嘲讽', macro_body='#showtooltip 嘲讽\n/cast [nostance:2] 防御姿态\n/cast [@mouseover,harm,nodead][] 嘲讽'),
                    _slot('盾墙', 'def', '需要先装备盾牌并切到防御姿态，不会自动换装'),
                    _potion_slot('强效怒气/自由行动药水', '手动放入常用药水'),
                    _slot('反击风暴', 'def', '战斗姿态下应对正面的近战围攻'),
                    _slot('缴械', 'cc', '防御姿态下缴械近战敌人'),
                    _slot('雷霆一击', 'aoe', '战斗姿态下降低附近敌人的攻击速度'),
                    _slot('绷带 / 食物', 'util', '手动放入绷带或食物', kind='util', fallback_icon=133685),
                    _mount_slot(tip='手动放入常用坐骑'),
                    _slot('挫志怒吼', 'cc', '降低周围敌人的近战攻击强度'),
                ],
            },
        ),
        'Protection': dict(
            summary='防战的核心节奏是「盾牌猛击 + 复仇 + 破甲 + 盾牌格挡」无缝循环：1–4 稳仇恨，Q 放超高频盾牌格挡（减伤+触发复仇），E 放英勇打击不占 GCD 泄怒，R/F/G/T/` 全防御反应键抬手即按。',
            stanceNote='防战常驻防御姿态（Bar 1 对应防御姿态页）；宏已兼顾鼠标指向嘲讽与顺手切姿态冲锋。',
            bars={
                1: [
                    _slot('盾牌猛击', 'core', '防战最高单次仇恨技能，卡 CD 必放', macro_name='GV盾猛', macro_body='#showtooltip 盾牌猛击\n/startattack\n/cast 盾牌猛击'),
                    _slot('复仇', 'core', '低怒超高仇恨，格挡/闪避后亮起立刻按', macro_name='GV复仇', macro_body='#showtooltip 复仇\n/startattack\n/cast 复仇'),
                    _slot('破甲攻击', 'core', '常规填充叠满 5 层破甲并稳固仇恨'),
                    _slot('雷霆一击', 'aoe', '无限服群体稳仇恨 + 降低敌人攻速核心技'),
                    _slot('挫志怒吼', 'core', '稳定降低所有近战怪攻强并制造群体仇恨'),
                    _slot('盾牌格挡', 'def', '极高频 Q 键：吃掉碾压暴击并稳定触发复仇'),
                    _slot('英勇打击', 'core', '高怒气（>35 怒）不占 GCD 同步倾泻仇恨'),
                    _slot('嘲讽', 'interrupt', '统一 R 键鼠标指向优先秒嘲 OT 目标', macro_name='GV指向嘲讽', macro_body='#showtooltip 嘲讽\n/cast [@mouseover,harm,nodead][] 嘲讽'),
                    _slot('冲锋', 'mobility', '统一 F 键脱战切战斗冲锋，战斗切狂暴拦截', macro_name='GV冲锋拦截', macro_body='#showtooltip [combat] 拦截; 冲锋\n/startattack\n/cast [nocombat,nostance:1] 战斗姿态\n/cast [combat,nostance:3] 狂暴姿态\n/cast [combat] 拦截; 冲锋'),
                    _slot('震荡猛击', 'cc', '统一 G 键 5 秒强控眩晕，打断危险读条或救奶'),
                    _slot('破釜沉舟', 'burst', '统一 T 键危急瞬间提升 30% 血量上限救命'),
                    _slot('盾墙', 'def', '统一 ` 键 60% 高额减伤大招'),
                ],
                2: [
                    _slot('血性狂暴', 'burst', '开怪前攒怒气，同时产生初始群体仇恨'),
                    _slot('狂暴之怒', 'def', '提前解恐惧或免疫恐惧机制（需切狂暴再切回防御）'),
                    _slot('战斗怒吼', 'dispel', '统一 C 键保持攻强 Buff 并提供全队群仇'),
                    _slot('顺劈斩', 'aoe', '统一 V 键多目标泄怒稳群拉'),
                    _slot('盾击', 'interrupt', '防御姿态直接打断敌人关键施法', macro_name='GV盾击', macro_body='#showtooltip 盾击\n/stopcasting\n/cast 盾击'),
                    _slot('惩戒痛击', 'interrupt', '嘲讽抵抗时的 6 秒单体备用嘲讽'),
                    _slot('挑战怒吼', 'interrupt', '群体 6 秒强制嘲讽救场底牌'),
                    _slot('缴械', 'cc', '大幅降低人形物理怪伤害'),
                    _slot('破胆怒吼', 'cc', '紧急恐惧群怪缓解治疗压力'),
                    _slot('撕裂', 'core', '仇恨稳固后补流血伤害'),
                    _slot('反击风暴', 'def', '五人本群拉爆发仇恨与伤害'),
                    _slot('斩杀', 'core', 'Boss 斩杀期视情况辅助收尾'),
                ],
                3: [
                    _slot('防御姿态', 'buff', '防战核心常驻姿态（高仇恨 + 10% 减伤）'),
                    _slot('战斗姿态', 'buff', '冲锋与惩戒痛击姿态'),
                    _slot('狂暴姿态', 'buff', '解恐惧切狂暴之怒或拦截姿态'),
                    _slot('射击', 'util', '远程弓/枪/投掷安全卡视角引怪'),
                    _trinket_slot('开启生存或仇恨主动饰品'),
                    _potion_slot('强效石盾/大红药水', '团本高压期吃强效石盾药水或特效治疗药水'),
                    _slot('绷带 / 食物', 'util', '战斗间隙补给', kind='util', fallback_icon=133685),
                    _slot('鲁莽', 'burst', '极少数抢仇恨爆发场景'),
                    _slot('拳击', 'interrupt', '狂暴姿态打断备用'),
                    _slot('乘胜追击', 'core', '五人本击杀回血续航', spell_id=402927),
                    _mount_slot(),
                    _mark_slot('坦克开怪前一键标骷髅集火'),
                ],
            },
        ),
    },

    # ==================== 2. PALADIN 圣骑士 ====================
    'PALADIN': {
        'Holy': dict(
            summary='奶骑核心在 1–4 顺手覆盖「圣光闪现 / 圣光术 / 神圣震击 / 圣光守望」，R 放极速瞬发神圣震击或自由/保护应急，C 统一清洁术驱散（支持鼠标指向），` 无敌保命，团队祝福与光环整齐收在动作条 3。',
            bars={
                1: [
                    _slot('圣光闪现', 'core', '20 级起最省蓝主力填充治疗（支持鼠标指向）', macro_name='GV圣闪', macro_body='#showtooltip 圣光闪现\n/cast [@mouseover,help,nodead][] 圣光闪现'),
                    _slot('圣光术', 'core', '大额抬血主力，配合圣光灌注触发极速读条', macro_name='GV圣光', macro_body='#showtooltip 圣光术\n/cast [@mouseover,help,nodead][] 圣光术'),
                    _slot('神圣震击', 'core', '瞬发救急治疗或配合圣光守望打团血', macro_name='GV震击', macro_body='#showtooltip 神圣震击\n/cast [@mouseover,help,nodead][] 神圣震击'),
                    _slot('圣光守望', 'core', '无限服奶骑核心群疗技，后接神圣震击抬团血', spell_id=1311595),
                    _slot('审判', 'core', '卡 CD 审判智慧/光明回蓝回血'),
                    _slot('智慧圣印', 'core', '平砍或审判后为团队/自己持续回蓝'),
                    _slot('保护祝福', 'def', '给 OT 的布甲/治疗秒套 10 秒物理免疫', macro_name='GV保护', macro_body='#showtooltip 保护祝福\n/cast [@mouseover,help,nodead][] 保护祝福'),
                    _slot('圣疗术', 'interrupt', '统一 R 键瞬发 100% 抬满危急坦克血线', macro_name='GV圣疗', macro_body='#showtooltip 圣疗术\n/cast [@mouseover,help,nodead][] 圣疗术'),
                    _slot('自由祝福', 'mobility', '统一 F 键秒解定身减速，自己或指向队友', macro_name='GV自由', macro_body='#showtooltip 自由祝福\n/cast [@mouseover,help,nodead][] 自由祝福'),
                    _slot('制裁之锤', 'cc', '统一 G 键 6 秒强力昏迷打断与自保'),
                    _slot('神恩术', 'burst', '统一 T 键下一个圣光术/神圣震击 100% 暴击'),
                    _slot('圣盾术', 'def', '统一 ` 键 12 秒无敌气泡保命'),
                ],
                2: [
                    _slot('牺牲祝福', 'def', '分担坦克伤害或破除自身羊/控场', macro_name='GV牺牲', macro_body='#showtooltip 牺牲祝福\n/cast [@mouseover,help,nodead][] 牺牲祝福'),
                    _slot('圣光誓约', 'burst', '无限服神圣系强力治疗辅助天赋技', spell_id=1328548),
                    _slot('清洁术', 'dispel', '统一 C 键秒驱魔法/中毒/疾病（指向优先）', macro_name='GV清洁', macro_body='#showtooltip 清洁术\n/cast [@mouseover,help,nodead][] 清洁术'),
                    _slot('奉献', 'aoe', '统一 V 键补伤害或破隐'),
                    _slot('光明圣印', 'core', '给 Boss 审判光明圣印让近战攻击回血'),
                    _slot('神圣打击', 'core', '近战补伤害/触发圣印效果'),
                    _slot('愤怒之锤', 'core', '20% 血量以下远程补刀斩杀'),
                    _slot('驱邪术', 'core', '对亡灵/恶魔瞬发高额神圣伤害'),
                    _slot('超度亡灵', 'cc', '恐惧亡灵怪物紧急控场'),
                    _slot('神圣愤怒', 'aoe', '亡灵/恶魔群体神圣爆发'),
                    _slot('神圣干涉', 'def', '团灭时献祭自己保复活职业省跑尸'),
                    _slot('圣佑术', 'def', '低等级或无敌 CD 时的备选物理免疫'),
                ],
                3: [
                    _slot('专注光环', 'buff', '减少施法打退 35%，奶骑常驻光环'),
                    _slot('虔诚光环', 'buff', '全队护甲光环，减轻坦克物理伤害'),
                    _slot('强效智慧祝福', 'buff', '给法系与治疗补群体回蓝祝福'),
                    _slot('强效王者祝福', 'buff', '全属性 10% 核心团队祝福'),
                    _trinket_slot('治疗爆发饰品/恢复宝石'),
                    _potion_slot('特效法力药水 / 黑暗符文', '团本续航大蓝与符文'),
                    _slot('强效力量祝福', 'buff', '给物理职业补攻强祝福'),
                    _slot('光明祝福', 'buff', '大幅强化坦克身上的圣光术/圣闪治疗量', spell_id=26650),
                    _slot('救赎', 'util', '脱战复活阵亡队友'),
                    _slot('智慧祝福', 'buff', '单体精准补祝福'),
                    _mount_slot('召唤战马', spell_id=23214, tip='Shift+Space 直接召唤圣骑士专属战马'),
                    _mark_slot(),
                ],
            },
        ),
        'Protection': dict(
            summary='防骑在无限服手感极佳：「正义之锤 + 神圣之盾 + 审判 + 奉献」排在 1–4，Q 放高频神圣打击，E 放驱邪/神圣震击，R 放迅捷审判重置仇恨，T 放无限服专属强盾「圣殿骑士壁垒」，稳如磐石。',
            bars={
                1: [
                    _slot('正义之锤', 'core', '无限服防骑核心顺劈仇恨技，卡 CD 使用', spell_id=407632),
                    _slot('审判', 'core', '核心单体爆发仇恨与回蓝/怒气触发', macro_name='GV审判', macro_body='#showtooltip 审判\n/startattack\n/cast 审判'),
                    _slot('神圣之盾', 'core', '大幅提高格挡率并对攻击者造成神圣反伤仇恨'),
                    _slot('奉献', 'aoe', '防骑群拉定海神针，多目标第一优先级'),
                    _slot('神圣打击', 'core', '短 CD 额外武器神圣伤害，稳固单体仇恨'),
                    _slot('愤怒圣印', 'core', '开怪前挂好并全程保持的高仇恨核心圣印', spell_id=20423),
                    _slot('神圣震击', 'core', '远程瞬发抢仇恨或自抬血线'),
                    _slot('迅捷审判', 'interrupt', '统一 R 键重置审判冷却，爆发抢仇恨或急嘲', spell_id=1310994),
                    _slot('自由祝福', 'mobility', '统一 F 键解减速/定身快速带位拉怪'),
                    _slot('制裁之锤', 'cc', '统一 G 键 6 秒昏迷打断施法怪'),
                    _slot('圣殿骑士壁垒', 'burst', '统一 T 键无限服防骑核心大减伤：8 秒等额血量护盾', spell_id=1311015),
                    _slot('圣疗术', 'def', '统一 ` 键危机瞬间自抬满血并加护甲'),
                ],
                2: [
                    _slot('圣盾术', 'def', '消高层危险 Debuff（注意会瞬清仇恨，需秒点取消）'),
                    _slot('保护祝福', 'def', '给 OT 治疗或脆皮秒套物理免疫'),
                    _slot('清洁术', 'dispel', '统一 C 键自驱或帮队友驱散魔法/毒/疾病'),
                    _slot('神圣愤怒', 'aoe', '统一 V 键亡灵/恶魔强力群体爆发仇恨'),
                    _slot('驱邪术', 'core', '远程开怪或对亡灵/恶魔高仇恨瞬发'),
                    _slot('愤怒之锤', 'core', '远程斩杀补刀或拉残血逃跑怪'),
                    _slot('智慧圣印', 'core', '省蓝阶段挂智慧圣印平砍回蓝'),
                    _slot('光明圣印', 'core', '高压掉血时自回血续航'),
                    _slot('牺牲祝福', 'def', '帮副坦分担伤害'),
                    _slot('圣光闪现', 'core', '空档期快速自奶'),
                    _slot('真理之音', 'burst', '无限服防骑强力辅助爆发技', spell_id=1310897),
                    _slot('圣光术', 'core', '大额回血'),
                ],
                3: [
                    _slot('正义之怒', 'buff', '防骑核心仇恨光环，进本必开且全程不断'),
                    _slot('虔诚光环', 'buff', '高护甲减伤常驻光环'),
                    _slot('惩罚光环', 'buff', '群拉小怪提供额外神圣反伤仇恨'),
                    _slot('强效王者祝福', 'buff', '全属性提升血量与三围'),
                    _trinket_slot('开减伤或法伤仇恨饰品'),
                    _potion_slot('特效法力/强效石盾药水', '防骑续航大蓝或高压石盾'),
                    _slot('强效智慧祝福', 'buff', '保持回蓝不断档'),
                    _slot('强效力量祝福', 'buff', '团队物理攻强祝福'),
                    _slot('救赎', 'util', '战后复活队友'),
                    _slot('超度亡灵', 'cc', '亡灵控场'),
                    _mount_slot('召唤战马', spell_id=23214),
                    _mark_slot('坦克一键标骷髅集火'),
                ],
            },
        ),
        'Retribution': dict(
            summary='惩戒骑循环直爽：「审判 + 神圣打击 + 愤怒之锤 + 奉献」放 1–4，Q/E 放命令圣印与十字军圣印顺滑切换，G 放制裁之锤，Shift+Q 放忏悔双控，C 驱散、F 自由、` 无敌让近战体验无比舒服。',
            bars={
                1: [
                    _slot('审判', 'core', '惩戒核心爆发技，卡 CD 释放', macro_name='GV审判', macro_body='#showtooltip 审判\n/cleartarget [dead]\n/startattack\n/cast 审判'),
                    _slot('神圣打击', 'core', '无限服惩戒核心短 CD 近战技能，卡 CD 打'),
                    _slot('愤怒之锤', 'core', '目标低于 20% 血量必打高伤斩杀'),
                    _slot('驱邪术', 'core', '对亡灵与恶魔高额瞬间神圣伤害'),
                    _slot('正义圣印', 'core', '配合 3 层解封之怒或快速武器消耗爆发'),
                    _slot('命令圣印', 'core', '慢速双手武器核心常驻圣印，触发高额顺劈神圣伤害'),
                    _slot('十字军圣印', 'core', '起手审判挂神圣易伤 Debuff 后切回命令圣印'),
                    _slot('制裁之锤', 'interrupt', '统一 R 键瞬发硬控兼打断危险读条'),
                    _slot('自由祝福', 'mobility', '统一 F 键秒解减速定身贴紧目标'),
                    _slot('忏悔', 'cc', '统一 G 键远程 6 秒瘫痪控场/打断'),
                    _slot('真理之音', 'burst', '统一 T 键开启惩戒核心爆发窗口', spell_id=1310897),
                    _slot('圣盾术', 'def', '统一 ` 键无敌解控保命'),
                ],
                2: [
                    _slot('圣疗术', 'def', '危急时刻瞬间满血救自己或坦克'),
                    _slot('保护祝福', 'def', '紧急救下 OT 的治疗或远程'),
                    _slot('清洁术', 'dispel', '统一 C 键秒解魔法/毒/疾病'),
                    _slot('奉献', 'aoe', '统一 V 键多目标 AOE 输出（注意控蓝）'),
                    _slot('神圣愤怒', 'aoe', '亡灵/恶魔群体强力 AOE'),
                    _slot('圣光闪现', 'core', '紧急辅助自奶或顺手抬队友'),
                    _slot('智慧圣印', 'core', '长战斗空蓝时切智慧圣印平砍回蓝'),
                    _slot('光明圣印', 'core', '单刷高压时回血续航'),
                    _slot('牺牲祝福', 'def', 'PvP 破羊或替坦克分担伤害'),
                    _slot('圣光术', 'core', '大额抬血急救'),
                    _slot('超度亡灵', 'cc', '恐惧亡灵'),
                    _slot('神圣干涉', 'def', '灭团保复活职业'),
                ],
                3: [
                    _slot('惩罚光环', 'buff', '惩戒常驻增伤/反伤光环'),
                    _slot('虔诚光环', 'buff', '高压物理场景切护甲光环'),
                    _slot('强效力量祝福', 'buff', '核心攻强增益祝福'),
                    _slot('强效王者祝福', 'buff', '全属性 10% 团队祝福'),
                    _trinket_slot('开启爆发饰品配审判/命令爆发'),
                    _potion_slot('特效法力/猫鼬药剂', '惩戒续航大蓝或大红'),
                    _slot('强效智慧祝福', 'buff', '补团队回蓝祝福'),
                    _slot('正义之怒', 'buff', '需要临时副坦时开启'),
                    _slot('救赎', 'util', '脱战复活队友'),
                    _slot('力量祝福', 'buff', '单体补力量祝福'),
                    _mount_slot('召唤战马', spell_id=23214),
                    _mark_slot(),
                ],
            },
        ),
    },

    # ==================== 3. HUNTER 猎人 ====================
    'HUNTER': {
        'BeastMastery': dict(
            summary='兽王猎在无限服核心加入了「召唤雄鹰」，1–5 依次为瞄准、奥术、毒蛇、召唤雄鹰、猎人印记；Q 放多重射击，E 放宠物攻击/回收宏，R 放胁迫晕断，F 统一假死脱仇，T 狂野怒火红人爆发，风筝与团本都丝滑无比。',
            bars={
                1: [
                    _slot('瞄准射击', 'core', '单体核心高伤射击，卡自动射击间隔施放'),
                    _slot('奥术射击', 'core', '移动输出与空档顺发填充'),
                    _slot('毒蛇钉刺', 'core', '保持持续自然伤害，配合宠物输出'),
                    _slot('召唤雄鹰', 'core', '无限服兽王核心技：卡 CD 召唤保持双鹰在场', spell_id=1293527),
                    _slot('猎人印记', 'core', '开怪先手标记并同步命令宠物进攻', macro_name='GV印记宠攻', macro_body='#showtooltip 猎人印记\n/cast 猎人印记\n/petattack'),
                    _slot('多重射击', 'aoe', '极高频 Q 键：2–4 目标主力爆发，单体高配也可穿插'),
                    _slot('自动射击', 'core', '快速启动/确认远程自动射击'),
                    _slot('胁迫', 'interrupt', '统一 R 键指挥宠物强晕目标 3 秒兼打断'),
                    _slot('假死', 'mobility', '统一 F 键清仇恨、脱战放冰冻陷阱或保命', macro_name='GV假死', macro_body='#showtooltip 假死\n/stopcasting\n/petpassive\n/cast 假死'),
                    _slot('震荡射击', 'cc', '统一 G 键远程减速风筝核心键'),
                    _slot('狂野怒火', 'burst', '统一 T 键 18 秒红人爆发 + 宠物免控增伤'),
                    _slot('冰冻陷阱', 'def', '统一 ` 键近身应急冰控（配合假死秒放）'),
                ],
                2: [
                    _slot('急速射击', 'burst', '极速拉满攻速的 15 秒核心爆发'),
                    _slot('治疗宠物', 'def', '保持宠物健康不倒，团本与单刷必备'),
                    _slot('宁神射击', 'dispel', '统一 C 键秒驱 Boss 激怒/狂暴效果'),
                    _slot('乱射', 'aoe', '统一 V 键 5 目标以上大波 AOE 引导'),
                    _slot('爆炸陷阱', 'aoe', '聚怪时铺地板火伤陷阱'),
                    _slot('猛禽一击', 'core', '被贴身时近战补伤害宏（附带猫鼬撕咬）', macro_name='GV近战猛禽', macro_body='#showtooltip 猛禽一击\n/startattack\n/cast 猫鼬撕咬\n/cast 猛禽一击'),
                    _slot('摔绊', 'cc', '近身 50% 减速后立刻拉开距离'),
                    _slot('冰霜陷阱', 'cc', '群体减速风筝神技'),
                    _slot('照明弹', 'cc', '反潜行抓贼必备'),
                    _slot('扰乱射击', 'interrupt', '远程拉怪仇恨救治疗或接风筝'),
                    _slot('逃脱', 'mobility', '降近战仇恨脱身'),
                    _slot('蝰蛇钉刺', 'cc', '抽蓝消耗敌方法系'),
                ],
                3: [
                    _slot('雄鹰守护', 'buff', '核心远程攻强输出守护'),
                    _slot('野兽守护', 'buff', '无限服兽王高加成或隐藏追踪守护', spell_id=1299447),
                    _slot('灵猴守护', 'buff', '近战躲闪应急守护'),
                    _slot('召唤宠物', 'buff', '快速呼出或复活战斗伙伴'),
                    _trinket_slot('与狂野怒火/急速射击联动开饰品'),
                    _potion_slot('特效法力/猫鼬药水', '长战斗回蓝大蓝'),
                    _slot('复活宠物', 'util', '宠物阵亡后原地复活'),
                    _slot('解散野兽', 'util', '跳台/过障碍前收宠防引怪'),
                    _slot('喂养宠物', 'util', '保持宠物最高快乐度（125% 伤害）'),
                    _slot('恐吓野兽', 'cc', '恐惧敌方野兽或变形德鲁伊'),
                    _mount_slot('猎豹守护', spell_id=5118, tip='Shift+Space 切猎豹守护赶路（或绑定坐骑）'),
                    _mark_slot(),
                ],
            },
        ),
        'Marksmanship': dict(
            summary='射击猎以「瞄准射击 + 狙击 + 奥术射击 + 多重射击」为远程狙杀轴心，1–4 卡自动射击读条最顺手，G 放驱散射击瞬控，T 放急速射击，C 放宁神射击随时应对团本狂暴。',
            bars={
                1: [
                    _slot('瞄准射击', 'core', '射击系核心高爆爆发，紧接自动射击后读条'),
                    _slot('狙击', 'core', '无限服射击系顶级高伤远程狙杀技', spell_id=1310786),
                    _slot('奥术射击', 'core', '瞬发穿插与移动战主力输出'),
                    _slot('毒蛇钉刺', 'core', '稳定持续伤害，保持覆盖'),
                    _slot('猎人印记', 'core', '提高全队远程攻击强度', macro_name='GV印记宠攻', macro_body='#showtooltip 猎人印记\n/cast 猎人印记\n/petattack'),
                    _slot('多重射击', 'aoe', '高频 Q 键顺发多目标爆发'),
                    _slot('自动射击', 'core', '一键起手自动平射'),
                    _slot('驱散射击', 'interrupt', '统一 R 键瞬发 4 秒迷惑打断与防贴脸'),
                    _slot('假死', 'mobility', '统一 F 键清仇恨、脱战放陷阱保命', macro_name='GV假死', macro_body='#showtooltip 假死\n/stopcasting\n/petpassive\n/cast 假死'),
                    _slot('震荡射击', 'cc', '统一 G 键远程风筝减速'),
                    _slot('急速射击', 'burst', '统一 T 键 40% 极速爆发大招'),
                    _slot('冰冻陷阱', 'def', '统一 ` 键应急冰控近身目标'),
                ],
                2: [
                    _slot('强击光环', 'buff', '射击系专属小队物理攻强光环，进本必开', spell_id=20906),
                    _slot('治疗宠物', 'def', '维持宠物血线'),
                    _slot('宁神射击', 'dispel', '统一 C 键秒驱 Boss 激怒'),
                    _slot('乱射', 'aoe', '统一 V 键群体箭雨 AOE'),
                    _slot('爆炸陷阱', 'aoe', '多目标近身火伤陷阱'),
                    _slot('猛禽一击', 'core', '近战应急输出', macro_name='GV近战猛禽', macro_body='#showtooltip 猛禽一击\n/startattack\n/cast 猫鼬撕咬\n/cast 猛禽一击'),
                    _slot('摔绊', 'cc', '近战减速拉开距离'),
                    _slot('冰霜陷阱', 'cc', '群体减速场'),
                    _slot('照明弹', 'cc', '反潜侦测'),
                    _slot('扰乱射击', 'interrupt', '远程嘲讽式拉仇恨帮风筝'),
                    _slot('蝰蛇钉刺', 'cc', '针对法系抽蓝'),
                    _slot('逃脱', 'mobility', '近战消仇恨'),
                ],
                3: [
                    _slot('雄鹰守护', 'buff', '射击主力攻强守护'),
                    _slot('灵猴守护', 'buff', '挨打闪避切换'),
                    _slot('召唤宠物', 'buff', '召唤伙伴协助输出'),
                    _slot('复活宠物', 'util', '复活宠物'),
                    _trinket_slot('配急速射击开启爆发饰品'),
                    _potion_slot('特效法力药水', '团本高耗蓝续航'),
                    _slot('解散野兽', 'util', '安全跳怪收宠'),
                    _slot('喂养宠物', 'util', '保持宠物快乐度'),
                    _slot('恐吓野兽', 'cc', '恐惧野兽单位'),
                    _slot('献祭陷阱', 'aoe', '单体火焰陷阱'),
                    _mount_slot('猎豹守护', spell_id=5118),
                    _mark_slot(),
                ],
            },
        ),
        'Survival': dict(
            summary='无限服生存猎融合近战猛禽/猫鼬/陆行鸟踢击与陷阱织网！1–4 依次是猛禽一击、猫鼬撕咬、陆行鸟踢击、毒蛇钉刺，Q 放反击/割伤，E 放献祭陷阱，F 假死，` 威慑正面硬刚，近远切换行云流水。',
            bars={
                1: [
                    _slot('猛禽一击', 'core', '生存近战核心主力，进近战即排队施放', macro_name='GV猛禽', macro_body='#showtooltip 猛禽一击\n/startattack\n/cast 猛禽一击'),
                    _slot('猫鼬撕咬', 'core', '生存近战最高优先级反击伤害，亮起秒按'),
                    _slot('陆行鸟踢击', 'core', '无限服生存核心技：近战爆发 + 加速拉开补远程', spell_id=1317257),
                    _slot('割伤', 'core', '无限服生存近战流血技能，保持覆盖', spell_id=1299332),
                    _slot('毒蛇钉刺', 'core', '起手与拉开距离时补挂持续伤害'),
                    _slot('反击', 'core', '招架后强力定身反击伤害，生存神技'),
                    _slot('献祭陷阱', 'aoe', '近战脚下随手铺设补充高额火焰伤害'),
                    _slot('扰乱射击', 'interrupt', '统一 R 键远程拉仇恨或接怪'),
                    _slot('假死', 'mobility', '统一 F 键清仇恨 + 脱战秒铺陷阱', macro_name='GV假死', macro_body='#showtooltip 假死\n/stopcasting\n/petpassive\n/cast 假死'),
                    _slot('摔绊', 'cc', '统一 G 键近战减速控距，方便进出近战圈'),
                    _slot('急速射击', 'burst', '统一 T 键拉开织网与爆发提速'),
                    _slot('威慑', 'def', '统一 ` 键 10 秒超高躲闪招架，正面硬吃并疯狂触发猫鼬/反击'),
                ],
                2: [
                    _slot('冰冻陷阱', 'def', '单控强力陷阱，脱战秒冻'),
                    _slot('冰霜陷阱', 'cc', '范围减速拉扯战场'),
                    _slot('宁神射击', 'dispel', '统一 C 键驱散 Boss 狂暴'),
                    _slot('爆炸陷阱', 'aoe', '统一 V 键近身群体爆炸 AOE'),
                    _slot('多重射击', 'aoe', '拉远时顺发多目标爆发'),
                    _slot('瞄准射击', 'core', '起手或利用陆行鸟踢击加速拉远后补一发'),
                    _slot('奥术射击', 'core', '跑位瞬间顺发补伤'),
                    _slot('召唤雄鹰', 'core', '点出后卡 CD 召唤双鹰补 DPS', spell_id=1293527),
                    _slot('震荡射击', 'cc', '远程减速'),
                    _slot('猎人印记', 'core', '开怪标目标并让宠进攻'),
                    _slot('乱射', 'aoe', '大波怪远程引导 AOE'),
                    _slot('治疗宠物', 'def', '保持宠物生存'),
                ],
                3: [
                    _slot('灵猴守护', 'buff', '提高闪避触发猫鼬与反击'),
                    _slot('雄鹰守护', 'buff', '远程输出阶段切换'),
                    _slot('召唤宠物', 'buff', '召唤战斗宠物'),
                    _slot('自动射击', 'core', '切远程时快速启动射击'),
                    _trinket_slot('爆发饰品同步开启'),
                    _potion_slot('大红/特效法力药水', '近战生存大红与续航大蓝'),
                    _slot('照明弹', 'cc', '反潜'),
                    _slot('复活宠物', 'util', '复活宠物'),
                    _slot('喂养宠物', 'util', '保持宠物快乐度'),
                    _slot('逃脱', 'mobility', '降仇恨'),
                    _mount_slot('猎豹守护', spell_id=5118),
                    _mark_slot(),
                ],
            },
        ),
    },

    # ==================== 4. ROGUE 潜行者 ====================
    'ROGUE': {
        'Assassination': dict(
            summary='奇袭/刺杀贼以「毁伤 + 刺击 + 切割 + 刺骨」构成极高爆发：1–4 全核心攒星与终结，Q 放全程必保的切割，E 放冷血爆发配合高星刺骨，R 脚踢秒断，F 疾跑，G 肾击，` 闪避，刺杀节奏行云流水。',
            stanceNote='潜行者主动作条（Bar 1）进入潜行会自动切到潜行专用页：建议潜行页 1/2/3 放伏击、偷袭、绞喉、闷棍。',
            bars={
                1: [
                    _slot('毁伤', 'core', '奇袭核心双持攒星爆发技（需双匕首）', spell_id=1241584, macro_name='GV毁伤', macro_body='#showtooltip 毁伤\n/startattack\n/cast 毁伤'),
                    _slot('刺骨', 'core', '切割保持期间 5 星主力爆发终结技'),
                    _slot('割裂', 'core', '长血量 Boss 配合流血增伤保持'),
                    _slot('刺击', 'core', '无限服高收益能量穿插技，卡时机施放', spell_id=1329549),
                    _slot('毒针', 'core', '无限服奇袭系毒药协同技能', spell_id=1310703),
                    _slot('切割', 'core', '第一优先级终结技，全程保持攻速不断'),
                    _slot('冷血', 'burst', '下一次毁伤或刺骨 100% 必暴击'),
                    _slot('脚踢', 'interrupt', '统一 R 键零前摇秒断施法', macro_name='GV脚踢', macro_body='#showtooltip 脚踢\n/cast 脚踢'),
                    _slot('疾跑', 'mobility', '统一 F 键高速追击或快速转火跑机制'),
                    _slot('肾击', 'cc', '统一 G 键 5 星长达 6 秒强控昏迷'),
                    _slot('消失', 'burst', '统一 T 键脱战清仇恨、重新偷袭/伏击或解定身'),
                    _slot('闪避', 'def', '统一 ` 键 15 秒超高闪避硬抗物理伤害'),
                ],
                2: [
                    _slot('凿击', 'cc', '正面 4 秒瘫痪打断与回能量缓冲'),
                    _slot('致盲', 'cc', '强力 10 秒远程硬控救急'),
                    _slot('佯攻', 'dispel', '统一 C 键减仇恨防 OT'),
                    _slot('剑刃乱舞', 'aoe', '统一 V 键双目标同步砍杀（若副点战斗）'),
                    _slot('潜行', 'buff', '快速进出潜行状态'),
                    _slot('偷袭', 'cc', '潜行 4 秒强力起手晕控'),
                    _slot('伏击', 'core', '潜行高爆匕首爆发开怪'),
                    _slot('绞喉', 'core', '潜行流血起手（防闪避）'),
                    _slot('闷棍', 'cc', '潜行先手抓贼宏：一键锁定最近敌对并闷棍', macro_name='GV抓贼闷棍', macro_body='#showtooltip 闷棍\n/cleartarget\n/targetenemy\n/cast 闷棍'),
                    _slot('破甲', 'core', '团队需要高破甲时替代战士破甲'),
                    _slot('扰乱', 'util', '定住巡逻怪朝向方便背刺/偷袭'),
                    _slot('背刺', 'core', '低能量或过渡期高伤背击'),
                ],
                3: [
                    _slot('速效毒药', 'buff', '主/副手涂毒位预留', kind='util', fallback_icon=132273),
                    _slot('致命毒药', 'buff', '配合奇袭/毁伤叠毒位预留', kind='util', fallback_icon=132290),
                    _slot('致残毒药', 'buff', 'PvP/风筝减速毒药位', kind='util', fallback_icon=132274),
                    _slot('菊花茶', 'burst', '瞬间恢复 100 能量爆发神物', kind='util', fallback_icon=132805),
                    _trinket_slot('开启爆发饰品'),
                    _potion_slot('大红/自由行动药水', '保命大红与自由行动药水'),
                    _slot('射击', 'util', '远程弓/弩/投掷开怪'),
                    _slot('绷带', 'util', '凿击/致盲后无缝绷带回血', kind='util', fallback_icon=133685),
                    _slot('开锁', 'util', '开箱子与副本暗门', kind='util', fallback_icon=136058),
                    _slot('搜索', 'util', '潜行偷窃额外金币与箱子', kind='util', fallback_icon=133644),
                    _mount_slot(),
                    _mark_slot(),
                ],
            },
        ),
        'Combat': dict(
            summary='战斗贼是团本最稳健的近战输出机器：1–3 为「邪恶攻击 / 刺骨 / 割裂」，Q 全程保持切割，E 顺手接刺击，V 开剑刃乱舞双目标爆炸，T 冲动爆发拉满能量回复，R 脚踢 F 疾跑 ` 闪避零负担。',
            stanceNote='战斗贼常驻显形条；进入潜行后主动作条会自动翻页供偷袭/绞喉/闷棍使用。',
            bars={
                1: [
                    _slot('邪恶攻击', 'core', '战斗贼绝对核心主力攒星技', macro_name='GV邪恶', macro_body='#showtooltip 邪恶攻击\n/startattack\n/cast 邪恶攻击'),
                    _slot('刺骨', 'core', '切割不断的前提下 5 星主力泄星技'),
                    _slot('割裂', 'core', '高护甲 Boss 穿甲流血终结技'),
                    _slot('刺击', 'core', '无限服高伤害穿插技', spell_id=1329549),
                    _slot('还击', 'core', '招架后 10 能量强力反击并缴械'),
                    _slot('切割', 'core', '战斗贼 DPS 生命线，全程 100% 覆盖'),
                    _slot('剑刃乱舞', 'aoe', '20% 攻速 + 100% 双目标顺劈，CD 好就开'),
                    _slot('脚踢', 'interrupt', '统一 R 键秒断施法', macro_name='GV脚踢', macro_body='#showtooltip 脚踢\n/cast 脚踢'),
                    _slot('疾跑', 'mobility', '统一 F 键高速转火与躲机制'),
                    _slot('肾击', 'cc', '统一 G 键强力昏迷控怪'),
                    _slot('冲动', 'burst', '统一 T 键 15 秒能量回复翻倍爆发核心'),
                    _slot('闪避', 'def', '统一 ` 键应急物理免伤'),
                ],
                2: [
                    _slot('消失', 'def', '秒清仇恨防 OT 倒地，团本核心保命'),
                    _slot('凿击', 'cc', '正面 4 秒硬控打断'),
                    _slot('佯攻', 'dispel', '统一 C 键减仇恨防 OT'),
                    _slot('致盲', 'aoe', '统一 V 键应急强控失控小怪'),
                    _slot('潜行', 'buff', '快速进入潜行'),
                    _slot('偷袭', 'cc', '潜行 4 秒晕控起手'),
                    _slot('绞喉', 'core', '潜行流血起手'),
                    _slot('闷棍', 'cc', '潜行闷棍控人形怪'),
                    _slot('破甲', 'core', '强力降甲终结技'),
                    _slot('扰乱', 'util', '定住巡逻怪'),
                    _slot('背刺', 'core', '换匕首时的备用技能'),
                    _slot('伏击', 'core', '潜行爆发'),
                ],
                3: [
                    _slot('速效毒药', 'buff', '团本主力输出毒药', kind='util', fallback_icon=132273),
                    _slot('磨刀石 / 致密磨刀石', 'buff', '部落配风怒图腾时主手不涂毒/副手涂毒', kind='util', fallback_icon=135249),
                    _slot('菊花茶', 'burst', '冲动+剑舞期间瞬间回 100 能量', kind='util', fallback_icon=132805),
                    _slot('绷带', 'util', '应急回血', kind='util', fallback_icon=133685),
                    _trinket_slot('配合冲动与剑刃乱舞同步开启'),
                    _potion_slot('大红/有限无敌药水', '团本 OT 吃有限无敌保命'),
                    _slot('射击', 'util', '远程引怪'),
                    _slot('致残毒药', 'buff', '减速毒药', kind='util', fallback_icon=132274),
                    _slot('开锁', 'util', '开锁实用', kind='util', fallback_icon=136058),
                    _slot('搜索', 'util', '潜行偷窃', kind='util', fallback_icon=133644),
                    _mount_slot(),
                    _mark_slot(),
                ],
            },
        ),
        'Subtlety': dict(
            summary='敏锐贼在无限服拥有强力「死亡印记 + 预谋 + 鬼魅攻击 + 出血 + 伺机待发」连招！1–4 放核心攒星与终结，Q 切割、E 死亡印记、T 伺机待发重置全大招，爆发连段丝滑致命。',
            stanceNote='敏锐贼极度依赖潜行起手连招：预谋 → 绞喉/偷袭 → 死亡印记 → 切割/刺骨。',
            bars={
                1: [
                    _slot('出血', 'core', '低能耗核心攒星技，附带团队物理易伤', macro_name='GV出血', macro_body='#showtooltip 出血\n/startattack\n/cast 出血'),
                    _slot('鬼魅攻击', 'core', '卡 CD 使用的高伤+躲闪核心敏锐技'),
                    _slot('刺骨', 'core', '高星爆发终结技'),
                    _slot('刺击', 'core', '无限服高收益能量穿插技', spell_id=1329549),
                    _slot('割裂', 'core', '配合死亡印记与连招持续流血'),
                    _slot('切割', 'core', '保持稳定攻速循环'),
                    _slot('死亡印记', 'burst', '无限服敏锐核心爆发技，大幅强化终结连段', spell_id=1325758),
                    _slot('脚踢', 'interrupt', '统一 R 键秒断施法'),
                    _slot('疾跑', 'mobility', '统一 F 键高速追击/脱离'),
                    _slot('肾击', 'cc', '统一 G 键强控晕杀'),
                    _slot('伺机待发', 'burst', '统一 T 键一键重置消失/闪避/疾跑/预谋/冷血全部冷却'),
                    _slot('消失', 'def', '统一 ` 键敏锐核心二次起手与保命底牌'),
                ],
                2: [
                    _slot('闪避', 'def', '正面硬扛近战物理爆发'),
                    _slot('预谋', 'burst', '潜行起手免费白送 2 星，爆发轴起点'),
                    _slot('佯攻', 'dispel', '统一 C 键消仇恨'),
                    _slot('致盲', 'aoe', '统一 V 键强力 10 秒控制'),
                    _slot('潜行', 'buff', '快速进潜'),
                    _slot('绞喉', 'core', '无限服敏锐推荐流血起手'),
                    _slot('偷袭', 'cc', '潜行 4 秒强控起手'),
                    _slot('伏击', 'core', '双匕首高爆起手'),
                    _slot('凿击', 'cc', '4 秒控制打断'),
                    _slot('闷棍', 'cc', '抓潜行与先手控怪', macro_name='GV抓贼闷棍', macro_body='#showtooltip 闷棍\n/cleartarget\n/targetenemy\n/cast 闷棍'),
                    _slot('扰乱', 'util', '干扰目标朝向'),
                    _slot('背刺', 'core', '匕首背刺'),
                ],
                3: [
                    _slot('速效毒药', 'buff', '输出涂毒', kind='util', fallback_icon=132273),
                    _slot('致残毒药', 'buff', '减速黏人涂毒', kind='util', fallback_icon=132274),
                    _slot('菊花茶', 'burst', '敏锐爆发连段回 100 能量核心道具', kind='util', fallback_icon=132805),
                    _slot('破甲', 'core', '降低高甲目标护甲'),
                    _trinket_slot('配死亡印记开启爆发饰品'),
                    _potion_slot('大红/自由行动药水', '应急大红与自由行动'),
                    _slot('绷带', 'util', '控场后快速回血', kind='util', fallback_icon=133685),
                    _slot('射击', 'util', '远程拉怪'),
                    _slot('开锁', 'util', '开箱子', kind='util', fallback_icon=136058),
                    _slot('搜索', 'util', '潜行偷窃', kind='util', fallback_icon=133644),
                    _mount_slot(),
                    _mark_slot(),
                ],
            },
        ),
    },

    # ==================== 5. PRIEST 牧师 ====================
    'PRIEST': {
        'Discipline': dict(
            summary='无限服戒律牧有了神技「苦修」与「能量灌注」！1–4 依次放「真言术：盾 / 苦修 / 恢复 / 治疗术」，Q 放快速治疗急救，E 放愈合祷言跳跃抬血，C 统一鼠标指向驱散魔法，F 渐隐秒降仇恨，T 能量灌注给主 C 或自己。',
            bars={
                1: [
                    _slot('真言术：盾', 'core', '戒律核心吸收盾，提前套给坦克或即将吃伤的队友', macro_name='GV套盾', macro_body='#showtooltip 真言术：盾\n/cast [@mouseover,help,nodead][] 真言术：盾'),
                    _slot('苦修', 'core', '无限服戒律灵魂技能：高额引导治疗或补伤害', spell_id=1316995, macro_name='GV苦修', macro_body='#showtooltip 苦修\n/cast [@mouseover,exists,nodead][] 苦修'),
                    _slot('恢复', 'core', '持续保持在坦克身上的高效 HoT', macro_name='GV恢复', macro_body='#showtooltip 恢复\n/cast [@mouseover,help,nodead][] 恢复'),
                    _slot('治疗术', 'core', '省蓝高性价比常规主力读条治疗', macro_name='GV治疗术', macro_body='#showtooltip 治疗术\n/cast [@mouseover,help,nodead][] 治疗术'),
                    _slot('强效治疗术', 'core', '大额抬血主力，适合预读卡坦克血线', macro_name='GV强效', macro_body='#showtooltip 强效治疗术\n/cast [@mouseover,help,nodead][] 强效治疗术'),
                    _slot('快速治疗', 'core', '高频 Q 键 1.5 秒紧急救血', macro_name='GV快疗', macro_body='#showtooltip 快速治疗\n/cast [@mouseover,help,nodead][] 快速治疗'),
                    _slot('愈合祷言', 'core', '无限服神级弹跳团疗，卡 CD 丢给坦克', spell_id=1240827, macro_name='GV愈合', macro_body='#showtooltip 愈合祷言\n/cast [@mouseover,help,nodead][] 愈合祷言'),
                    _slot('心灵专注', 'interrupt', '统一 R 键下一个治疗/祷言 0 蓝耗且 +25% 暴击'),
                    _slot('渐隐术', 'mobility', '统一 F 键瞬间消除当前仇恨防 OT'),
                    _slot('心灵尖啸', 'cc', '统一 G 键群体恐惧自保打断近身怪'),
                    _slot('能量灌注', 'burst', '统一 T 键给团队最强法系或自己 +20% 法伤与减蓝耗', macro_name='GV灌注', macro_body='#showtooltip 能量灌注\n/cast [@mouseover,help,nodead][] 能量灌注'),
                    _slot('联结治疗', 'def', '统一 ` 键同时抬满目标和自己血量，防猝死神技', spell_id=1240774),
                ],
                2: [
                    _slot('防护恐惧结界', 'def', '团本防恐惧核心保护，提前给主坦挂好'),
                    _slot('驱除疾病', 'dispel', '持续消除目标疾病效果'),
                    _slot('驱散魔法', 'dispel', '统一 C 键进攻驱散敌方 Buff 或防守驱散友方魔法', macro_name='GV驱散', macro_body='#showtooltip 驱散魔法\n/cast [@mouseover,exists,nodead][] 驱散魔法'),
                    _slot('治疗祷言', 'aoe', '统一 V 键强力小队群抬（配心灵专注零蓝耗）'),
                    _slot('暗言术：痛', 'core', '空闲时补输出 DoT'),
                    _slot('惩击', 'core', '低压力时辅助打伤害'),
                    _slot('神圣新星', 'aoe', '无仇恨瞬间自抬加群伤'),
                    _slot('噬灵瘟疫', 'core', '亡灵/无限服暗影强力续航 DoT'),
                    _slot('束缚亡灵', 'cc', '精准锁控亡灵怪物'),
                    _slot('精神控制', 'cc', '团本特殊机制/控人形怪'),
                    _slot('魔杖射击', 'core', '空档回蓝魔杖补刀', spell_id=5019),
                    _slot('祛病术', 'dispel', '单次瞬间祛病'),
                ],
                3: [
                    _slot('心灵之火', 'buff', '大幅提高自身护甲与防御'),
                    _slot('坚韧祷言', 'buff', '全队耐力核心团本 Buff'),
                    _slot('真言术：韧', 'buff', '单体精准补耐力'),
                    _slot('神圣之灵', 'buff', '提高精神与蓝量回复'),
                    _trinket_slot('开启治疗回蓝/法能饰品'),
                    _potion_slot('特效法力药水 / 黑暗符文', '牧师团本续航大蓝'),
                    _slot('防护暗影', 'buff', '暗影抗性保护', spell_id=10958),
                    _slot('复活术', 'util', '脱战复活队友'),
                    _slot('心灵视界', 'util', '侦察团本前方怪位', kind='util', fallback_icon=135934),
                    _slot('漂浮术', 'util', '水上行走与防摔伤', kind='util', fallback_icon=135928),
                    _mount_slot(),
                    _mark_slot(),
                ],
            },
        ),
        'Holy': dict(
            summary='神圣牧师是团本全能抬血核心：1–4 放「恢复 / 强效治疗术 / 快速治疗 / 愈合祷言」，Q 放常规治疗术省蓝、E 放真言术：盾抢救、V 放治疗祷言群抬、C 鼠标指向驱散，单抬群抬切换毫不卡手。',
            bars={
                1: [
                    _slot('恢复', 'core', '全程保持在坦克身上的高效率 HoT', macro_name='GV恢复', macro_body='#showtooltip 恢复\n/cast [@mouseover,help,nodead][] 恢复'),
                    _slot('强效治疗术', 'core', '神牧核心大奶，预读稳住坦克大掉血', macro_name='GV强效', macro_body='#showtooltip 强效治疗术\n/cast [@mouseover,help,nodead][] 强效治疗术'),
                    _slot('快速治疗', 'core', '1.5 秒紧急救残血队友', macro_name='GV快疗', macro_body='#showtooltip 快速治疗\n/cast [@mouseover,help,nodead][] 快速治疗'),
                    _slot('愈合祷言', 'core', '无限服神牧核心弹跳群疗，卡 CD 丢坦克', spell_id=1240827, macro_name='GV愈合', macro_body='#showtooltip 愈合祷言\n/cast [@mouseover,help,nodead][] 愈合祷言'),
                    _slot('联结治疗', 'core', '自己与队友同时掉血时一箭双雕', spell_id=1240774),
                    _slot('治疗术', 'core', '低耗蓝常规平稳填充治疗', macro_name='GV治疗术', macro_body='#showtooltip 治疗术\n/cast [@mouseover,help,nodead][] 治疗术'),
                    _slot('真言术：盾', 'def', '瞬发应急保命吸收盾', macro_name='GV套盾', macro_body='#showtooltip 真言术：盾\n/cast [@mouseover,help,nodead][] 真言术：盾'),
                    _slot('心灵专注', 'interrupt', '统一 R 键免费暴击大奶/治疗祷言'),
                    _slot('渐隐术', 'mobility', '统一 F 键秒清治疗 OT 仇恨'),
                    _slot('心灵尖啸', 'cc', '统一 G 键应急群恐近身小怪'),
                    _slot('神圣新星', 'burst', '统一 T 键零仇恨移动瞬发团抬 + AOE'),
                    _slot('防护恐惧结界', 'def', '统一 ` 键防恐惧保护'),
                ],
                2: [
                    _slot('驱除疾病', 'dispel', '持续解疾病'),
                    _slot('祛病术', 'dispel', '瞬解疾病'),
                    _slot('驱散魔法', 'dispel', '统一 C 键鼠标指向快速驱散魔法', macro_name='GV驱散', macro_body='#showtooltip 驱散魔法\n/cast [@mouseover,exists,nodead][] 驱散魔法'),
                    _slot('治疗祷言', 'aoe', '统一 V 键核心小队群体大抬血'),
                    _slot('暗言术：痛', 'core', '补 DoT'),
                    _slot('惩击', 'core', '辅助神圣输出'),
                    _slot('暗言术：灭', 'core', '无限服斩杀补刀', spell_id=1309636),
                    _slot('束缚亡灵', 'cc', '锁控亡灵'),
                    _slot('精神控制', 'cc', '控场人形怪'),
                    _slot('魔杖射击', 'core', '省蓝魔杖输出', spell_id=5019),
                    _slot('吸血鬼的拥抱', 'util', '备用'),
                    _slot('心灵震爆', 'core', '单刷补伤害'),
                ],
                3: [
                    _slot('心灵之火', 'buff', '护甲与法伤/生存保障'),
                    _slot('坚韧祷言', 'buff', '全队耐力团本 Buff'),
                    _slot('真言术：韧', 'buff', '单体补耐力'),
                    _slot('神圣之灵', 'buff', '回蓝精神 Buff'),
                    _trinket_slot('开启治疗加速/蓝耗饰品'),
                    _potion_slot('特效法力药水 / 黑暗符文', '神牧续航核心'),
                    _slot('防护暗影', 'buff', '暗影抗性保护', spell_id=10958),
                    _slot('复活术', 'util', '战后复活队友'),
                    _slot('漂浮术', 'util', '水上行走与缓落', kind='util', fallback_icon=135928),
                    _slot('吃喝回蓝', 'util', '脱战喝水', kind='util', fallback_icon=132794),
                    _mount_slot(),
                    _mark_slot(),
                ],
            },
        ),
        'Shadow': dict(
            summary='暗牧在无限服新增了爽快的「暗言术：灭」！1–4 依次为「暗言术：痛 / 心灵震爆 / 精神鞭笞 / 暗言术：灭」，Q 挂噬灵瘟疫，E 维持吸血鬼的拥抱，R 沉默秒断，F 渐隐防暗影高仇恨 OT，节奏紧凑顺手。',
            bars={
                1: [
                    _slot('暗言术：痛', 'core', '暗牧第一优先 DoT，多目标可逐个铺满'),
                    _slot('心灵震爆', 'core', '卡 CD 使用的高伤暗影爆发核心'),
                    _slot('精神鞭笞', 'core', '主力引导填充技能，附带减速效果（宏防打断跳数）', macro_name='GV鞭笞', macro_body='#showtooltip 精神鞭笞\n/cast [nochanneling:精神鞭笞] 精神鞭笞'),
                    _slot('暗言术：灭', 'core', '无限服高伤瞬发暗影爆发/斩杀技', spell_id=1309636),
                    _slot('魔杖射击', 'core', '低蓝或收尾时无缝魔杖补伤', spell_id=5019),
                    _slot('噬灵瘟疫', 'core', '高伤暗影 DoT 兼强力自回血，CD 好就放'),
                    _slot('吸血鬼的拥抱', 'core', '暗影伤害转化为全小队治疗，团本必保持'),
                    _slot('沉默', 'interrupt', '统一 R 键远程 5 秒强力沉默打断'),
                    _slot('渐隐术', 'mobility', '统一 F 键暗牧防 OT 救命神技（震爆极易 OT）'),
                    _slot('心灵尖啸', 'cc', '统一 G 键范围恐惧控场'),
                    _slot('心灵专注', 'burst', '统一 T 键免费暴击噬灵瘟疫或心灵震爆'),
                    _slot('真言术：盾', 'def', '统一 ` 键暗影形态下可顺发自保吸收盾'),
                ],
                2: [
                    _slot('驱散魔法', 'dispel', '暗影形态下也可直接驱散敌方 Buff 或队友魔法', macro_name='GV驱散', macro_body='#showtooltip 驱散魔法\n/cast [@mouseover,exists,nodead][] 驱散魔法'),
                    _slot('驱除疾病', 'dispel', '解除疾病'),
                    _slot('暗影形态', 'buff', '统一 C 键开关核心暗影形态（+15% 暗伤 +15% 物理减伤）'),
                    _slot('精神控制', 'cc', '统一 V 键特殊地形/团本控场'),
                    _slot('快速治疗', 'def', '紧急切出暗影形态救自己或队友'),
                    _slot('恢复', 'def', '脱战或危急补 HoT'),
                    _slot('防护恐惧结界', 'def', '防恐惧保护'),
                    _slot('束缚亡灵', 'cc', '锁控亡灵'),
                    _slot('祛病术', 'dispel', '快速祛病'),
                    _slot('法力燃烧', 'cc', 'PvP 抽蓝压制治疗'),
                    _slot('治疗术', 'def', '紧急辅助治疗'),
                    _slot('神圣新星', 'aoe', '破潜行或补刀'),
                ],
                3: [
                    _slot('心灵之火', 'buff', '常驻护甲 Buff'),
                    _slot('坚韧祷言', 'buff', '全队耐力'),
                    _slot('真言术：韧', 'buff', '单体耐力'),
                    _slot('防护暗影', 'buff', '暗影抗性保护', spell_id=10958),
                    _trinket_slot('开启法伤爆发饰品'),
                    _potion_slot('特效法力药水 / 黑暗符文', '暗牧高蓝耗必备续航'),
                    _slot('神圣之灵', 'buff', '精神回蓝'),
                    _slot('复活术', 'util', '战后复活队友'),
                    _slot('吃喝回蓝', 'util', '暗牧日常喝水位', kind='util', fallback_icon=132794),
                    _slot('漂浮术', 'util', '水上行走', kind='util', fallback_icon=135928),
                    _mount_slot(),
                    _mark_slot(),
                ],
            },
        ),
    },

    # ==================== 6. SHAMAN 萨满祭司 ====================
    'SHAMAN': {
        'Elemental': dict(
            summary='无限服元素萨迎来了爆发神技「熔岩爆裂」与「火焰新星」！1–4 放「闪电箭 / 熔岩爆裂 / 烈焰震击 / 闪电链」，Q 放火焰新星、R 放地震术秒断、F 战栗图腾防恐、T 闪电掌握瞬发爆击连招，电光火石极度解压！',
            bars={
                1: [
                    _slot('闪电箭', 'core', '元素萨核心读条填充法术'),
                    _slot('熔岩爆裂', 'core', '无限服元素核心爆发：目标有烈焰震击时必爆！', spell_id=1326047),
                    _slot('烈焰震击', 'core', '全程保持的火系 DoT，为熔岩爆裂提供必爆前提'),
                    _slot('闪电链', 'core', '高伤多目标与单体卡 CD 爆发核心'),
                    _slot('灼热图腾', 'core', '开怪前插好提供稳定持续火伤'),
                    _slot('火焰新星', 'aoe', '无限服高伤火图腾爆发 AOE，三目标以上卡 CD 用', spell_id=408345),
                    _slot('熔岩图腾', 'aoe', '多目标持续火伤图腾，配合火焰新星毁天灭地'),
                    _slot('地震术', 'interrupt', '统一 R 键全职业最强 6 秒短 CD 远程秒断', macro_name='GV地震打断', macro_body='#showtooltip 地震术\n/stopcasting\n/cast 地震术'),
                    _slot('战栗图腾', 'mobility', '统一 F 键秒插解恐惧/魅惑/睡眠，团本神技'),
                    _slot('地缚图腾', 'cc', '统一 G 键群体减速风筝近身敌人'),
                    _slot('闪电掌握', 'burst', '统一 T 键下一个闪电箭/闪电链瞬发且 100% 暴击'),
                    _slot('根基图腾', 'def', '统一 ` 键直接吸收敌方关键指向法术'),
                ],
                2: [
                    _slot('次级治疗波', 'def', '紧急 1.5 秒自抬或帮救队友'),
                    _slot('治疗波', 'def', '大额回血'),
                    _slot('净化术', 'dispel', '统一 C 键进攻驱散敌方强力增益 Buff'),
                    _slot('图腾呼唤', 'aoe', '统一 V 键一键收回/重定位图腾，避免引怪', spell_id=437009),
                    _slot('大地之力图腾', 'buff', '团队近战力量增益图腾'),
                    _slot('风怒图腾', 'buff', '小队近战神级辅助图腾'),
                    _slot('法力之泉图腾', 'buff', '小队持续回蓝水图腾'),
                    _slot('清毒图腾', 'dispel', '自动帮全队定时驱毒'),
                    _slot('冰霜震击', 'cc', '远程瞬发减速留人'),
                    _slot('消毒术', 'dispel', '精准单体解毒'),
                    _slot('祛病术', 'dispel', '精准单体解病'),
                    _slot('水之护盾', 'buff', '持续回蓝护盾', spell_id=408510),
                ],
                3: [
                    _slot('闪电之盾', 'buff', '常驻电盾反伤'),
                    _slot('火舌武器', 'buff', '提高法术伤害或武器附魔'),
                    _slot('治疗链', 'def', '紧急辅助团血'),
                    _slot('风之优雅图腾', 'buff', '敏捷小队增益图腾', spell_id=25359),
                    _trinket_slot('配合闪电掌握开启爆发饰品'),
                    _potion_slot('特效法力药水 / 黑暗符文', '元素萨高耗蓝必备'),
                    _slot('先祖之魂', 'util', '脱战复活队友'),
                    _slot('星界传送', 'util', '第二颗免费炉石'),
                    _slot('水上行走', 'util', '跨水跑图神技', kind='util', fallback_icon=135863),
                    _slot('视界术', 'util', '侦察地形', kind='util', fallback_icon=136034),
                    _mount_slot('幽魂之狼', spell_id=2645, tip='Shift+Space 秒变幽魂之狼室内外疾跑'),
                    _mark_slot(),
                ],
            },
        ),
        'Enhancement': dict(
            summary='增强萨的核心是「风暴打击 + 烈焰震击 + 火焰新星 + 先知之怒」配风怒武器！1–4 全是顺手近战爆发与震击，Q/E 放熔岩图腾与闪电箭拉怪，R 地震术秒断，T 先知之怒爆发，拳拳到肉！',
            bars={
                1: [
                    _slot('风暴打击', 'core', '增强核心主力技，打出高伤并附加自然易伤', macro_name='GV风暴打击', macro_body='#showtooltip 风暴打击\n/startattack\n/cast 风暴打击'),
                    _slot('烈焰震击', 'core', '保持火系 DoT 触发火焰新星与持续伤害'),
                    _slot('火焰新星', 'aoe', '无限服增强高频近身火环爆发，卡 CD 用', spell_id=408345),
                    _slot('地震术', 'core', '利用风暴打击的自然易伤打出高额爆发（兼打断）'),
                    _slot('熔岩图腾', 'aoe', '近战脚下持续火伤图腾'),
                    _slot('闪电箭', 'core', '远程开怪拉距离或触发瞬发补伤'),
                    _slot('风怒图腾', 'buff', '小队近战神级图腾，进战立刻插稳'),
                    _slot('净化术', 'interrupt', '统一 R 键驱散敌方护盾/狂暴，与 4 键地震术双保险'),
                    _slot('战栗图腾', 'mobility', '统一 F 键秒防恐惧保证贴脸输出'),
                    _slot('冰霜震击', 'cc', '统一 G 键瞬发减速黏住目标'),
                    _slot('先知之怒', 'burst', '统一 T 键无限服增强核心爆发大招', spell_id=425336),
                    _slot('根基图腾', 'def', '统一 ` 键吸收关键法术伤害与控场'),
                ],
                2: [
                    _slot('次级治疗波', 'def', '紧急自抬血线'),
                    _slot('地缚图腾', 'cc', '群体减速控场'),
                    _slot('消毒术', 'dispel', '统一 C 键解毒'),
                    _slot('图腾呼唤', 'aoe', '统一 V 键一键收回图腾防引怪', spell_id=437009),
                    _slot('大地之力图腾', 'buff', '小队力量增益图腾'),
                    _slot('灼热图腾', 'core', '省蓝单体火伤图腾'),
                    _slot('法力之泉图腾', 'buff', '持续回蓝图腾'),
                    _slot('清毒图腾', 'dispel', '群体清毒图腾'),
                    _slot('闪电链', 'aoe', '多目标补伤'),
                    _slot('祛病术', 'dispel', '单体祛病'),
                    _slot('治疗波', 'def', '大额抬血'),
                    _slot('治疗链', 'def', '应急辅助团血'),
                ],
                3: [
                    _slot('风怒武器', 'buff', '增强萨灵魂附魔，每 5 分钟务必补满'),
                    _slot('闪电之盾', 'buff', '常驻闪电护盾反伤'),
                    _slot('水之护盾', 'buff', '缺蓝场景切换水盾续航', spell_id=408510),
                    _slot('石化武器', 'buff', '需要高稳伤/副坦时切换'),
                    _trinket_slot('配合先知之怒与风暴打击开爆发饰品'),
                    _potion_slot('特效法力/大红药水', '增强大红与续航大蓝'),
                    _slot('先祖之魂', 'util', '复活队友'),
                    _slot('星界传送', 'util', '免费回城'),
                    _slot('火舌武器', 'buff', '备选武器附魔'),
                    _slot('风之优雅图腾', 'buff', '敏捷图腾', spell_id=25359),
                    _mount_slot('幽魂之狼', spell_id=2645),
                    _mark_slot(),
                ],
            },
        ),
        'Restoration': dict(
            summary='奶萨在无限服新增了顺手无比的瞬发「激流」与「水之护盾」！1–4 依次是「激流 / 治疗链 / 治疗波 / 次级治疗波」，R 放自然迅捷+满级治疗波一键急救宏，T 放法力之潮图腾全队大回蓝，V 放图腾呼唤。',
            bars={
                1: [
                    _slot('激流', 'core', '无限服奶萨核心瞬发 HoT，挂在主目标后接治疗链效果极佳', spell_id=1239243, macro_name='GV激流', macro_body='#showtooltip 激流\n/cast [@mouseover,help,nodead][] 激流'),
                    _slot('治疗链', 'core', '奶萨王牌智能弹跳群疗，优先对带激流的受伤队友读条', macro_name='GV治疗链', macro_body='#showtooltip 治疗链\n/cast [@mouseover,help,nodead][] 治疗链'),
                    _slot('治疗波', 'core', '大额稳抬坦克血线主力', macro_name='GV治疗波', macro_body='#showtooltip 治疗波\n/cast [@mouseover,help,nodead][] 治疗波'),
                    _slot('次级治疗波', 'core', '1.5 秒快速救急单体治疗', macro_name='GV次级波', macro_body='#showtooltip 次级治疗波\n/cast [@mouseover,help,nodead][] 次级治疗波'),
                    _slot('法力之泉图腾', 'buff', '小队常驻回蓝水图腾'),
                    _slot('清毒图腾', 'dispel', '自动循环驱毒，减轻全团压力'),
                    _slot('风怒图腾', 'buff', '在近战组保持风怒大幅提升团队 DPS'),
                    _slot('自然迅捷', 'interrupt', '统一 R 键一键瞬发满级治疗波救命宏', macro_name='GV迅捷大波', macro_body='#showtooltip 自然迅捷\n/cast 自然迅捷\n/cast [@mouseover,help,nodead][] 治疗波'),
                    _slot('战栗图腾', 'mobility', '统一 F 键秒解小队恐惧/魅惑'),
                    _slot('地震术', 'cc', '统一 G 键顺手帮团队打断关键施法', macro_name='GV地震打断', macro_body='#showtooltip 地震术\n/stopcasting\n/cast 地震术'),
                    _slot('法力之潮图腾', 'burst', '统一 T 键全小队巨额回蓝核心大招', spell_id=1325256),
                    _slot('根基图腾', 'def', '统一 ` 键吸收关键法术'),
                ],
                2: [
                    _slot('水之护盾', 'buff', '无限服奶萨核心续航护盾，全程保持回蓝', spell_id=408510),
                    _slot('大地之力图腾', 'buff', '近战组力量增益图腾'),
                    _slot('消毒术', 'dispel', '统一 C 键鼠标指向快速解毒', macro_name='GV消毒', macro_body='#showtooltip 消毒术\n/cast [@mouseover,help,nodead][] 消毒术'),
                    _slot('图腾呼唤', 'aoe', '统一 V 键一键收回图腾防 Add', spell_id=437009),
                    _slot('祛病术', 'dispel', '精准单体祛病', macro_name='GV祛病', macro_body='#showtooltip 祛病术\n/cast [@mouseover,help,nodead][] 祛病术'),
                    _slot('净化术', 'dispel', '进攻驱散敌方增益'),
                    _slot('地缚图腾', 'cc', '减速风筝'),
                    _slot('灼热图腾', 'core', '空闲时补输出图腾'),
                    _slot('烈焰震击', 'core', '补伤害'),
                    _slot('熔岩图腾', 'aoe', '蓝量宽裕时辅助 AOE'),
                    _slot('火焰新星', 'aoe', '蓝量宽裕时辅助爆发', spell_id=408345),
                    _slot('闪电箭', 'core', '低压力补输出'),
                ],
                3: [
                    _slot('治疗之泉图腾', 'buff', '低蓝耗持续小队回血图腾', spell_id=10463),
                    _slot('石肤图腾', 'buff', '提高小队近战减伤的常驻土图腾'),
                    _slot('先祖之魂', 'util', '脱战复活队友'),
                    _slot('火舌武器', 'buff', '提升法术效果'),
                    _trinket_slot('开启回蓝或治疗加速饰品'),
                    _potion_slot('特效法力药水 / 黑暗符文', '奶萨续航大蓝'),
                    _slot('星界传送', 'util', '免费回城'),
                    _slot('风之优雅图腾', 'buff', '敏捷增益', spell_id=25359),
                    _slot('水上行走', 'util', '跨水实用', kind='util', fallback_icon=135863),
                    _slot('吃喝回蓝', 'util', '快速回蓝', kind='util', fallback_icon=132794),
                    _mount_slot('幽魂之狼', spell_id=2645),
                    _mark_slot(),
                ],
            },
        ),
    },

    # ==================== 7. MAGE 法师 ====================
    'MAGE': {
        'Arcane': dict(
            summary='无限服奥法以「奥术冲击叠层 → 奥术飞弹 → 奥术愤怒」为核心轴：1–4 极其顺手，Q 放触发炎爆/火焰冲击瞬发，R 放停手秒反制，F 放闪现术，G 放变形术，T 放奥强+气定爆发，Shift+F 唤醒回蓝，法师手感天花板！',
            bars={
                1: [
                    _slot('奥术冲击', 'core', '无限服奥法核心叠层读条主力（常规叠 2 层或爆发拉满）', spell_id=1239700),
                    _slot('奥术飞弹', 'core', '奥冲叠层后或飞弹速射触发时倾泻高额伤害'),
                    _slot('奥术愤怒', 'core', '无限服奥法短 CD 爆发法术，冷却好即放', spell_id=1326082),
                    _slot('火焰冲击', 'core', '移动瞬发补伤害与收尾'),
                    _slot('炎爆术', 'core', '配合气定神闲或热力迸发瞬发轰炸'),
                    _slot('魔爆术', 'aoe', '极高频 Q 键近身瞬发 AOE 清群怪'),
                    _slot('气定神闲', 'burst', '下一个长读条法术（炎爆/变羊）变瞬发'),
                    _slot('法术反制', 'interrupt', '统一 R 键强制停当前施法秒反制', macro_name='GV反制', macro_body='#showtooltip 法术反制\n/stopcasting\n/cast 法术反制'),
                    _slot('闪现术', 'mobility', '统一 F 键强制停条瞬间闪现解昏迷与躲地板', macro_name='GV闪现', macro_body='#showtooltip 闪现术\n/stopcasting\n/cast 闪现术'),
                    _slot('变形术', 'cc', '统一 G 键变羊硬控（支持焦点/指向）', macro_name='GV变羊', macro_body='#showtooltip 变形术\n/cast [@mouseover,harm,nodead][] 变形术'),
                    _slot('奥术强化', 'burst', '统一 T 键 15 秒 +30% 法伤爆发大招'),
                    _slot('法力护盾', 'def', '统一 ` 键应急吸收物理伤害（点出冰霜则换冰箱）'),
                ],
                2: [
                    _slot('冰霜新星', 'def', '8 秒范围冰环定身防近身'),
                    _slot('寒冰屏障', 'def', '若副点冰系则放冰箱无敌解所有 Debuff'),
                    _slot('解除次级诅咒', 'dispel', '统一 C 键鼠标指向快速解全团诅咒', macro_name='GV解诅咒', macro_body='#showtooltip 解除次级诅咒\n/cast [@mouseover,help,nodead][] 解除次级诅咒'),
                    _slot('烈焰风暴', 'aoe', '统一 V 键多目标预读落地火焰 AOE'),
                    _slot('火球术', 'core', '控蓝或过渡穿插填充'),
                    _slot('暴风雪', 'aoe', '远程大范围群体减速与 AOE'),
                    _slot('冰锥术', 'cc', '正面扇形顺发减速'),
                    _slot('寒冰箭', 'cc', '1 级减速拉扯或补冰伤'),
                    _slot('缓落术', 'util', '跳崖/击飞保命神技'),
                    _slot('魔杖射击', 'core', '极低蓝耗收尾', spell_id=5019),
                    _slot('唤醒', 'burst', '奥法命脉回蓝技能，蓝空立刻引导回满'),
                    _slot('制造魔法红宝石', 'util', '战斗中瞬回蓝宝石，常备 1 颗', spell_id=10054),
                ],
                3: [
                    _slot('魔甲术', 'buff', '奥法常驻：战斗中保持 30% 施法回蓝与全抗'),
                    _slot('冰甲术', 'buff', '五人本/挨打场景提供护甲与攻击者减速'),
                    _slot('奥术光辉', 'buff', '全队智力团本大 Buff'),
                    _slot('奥术智慧', 'buff', '单体补智力'),
                    _trinket_slot('配合奥术强化同步爆发'),
                    _potion_slot('法力红宝石 / 特效法力药水', '放魔法红宝石或大蓝'),
                    _slot('魔法增效', 'buff', '特定无魔法伤害 Boss 提高治疗量'),
                    _slot('魔法抑制', 'buff', '高压魔法伤害场景减伤'),
                    _slot('造水术', 'util', '发水必备'),
                    _slot('造食术', 'util', '造面包'),
                    _mount_slot(),
                    _mark_slot(),
                ],
            },
        ),
        'Fire': dict(
            summary='火法追求极致的暴击点燃链：1–4 放「火球术 / 灼烧 / 火焰冲击 / 炎爆术」，Q 放无限服霜火之箭/瞬发触发，E 放冲击波近身爆发，T 放燃烧必爆大招，V 放烈焰风暴，手感爽爆！',
            bars={
                1: [
                    _slot('火球术', 'core', '火法主力高伤读条核心'),
                    _slot('灼烧', 'core', '快速叠满 5 层火焰易伤并全程保持不掉'),
                    _slot('火焰冲击', 'core', '移动瞬发补刀与触发热力迸发连击'),
                    _slot('炎爆术', 'core', '起手预读或热力迸发瞬发高额轰炸'),
                    _slot('霜火之箭', 'core', '无限服高爆发双系法术，配合触发极强', spell_id=1237313),
                    _slot('魔爆术', 'aoe', '贴身瞬发 AOE 清小怪'),
                    _slot('冲击波', 'aoe', '火焰核心瞬发近身火环 + 减速'),
                    _slot('法术反制', 'interrupt', '统一 R 键停条秒反制', macro_name='GV反制', macro_body='#showtooltip 法术反制\n/stopcasting\n/cast 法术反制'),
                    _slot('闪现术', 'mobility', '统一 F 键停条秒闪现', macro_name='GV闪现', macro_body='#showtooltip 闪现术\n/stopcasting\n/cast 闪现术'),
                    _slot('变形术', 'cc', '统一 G 键变羊控怪', macro_name='GV变羊', macro_body='#showtooltip 变形术\n/cast [@mouseover,harm,nodead][] 变形术'),
                    _slot('燃烧', 'burst', '统一 T 键连续三次火焰暴击拉满巨额点燃池'),
                    _slot('冰霜新星', 'def', '统一 ` 键应急冰环脱身'),
                ],
                2: [
                    _slot('法力护盾', 'def', '应急保命盾'),
                    _slot('寒冰屏障', 'def', '若兼修冰系用于清仇恨/无敌'),
                    _slot('解除次级诅咒', 'dispel', '统一 C 键鼠标指向快速解诅咒', macro_name='GV解诅咒', macro_body='#showtooltip 解除次级诅咒\n/cast [@mouseover,help,nodead][] 解除次级诅咒'),
                    _slot('烈焰风暴', 'aoe', '统一 V 键多目标预读铺火地板'),
                    _slot('奥术飞弹', 'core', '火免怪或触发时补输出'),
                    _slot('奥术冲击', 'core', '补伤或火抗高场景切换', spell_id=1239700),
                    _slot('冰锥术', 'cc', '扇形顺发减速'),
                    _slot('暴风雪', 'aoe', '远程大范围冰雨 AOE'),
                    _slot('缓落术', 'util', '防摔伤实用'),
                    _slot('魔杖射击', 'core', '补刀省蓝', spell_id=5019),
                    _slot('唤醒', 'burst', '长战斗回蓝大招'),
                    _slot('制造魔法红宝石', 'util', '瞬回蓝宝石', spell_id=10054),
                ],
                3: [
                    _slot('魔甲术', 'buff', '团本续航回蓝常驻'),
                    _slot('冰甲术', 'buff', '单刷/近战压力大时切换'),
                    _slot('奥术光辉', 'buff', '全队智力'),
                    _slot('奥术智慧', 'buff', '单体补智力'),
                    _trinket_slot('配合燃烧开饰品叠加超大点燃'),
                    _potion_slot('法力红宝石 / 大蓝', '火法爆发续航'),
                    _slot('魔法增效', 'buff', '团队辅助'),
                    _slot('造水术', 'util', '造水'),
                    _slot('造食术', 'util', '造食'),
                    _slot('奥术愤怒', 'core', '副点奥系备选', spell_id=1326082),
                    _mount_slot(),
                    _mark_slot(),
                ],
            },
        ),
        'Frost': dict(
            summary='冰法在无限服加入了核心瞬发「冰枪术」配寒冰指碎冰爆发！1–4 放「寒冰箭 / 冰枪术 / 冰锥术 / 火焰冲击」，Q 放寒冰护体无缝续盾，T 放急速冷却重置双冰环/双冰箱，V 暴风雪，控场与生存无解。',
            bars={
                1: [
                    _slot('寒冰箭', 'core', '冰法主力读条核心，自带强力减速'),
                    _slot('冰枪术', 'core', '无限服核心瞬发：触发寒冰指或目标被冻结时伤害翻倍！', spell_id=1240047),
                    _slot('冰锥术', 'core', '近身瞬发冰锥，触发寒冰指时伤害爆炸'),
                    _slot('火焰冲击', 'core', '瞬发补刀与移动填充'),
                    _slot('冰霜冲击', 'core', '无限服冰霜强力爆发法术', spell_id=1326055),
                    _slot('寒冰护体', 'def', '极高频 Q 键吸收盾，防打退且吸收高额伤害'),
                    _slot('冰霜新星', 'cc', '瞬间冻结身边敌人，紧接冰锥+冰枪碎冰连招'),
                    _slot('法术反制', 'interrupt', '统一 R 键停条秒反制', macro_name='GV反制', macro_body='#showtooltip 法术反制\n/stopcasting\n/cast 法术反制'),
                    _slot('闪现术', 'mobility', '统一 F 键停条秒闪现', macro_name='GV闪现', macro_body='#showtooltip 闪现术\n/stopcasting\n/cast 闪现术'),
                    _slot('变形术', 'cc', '统一 G 键变羊硬控', macro_name='GV变羊', macro_body='#showtooltip 变形术\n/cast [@mouseover,harm,nodead][] 变形术'),
                    _slot('急速冷却', 'burst', '统一 T 键一键重置冰锥/冰环/寒冰护体/冰箱全部冷却'),
                    _slot('寒冰屏障', 'def', '统一 ` 键 10 秒绝对无敌（按两下宏秒解冰箱）', macro_name='GV冰箱', macro_body='#showtooltip 寒冰屏障\n/stopcasting\n/cancelaura 寒冰屏障\n/cast 寒冰屏障'),
                ],
                2: [
                    _slot('法力护盾', 'def', '寒冰护体 CD 时的备选吸收盾'),
                    _slot('魔爆术', 'aoe', '贴身瞬发收尾 AOE'),
                    _slot('解除次级诅咒', 'dispel', '统一 C 键鼠标指向解诅咒', macro_name='GV解诅咒', macro_body='#showtooltip 解除次级诅咒\n/cast [@mouseover,help,nodead][] 解除次级诅咒'),
                    _slot('暴风雪', 'aoe', '统一 V 键冰法王牌群体减速+暴风雪 AOE'),
                    _slot('霜火之箭', 'core', '冰火双系穿插高伤法术', spell_id=1237313),
                    _slot('烈焰风暴', 'aoe', '脱冰环后预读补群伤'),
                    _slot('奥术飞弹', 'core', '冰免怪替补输出'),
                    _slot('魔杖射击', 'core', '补刀省蓝', spell_id=5019),
                    _slot('缓落术', 'util', '防摔伤'),
                    _slot('冰霜防护结界', 'def', '吸收冰霜伤害', spell_id=10225),
                    _slot('唤醒', 'burst', '回满法力核心技'),
                    _slot('制造魔法红宝石', 'util', '顺手回蓝宝石', spell_id=10054),
                ],
                3: [
                    _slot('冰甲术', 'buff', '单刷/A 怪常驻高护甲与攻击减速'),
                    _slot('魔甲术', 'buff', '团本长战斗回蓝切换'),
                    _slot('奥术光辉', 'buff', '全队智力'),
                    _slot('奥术智慧', 'buff', '单体补智力'),
                    _trinket_slot('配合寒冰指/急速冷却开饰品'),
                    _potion_slot('法力红宝石 / 大蓝', '回蓝保障'),
                    _slot('造水术', 'util', '造水'),
                    _slot('造食术', 'util', '造食'),
                    _slot('魔法抑制', 'buff', '法系减伤'),
                    _slot('魔法增效', 'buff', '团队增效'),
                    _mount_slot(),
                    _mark_slot(),
                ],
            },
        ),
    },

    # ==================== 8. WARLOCK 术士 ====================
    'WARLOCK': {
        'Affliction': dict(
            summary='无限服痛苦术多了一个极强引导终结技「折磨」与「痛苦灾祸」！1–4 依次铺「痛苦灾祸 / 腐蚀术 / 生命虹吸 / 折磨」，Q 放触发瞬发暗影箭，C 统一生命分流无限永动，G 放恐惧，F 死亡缠绕，多线铺 DoT 顺滑到飞起！',
            bars={
                1: [
                    _slot('痛苦灾祸', 'core', '痛苦术核心起手灾祸 DoT', spell_id=11713),
                    _slot('腐蚀术', 'core', '瞬发核心 DoT，触发暗影冥思免费瞬发暗影箭'),
                    _slot('生命虹吸', 'core', '高伤 DoT 兼持续回血，抵消生命分流耗血'),
                    _slot('折磨', 'core', '无限服痛苦术核心引导填充/增幅技，优先级高的 DoT 断了再停', spell_id=1316697),
                    _slot('吸取生命', 'core', '单刷高压或回血时替代填充'),
                    _slot('暗影箭', 'core', '高频 Q 键：暗影冥思触发瞬发暗影箭立刻甩出'),
                    _slot('元素诅咒', 'core', '团本按分工保持全团法系增伤诅咒', spell_id=1311680),
                    _slot('法术封锁', 'interrupt', '统一 R 键指挥地狱猎犬远程反制（或暗怒/死亡缠绕）', spell_id=19244),
                    _slot('死亡缠绕', 'mobility', '统一 F 键瞬发 3 秒恐吓 + 巨额自回血救命神技'),
                    _slot('恐惧', 'cc', '统一 G 键经典单体硬控风筝'),
                    _slot('诅咒增幅', 'burst', '统一 T 键大幅强化下一次灾祸/诅咒伤害'),
                    _slot('防护暗影结界', 'def', '统一 ` 键吸收暗影伤害保护', spell_id=28610),
                ],
                2: [
                    _slot('恐惧嚎叫', 'def', '近身群体恐惧脱险'),
                    _slot('治疗石', 'def', '危机时刻零蓝耗瞬回大血', kind='util', fallback_icon=135230),
                    _slot('生命分流', 'dispel', '统一 C 键卖血换蓝，术士无限续航发动机'),
                    _slot('地狱烈焰', 'aoe', '统一 V 键近身爆发群烧（20 秒内能清完的怪群极强）'),
                    _slot('火焰之雨', 'aoe', '远程安全范围火雨 AOE'),
                    _slot('末日灾祸', 'core', '存活超过 1 分钟的 Boss 挂末日爆发', spell_id=603),
                    _slot('吸取灵魂', 'core', '斩杀收尾补充灵魂碎片（自带清空多余碎片习惯）'),
                    _slot('疲劳诅咒', 'cc', '强力减速风筝近战'),
                    _slot('放逐术', 'cc', '团本精准放逐恶魔与元素怪'),
                    _slot('语言诅咒', 'cc', '大幅拖慢敌方法系读条速度'),
                    _slot('暗影诅咒', 'buff', '团队分工暗影易伤诅咒', spell_id=11722),
                    _slot('魔杖射击', 'core', '收尾补刀', spell_id=5019),
                ],
                3: [
                    _slot('魔甲术', 'buff', '常驻高护甲与回血增益', spell_id=11735),
                    _slot('鲁莽诅咒', 'buff', '团本物理增伤诅咒分工', spell_id=11717),
                    _slot('制造治疗石', 'util', '进本发糖必备', spell_id=11729),
                    _slot('制造灵魂石', 'util', '绑给治疗防团灭', spell_id=20757),
                    _trinket_slot('开启法伤爆发饰品'),
                    _potion_slot('特效治疗/暗影防护药水', '保命大红或暗抗药'),
                    _slot('召唤小鬼', 'util', '提供小队血之契印耐力'),
                    _slot('召唤地狱猎犬', 'util', '提供法术反制与吞噬魔法'),
                    _slot('召唤魅魔', 'util', '提供魅惑控制或牺牲暗伤'),
                    _slot('召唤仪式', 'util', '拉人进本必备', spell_id=698),
                    _mount_slot('召唤恐惧战马', spell_id=23161, tip='Shift+Space 召唤术士专属战马'),
                    _mark_slot(),
                ],
            },
        ),
        'Demonology': dict(
            summary='恶魔术围绕「灼热之痛/暗影箭 + 献祭 + 屠戮灵魂之火」与强力恶魔协同！1–4 流畅衔接「灼热之痛 / 献祭 / 腐蚀术 / 灵魂之火」，Q 放生命通道保宠，T 放恶魔牺牲/恶魔支配，C 生命分流回蓝兼给小鬼回蓝。',
            bars={
                1: [
                    _slot('灼热之痛', 'core', '高爆主力读条（维持恶魔印记核心）'),
                    _slot('献祭', 'core', '主力火系持续伤害 DoT'),
                    _slot('腐蚀术', 'core', '顺发暗影 DoT，全程保持'),
                    _slot('灵魂之火', 'core', '起手预读与触发「屠戮」时极速高爆轰炸'),
                    _slot('暗影箭', 'core', '常规暗影填充或触发瞬发'),
                    _slot('生命通道', 'def', '高频 Q 键快速奶住前排恶魔宠物'),
                    _slot('元素诅咒', 'core', '团队增伤诅咒分工', spell_id=1311680),
                    _slot('法术封锁', 'interrupt', '统一 R 键地狱犬反制（或魅魔魅惑）', spell_id=19244),
                    _slot('死亡缠绕', 'mobility', '统一 F 键瞬发恐吓回血急救'),
                    _slot('恐惧', 'cc', '统一 G 键强力单体控场'),
                    _slot('恶魔牺牲', 'burst', '统一 T 键献祭魅魔/小鬼获取 15% 巨额伤害加成'),
                    _slot('灵魂链接', 'def', '统一 ` 键将 30% 所受伤害分摊给恶魔，全游戏最硬布甲'),
                ],
                2: [
                    _slot('恶魔支配', 'def', '0.5 秒极速瞬招新恶魔救场'),
                    _slot('治疗石', 'def', '零蓝耗瞬回大血', kind='util', fallback_icon=135230),
                    _slot('生命分流', 'dispel', '统一 C 键换蓝并触发恶魔能量给宠物回蓝'),
                    _slot('地狱烈焰', 'aoe', '统一 V 键近身爆发群烧'),
                    _slot('火焰之雨', 'aoe', '远程安全范围火雨'),
                    _slot('痛苦灾祸', 'core', '多目标跑位补 DoT', spell_id=11713),
                    _slot('末日灾祸', 'core', '长战斗 Boss 高伤爆发', spell_id=603),
                    _slot('吸取生命', 'core', '吸血续航抵消分流血耗'),
                    _slot('吸取灵魂', 'core', '斩杀补充碎片'),
                    _slot('放逐术', 'cc', '锁控恶魔与元素'),
                    _slot('恐惧嚎叫', 'cc', '群体恐惧脱身'),
                    _slot('防护暗影结界', 'def', '吸收暗影伤', spell_id=28610),
                ],
                3: [
                    _slot('魔甲术', 'buff', '常驻护甲与生命回复', spell_id=11735),
                    _slot('召唤小鬼', 'util', '恶魔学识大师主力火伤小鬼'),
                    _slot('召唤魅魔', 'util', '高单伤或牺牲对象'),
                    _slot('召唤虚空行者', 'util', '单刷硬抗与牺牲护盾'),
                    _trinket_slot('配合屠戮灵魂火开爆发饰品'),
                    _potion_slot('特效治疗药水', '应急大红'),
                    _slot('制造治疗石', 'util', '做糖发全团', spell_id=11729),
                    _slot('制造灵魂石', 'util', '绑治疗防灭团', spell_id=20757),
                    _slot('召唤地狱猎犬', 'util', '反制驱散犬'),
                    _slot('召唤仪式', 'util', '拉人进本', spell_id=698),
                    _mount_slot('召唤恐惧战马', spell_id=23161),
                    _mark_slot(),
                ],
            },
        ),
        'Destruction': dict(
            summary='毁灭术在无限服手感爆棚：「烧尽 + 献祭 + 燃烧 + 暗影灼烧 + 浩劫灾祸」五连轰炸！1–4 流畅打出火毁爆发轴，Q 放暗影灼烧瞬发收尾退碎片，E 放浩劫灾祸双目标复制，V 地狱烈焰，暴力美学拉满！',
            bars={
                1: [
                    _slot('烧尽', 'core', '无限服毁灭核心火焰填充，目标带献祭时伤害暴增', spell_id=1293813),
                    _slot('献祭', 'core', '一切毁灭连招的前置火系 DoT，务必保持'),
                    _slot('燃烧', 'core', '卡 CD 瞬发超高暴击火焰核弹', spell_id=18932),
                    _slot('暗影灼烧', 'core', '瞬发爆发收尾技，目标死后自动退还灵魂碎片'),
                    _slot('腐蚀术', 'core', '顺手保持额外 DoT 伤害'),
                    _slot('浩劫灾祸', 'aoe', '无限服毁灭神技：对副目标挂浩劫，双目标复制爆发！', spell_id=1225228),
                    _slot('元素诅咒', 'core', '团本火/法系增伤核心诅咒', spell_id=1311680),
                    _slot('法术封锁', 'interrupt', '统一 R 键地狱犬远程反制', spell_id=19244),
                    _slot('死亡缠绕', 'mobility', '统一 F 键瞬发恐吓回血急救'),
                    _slot('恐惧', 'cc', '统一 G 键单控自保'),
                    _slot('末日灾祸', 'burst', '统一 T 键长 Boss 战超高单次暗影核弹', spell_id=603),
                    _slot('防护暗影结界', 'def', '统一 ` 键暗伤吸收护盾', spell_id=28610),
                ],
                2: [
                    _slot('恐惧嚎叫', 'def', '近身群体恐惧'),
                    _slot('治疗石', 'def', '应急瞬回大血', kind='util', fallback_icon=135230),
                    _slot('生命分流', 'dispel', '统一 C 键换蓝续航'),
                    _slot('地狱烈焰', 'aoe', '统一 V 键配合浩劫灾祸近身爆烧群怪'),
                    _slot('火焰之雨', 'aoe', '远程范围火雨 AOE'),
                    _slot('暗影箭', 'core', '火免怪替代主力读条'),
                    _slot('痛苦灾祸', 'core', '短存活目标 DoT', spell_id=11713),
                    _slot('吸取灵魂', 'core', '补充灵魂碎片'),
                    _slot('放逐术', 'cc', '放逐恶魔/元素'),
                    _slot('灼热之痛', 'core', '快速短读条补伤'),
                    _slot('灵魂之火', 'burst', '起手预读核弹'),
                    _slot('魔杖射击', 'core', '低蓝收尾', spell_id=5019),
                ],
                3: [
                    _slot('魔甲术', 'buff', '常驻防御回血', spell_id=11735),
                    _slot('恶魔牺牲', 'buff', '献祭小鬼获 15% 火伤加成（若副点恶魔）'),
                    _slot('制造治疗石', 'util', '全团发糖', spell_id=11729),
                    _slot('制造灵魂石', 'util', '绑复活石', spell_id=20757),
                    _trinket_slot('配合燃烧/烧尽爆发开启饰品'),
                    _potion_slot('特效治疗/火焰防护药水', '应急大红'),
                    _slot('召唤小鬼', 'util', '耐力/牺牲小鬼'),
                    _slot('召唤地狱猎犬', 'util', '反制犬'),
                    _slot('召唤魅魔', 'util', '魅惑控场'),
                    _slot('召唤仪式', 'util', '拉人进本', spell_id=698),
                    _mount_slot('召唤恐惧战马', spell_id=23161),
                    _mark_slot(),
                ],
            },
        ),
    },

    # ==================== 9. DRUID 德鲁伊 ====================
    'DRUID': {
        'Balance': dict(
            summary='鸟德（平衡德）1–4 为「愤怒 / 星火术 / 月火术 / 虫群」极简法系循环，Q 放精灵之火减甲，V 放飓风大范围 AOE，C 驱毒/解诅咒，Shift+R 放激活给大蓝牛或自己，Shift+F 战复救场，Alt+1~3 秒切形态！',
            stanceNote='德鲁伊主动作条（Bar 1）会随人形态/枭兽/猎豹/巨熊自动翻页；建议先变身枭兽形态再导入 Bar 1，Bar 2/3 跨全形态固定不变。',
            bars={
                1: [
                    _slot('愤怒', 'core', '高频短读条主力自然填充法术'),
                    _slot('星火术', 'core', '高伤奥术核心读条，暴击极为可观'),
                    _slot('月火术', 'core', '顺发核心 DoT，移动战与多目标随手挂'),
                    _slot('虫群', 'core', '天赋自然 DoT 并降低目标 2% 命中，减伤又增伤'),
                    _slot('精灵之火', 'core', '保持目标降护甲与反潜，全团物理受益'),
                    _slot('回春术', 'def', '脱出或应急随手挂个 HoT'),
                    _slot('愈合', 'def', '紧急辅助直疗'),
                    _slot('激活', 'interrupt', '统一 R 键神级 400% 回蓝大招（给自己或主奶）', macro_name='GV激活', macro_body='#showtooltip 激活\n/cast [@mouseover,help,nodead][] 激活'),
                    _slot('旅行形态', 'mobility', '统一 F 键秒切户外 40% 移速兼解定身减速'),
                    _slot('纠缠根须', 'cc', '统一 G 键户外强力定身风筝控场'),
                    _slot('飓风', 'burst', '统一 T 键大范围引导自然风暴 AOE（兼降攻速）'),
                    _slot('树皮术', 'def', '统一 ` 键 20% 减伤且免疫施法打退，配合飓风绝佳'),
                ],
                2: [
                    _slot('巨熊形态', 'def', '被贴脸秒切熊抗爆发并重击反控'),
                    _slot('治疗之触', 'def', '紧急大口救血'),
                    _slot('解除诅咒', 'dispel', '统一 C 键鼠标指向快速解全团诅咒', macro_name='GV解诅咒', macro_body='#showtooltip 解除诅咒\n/cast [@mouseover,help,nodead][] 解除诅咒'),
                    _slot('驱毒术', 'dispel', '统一 V 键持续解毒，团本极实用', macro_name='GV驱毒', macro_body='#showtooltip 驱毒术\n/cast [@mouseover,help,nodead][] 驱毒术'),
                    _slot('休眠', 'cc', '精准睡眠野兽与龙类怪物'),
                    _slot('宁静', 'def', '团血崩盘时开启大范围全小队引导抬血'),
                    _slot('安抚动物', 'util', '减小野兽警戒范围方便跳过巡逻'),
                    _slot('清晰预兆', 'buff', '常驻免费施法触发 Buff（若副点恢复）'),
                    _slot('野性冲锋', 'mobility', '切熊紧急打断冲锋（若副点野性）', spell_id=1238122),
                    _slot('重击', 'cc', '切熊 4 秒昏迷打断'),
                    _slot('复生', 'util', '战斗中复活坦克或主治疗的团本战略王牌'),
                    _slot('起死回生', 'util', '无限服脱战常规复活队友', spell_id=1237951),
                ],
                3: [
                    _slot('枭兽形态', 'buff', '鸟德核心形态：全小队 +3% 法爆与超高护甲'),
                    _slot('野性赐福', 'buff', '全团爪子核心 Buff'),
                    _slot('野性印记', 'buff', '单体精准补爪子'),
                    _slot('荆棘术', 'buff', '给坦克保持反伤仇恨'),
                    _trinket_slot('开启法伤爆发饰品'),
                    _potion_slot('特效法力药水 / 黑暗符文', '鸟德续航大蓝'),
                    _slot('猎豹形态', 'buff', '潜行跳怪/急奔跑路形态'),
                    _slot('水栖形态', 'util', '水下呼吸与高速游泳', spell_id=1066),
                    _slot('传送：月光林地', 'util', '回德鲁伊老家', spell_id=18960),
                    _slot('吃喝回蓝', 'util', '脱战喝水', kind='util', fallback_icon=132794),
                    _mount_slot('旅行形态', spell_id=783, tip='Shift+Space 秒切旅行形态（或上坐骑）'),
                    _mark_slot(),
                ],
            },
        ),
        'Feral': dict(
            summary='猫德在无限服加入了爽快的「变形之力」回能与「狂暴」！请先变身猎豹形态导入 Bar 1：1–4 为「撕碎 / 扫击 / 割裂 / 凶猛撕咬」，Q 放变形之力低能量回能，F 放急奔/野性冲锋，T 放狂暴爆发，手感不输盗贼！',
            stanceNote='导入前请先切换至「猎豹形态」，插件会自动将 Bar 1 技能精准摆放到猎豹形态专用动作条页！',
            bars={
                1: [
                    _slot('撕碎', 'core', '猫德背后主力攒星核心，触发清晰预兆必打'),
                    _slot('扫击', 'core', '保持核心流血 DoT（跳完再补不浪费）'),
                    _slot('割裂', 'core', '目标存活 6 秒以上时 4–5 星必挂主力流血'),
                    _slot('凶猛撕咬', 'core', '割裂充裕或目标即将死亡时高爆收尾'),
                    _slot('爪击', 'core', '正面无法找背时的备用攒星技'),
                    _slot('变形之力', 'core', '无限服猫德灵魂回能技：能量低于 50 卡 CD 施放！', spell_id=1322605),
                    _slot('猛虎之怒', 'burst', '短 CD 额外伤害/回能爆发衔接'),
                    _slot('精灵之火', 'interrupt', '统一 R 键远程免费上减甲与拉怪'),
                    _slot('急奔', 'mobility', '统一 F 键 70% 极速贴身追击或转火'),
                    _slot('毁灭', 'cc', '统一 G 键潜行高爆起手（或切熊重击）'),
                    _slot('狂暴', 'burst', '统一 T 键无限服猫德核心爆发：能量消耗减半疯狂倾泻！', spell_id=417141),
                    _slot('树皮术', 'def', '统一 ` 键 20% 瞬发减伤保命'),
                ],
                2: [
                    _slot('巨熊形态', 'def', '团本随时秒切熊副坦接怪或硬吃大招'),
                    _slot('狂暴回复', 'def', '切熊怒气转巨额自回血'),
                    _slot('驱毒术', 'dispel', '统一 C 键解毒'),
                    _slot('解除诅咒', 'dispel', '统一 V 键帮团驱诅咒'),
                    _slot('潜行', 'buff', '猫德潜行侦察与起手'),
                    _slot('突袭', 'cc', '潜行 3 秒强晕流血起手', spell_id=9827),
                    _slot('畏缩', 'dispel', '降低目标仇恨防猫德爆发 OT'),
                    _slot('野性冲锋', 'mobility', '切熊秒冲打断读条怪', spell_id=1238122),
                    _slot('重击', 'cc', '熊形态 4 秒硬控'),
                    _slot('激活', 'burst', '顺手给治疗大回蓝，全团最爱猫德'),
                    _slot('复生', 'util', '战斗中拉起阵亡坦克/治疗'),
                    _slot('起死回生', 'util', '无限服常规脱战复活', spell_id=1237951),
                ],
                3: [
                    _slot('猎豹形态', 'buff', '一键重变形/切猫核心键（兼解定身）', macro_name='GV秒切猫', macro_body='#showtooltip 猎豹形态\n/cast !猎豹形态'),
                    _slot('野性赐福', 'buff', '全团爪子 Buff'),
                    _slot('清晰预兆', 'buff', '免费节能施法触发，全程必保持'),
                    _slot('荆棘术', 'buff', '给坦克补荆棘'),
                    _trinket_slot('配合狂暴同步开启爆发饰品'),
                    _potion_slot('大红/猫鼬药剂', '紧急保命大红'),
                    _slot('回春术', 'def', '切人急救自奶'),
                    _slot('愈合', 'def', '应急直疗'),
                    _slot('休眠', 'cc', '睡野兽/龙类'),
                    _slot('安抚动物', 'util', '跳过巡逻野兽'),
                    _mount_slot('旅行形态', spell_id=783),
                    _mark_slot(),
                ],
            },
        ),
        'Guardian': dict(
            summary='熊坦在无限服大幅进化：「原始撕咬 + 割伤 + 挥击 + 槌击」组成铜墙铁壁！请先切至巨熊形态导入 Bar 1：1–4 稳单群仇恨，R 低吼指向秒嘲，F 野性冲锋贴脸打断，G 重击硬控，T 狂暴群撕，` 树皮 + Z 狂暴回复硬到离谱！',
            stanceNote='导入前请先切换至「巨熊形态」，插件会自动将 Bar 1 技能精准摆放到巨熊形态专用动作条页！',
            bars={
                1: [
                    _slot('原始撕咬', 'core', '无限服熊坦最高优先单体爆发仇恨技，卡 CD 必按', spell_id=1238073, macro_name='GV原始撕咬', macro_body='#showtooltip 原始撕咬\n/startattack\n/cast 原始撕咬'),
                    _slot('割伤', 'core', '无限服熊坦核心叠层流血仇恨技，务必在主目标保持满层', spell_id=1235827),
                    _slot('挥击', 'aoe', '高伤害三目标顺劈，群拉核心主力'),
                    _slot('槌击', 'core', '不占 GCD，怒气高于 50 时同步排队倾泻巨额仇恨'),
                    _slot('挫志咆哮', 'core', '群体降敌近战攻强并制造群体初始仇恨'),
                    _slot('精灵之火', 'core', '免费减甲与远程拉怪起手（开怪零怒气也能用）'),
                    _slot('激怒', 'burst', '开怪前瞬间获怒气平滑起手', spell_id=5229),
                    _slot('低吼', 'interrupt', '统一 R 键鼠标指向优先秒嘲 OT 目标', macro_name='GV指向低吼', macro_body='#showtooltip 低吼\n/cast [@mouseover,harm,nodead][] 低吼'),
                    _slot('野性冲锋', 'mobility', '统一 F 键熊形态瞬间冲锋贴脸并打断施法 4 秒！', spell_id=1238122),
                    _slot('重击', 'cc', '统一 G 键 4 秒强力昏迷打断与救场'),
                    _slot('狂暴', 'burst', '统一 T 键无限服熊坦超强群仇爆发窗口', spell_id=417141),
                    _slot('树皮术', 'def', '统一 ` 键 20% 物理减伤核心防御技'),
                ],
                2: [
                    _slot('狂暴回复', 'def', '无限服大幅增强：怒气充裕时可回满 100% 血量！'),
                    _slot('挑战咆哮', 'interrupt', '群体 6 秒强制嘲讽救场底牌'),
                    _slot('解除诅咒', 'dispel', '统一 C 键间隙帮忙解诅咒'),
                    _slot('驱毒术', 'dispel', '统一 V 键解毒'),
                    _slot('激活', 'burst', '危急时给主奶激活回蓝保团'),
                    _slot('复生', 'util', '战复阵亡关键队友'),
                    _slot('猎豹形态', 'buff', '副坦空档切猫打高额输出'),
                    _slot('急奔', 'mobility', '跑位加速'),
                    _slot('回春术', 'def', '开怪前给自己挂 HoT 起手仇恨'),
                    _slot('愈合', 'def', '开怪前预挂双 HoT 稳仇恨'),
                    _slot('休眠', 'cc', '控制野兽/龙类'),
                    _slot('起死回生', 'util', '脱战复活', spell_id=1237951),
                ],
                3: [
                    _slot('巨熊形态', 'buff', '熊坦常驻核心形态（高甲高血量）'),
                    _slot('野性赐福', 'buff', '全团爪子 Buff'),
                    _slot('清晰预兆', 'buff', '免费节能触发，省怒增伤'),
                    _slot('荆棘术', 'buff', '全程保持在自己身上反伤建仇'),
                    _trinket_slot('开启生存护甲/血量主动饰品'),
                    _potion_slot('强效石盾/大红药水', '团本高压必备石盾药水'),
                    _slot('野性印记', 'buff', '单体补爪子'),
                    _slot('安抚动物', 'util', '跳怪实用'),
                    _slot('水栖形态', 'util', '水中高速', spell_id=1066),
                    _slot('传送：月光林地', 'util', '回职业基地', spell_id=18960),
                    _mount_slot('旅行形态', spell_id=783),
                    _mark_slot('坦克一键标骷髅集火'),
                ],
            },
        ),
        'Restoration': dict(
            summary='奶德在无限服迎来了团刷神技「野性成长」！1–4 放「回春术 / 愈合 / 迅捷治愈 / 野性成长」，Q 放治疗之触大奶，R 放自然迅捷+满级触一键急救宏，T 放激活，V 放宁静，C/Z 双驱散，全团铺满绿光无比治愈！',
            bars={
                1: [
                    _slot('回春术', 'core', '奶德最核心瞬发 HoT，全程保持在坦克与掉血队友身上', macro_name='GV回春', macro_body='#showtooltip 回春术\n/cast [@mouseover,help,nodead][] 回春术'),
                    _slot('愈合', 'core', '快速直疗 + 持续 HoT，稳住坦克突发掉血', macro_name='GV愈合德', macro_body='#showtooltip 愈合\n/cast [@mouseover,help,nodead][] 愈合'),
                    _slot('迅捷治愈', 'core', '吞噬回春/愈合瞬间大额瞬发抬血，救命神技', macro_name='GV迅捷治愈', macro_body='#showtooltip 迅捷治愈\n/cast [@mouseover,help,nodead][] 迅捷治愈'),
                    _slot('野性成长', 'aoe', '无限服奶德团刷王牌：3 人以上掉血卡 CD 群铺 HoT！', spell_id=1238215, macro_name='GV野性成长', macro_body='#showtooltip 野性成长\n/cast [@mouseover,help,nodead][] 野性成长'),
                    _slot('治疗之触', 'core', '大额高效读条单奶主力', macro_name='GV治疗之触', macro_body='#showtooltip 治疗之触\n/cast [@mouseover,help,nodead][] 治疗之触'),
                    _slot('宁静', 'aoe', '小队全员大掉血时的超级群抬大招'),
                    _slot('复生', 'util', '战斗中复活阵亡坦克或主力治疗'),
                    _slot('自然迅捷', 'interrupt', '统一 R 键一键瞬发满级治疗之触救死扶伤宏', macro_name='GV迅捷大触', macro_body='#showtooltip 自然迅捷\n/cast 自然迅捷\n/cast [@mouseover,help,nodead][] 治疗之触'),
                    _slot('旅行形态', 'mobility', '统一 F 键秒切跑位与解定身'),
                    _slot('纠缠根须', 'cc', '统一 G 键定身风筝追杀自己的小怪'),
                    _slot('激活', 'burst', '统一 T 键给自己或空蓝主奶 400% 回蓝爆发', macro_name='GV激活', macro_body='#showtooltip 激活\n/cast [@mouseover,help,nodead][] 激活'),
                    _slot('树皮术', 'def', '统一 ` 键 20% 减伤防打退，配合宁静完美稳读'),
                ],
                2: [
                    _slot('巨熊形态', 'def', '突发物理点名秒变熊保命'),
                    _slot('驱毒术', 'dispel', '持续自动解毒，团本神技', macro_name='GV驱毒', macro_body='#showtooltip 驱毒术\n/cast [@mouseover,help,nodead][] 驱毒术'),
                    _slot('解除诅咒', 'dispel', '统一 C 键鼠标指向快速解诅咒', macro_name='GV解诅咒', macro_body='#showtooltip 解除诅咒\n/cast [@mouseover,help,nodead][] 解除诅咒'),
                    _slot('飓风', 'aoe', '统一 V 键低压力期辅助群伤'),
                    _slot('月火术', 'core', '空闲补输出或拉怪'),
                    _slot('精灵之火', 'core', '给 Boss 补降护甲'),
                    _slot('虫群', 'core', '降低 Boss 命中减轻坦克压力'),
                    _slot('休眠', 'cc', '精准睡眠野兽与龙类'),
                    _slot('安抚动物', 'util', '辅助跳怪'),
                    _slot('愤怒', 'core', '单刷或低压力输出'),
                    _slot('猎豹形态', 'buff', '潜行过图与急奔'),
                    _slot('起死回生', 'util', '无限服常规脱战复活', spell_id=1237951),
                ],
                3: [
                    _slot('野性赐福', 'buff', '全团爪子核心 Buff'),
                    _slot('野性印记', 'buff', '单体补爪子'),
                    _slot('荆棘术', 'buff', '给坦克保持反伤仇恨'),
                    _slot('清晰预兆', 'buff', '免费节能施法回蓝（若点出）'),
                    _trinket_slot('开启回蓝/治疗加速饰品'),
                    _potion_slot('特效法力药水 / 黑暗符文', '奶德长战斗续航大蓝'),
                    _slot('水栖形态', 'util', '水中高速游泳', spell_id=1066),
                    _slot('传送：月光林地', 'util', '快捷回城', spell_id=18960),
                    _slot('吃喝回蓝', 'util', '脱战喝水', kind='util', fallback_icon=132794),
                    _slot('急奔', 'mobility', '变猫加速跑路'),
                    _mount_slot('旅行形态', spell_id=783),
                    _mark_slot(),
                ],
            },
        ),
    },
}


# ---------- Spell Resolution & Icon Index (Cached Once Per Process) ----------

_SPELL_LOCK = threading.Lock()
_SPELL_INDEX: dict | None = None


def _build_spell_index() -> dict:
    """Resolve Chinese spell name -> {id, icon, desc} from local DB, halls, combat data, and CASC."""
    by_id: dict[int, tuple[str, str, str]] = {}
    by_name: dict[str, list[tuple[int, str, str]]] = {}
    if DB.is_file():
        with closing(sqlite3.connect(DB)) as con:
            for sid, nm, sub, desc in con.execute('SELECT spell_id, name, subtext, description FROM spells'):
                s_id = int(sid)
                s_nm = str(nm or '')
                s_sub = str(sub or '')
                s_desc = str(desc or '')
                by_id[s_id] = (s_nm, s_sub, s_desc)
                if s_nm:
                    by_name.setdefault(s_nm, []).append((s_id, s_sub, s_desc))

    sp_icons = halls._extract_spell_icons_from_casc()

    preferred: dict[str, tuple[int, int]] = {}

    # 1. Highest priority: DungeonsForeverClass Data_ClassCombat.lua exact player spell IDs
    combat_lua = CLIENT / 'Interface' / 'AddOns' / 'DungeonsForeverClass' / 'Core' / 'Data' / 'Data_ClassCombat.lua'
    if combat_lua.is_file():
        try:
            txt = combat_lua.read_text('utf-8', errors='ignore')
            m_sp = re.search(r'spells\s*=\s*\{(.*?)\n    \},\s*\n\s*rotation\s*=', txt, re.S)
            if m_sp:
                for cm in re.finditer(r'([A-Z]+)\s*=\s*\{(.*?)\n        \},', m_sp.group(1), re.S):
                    for _en, _lv, ids_s in re.findall(r'\{\s*"([^"]+)",\s*(\d+),\s*([0-9,\s]+)\}', cm.group(2)):
                        ids = [int(x.strip()) for x in ids_s.split(',') if x.strip()]
                        for sid in reversed(ids):
                            if sid in by_id:
                                zh = by_id[sid][0]
                                ico = sp_icons.get(sid, 0)
                                if zh and ico:
                                    preferred.setdefault(zh, (sid, ico))
                                    break
        except OSError:
            pass

    # 2. Talent active spells from wow_halls.json
    if halls.HALLS_CACHE.is_file():
        try:
            hdata = json.loads(halls.HALLS_CACHE.read_text('utf-8'))
            for _cls, trees in hdata.get('talents', {}).get('trees', {}).items():
                for tr in trees:
                    for nd in tr.get('nodes', []):
                        zh = str(nd.get('name') or '')
                        sid = int(nd.get('spid') or 0)
                        ico = int(nd.get('icon') or sp_icons.get(sid, 0))
                        if zh and sid and ico:
                            preferred.setdefault(zh, (sid, ico))
        except (OSError, ValueError):
            pass

    return dict(by_id=by_id, by_name=by_name, icons=sp_icons, preferred=preferred)


def _spell_index() -> dict:
    global _SPELL_INDEX
    if _SPELL_INDEX is not None:
        return _SPELL_INDEX
    with _SPELL_LOCK:
        if _SPELL_INDEX is None:
            _SPELL_INDEX = _build_spell_index()
    return _SPELL_INDEX


def resolve_spell(name: str, spell_id: int = 0, fallback_icon: int = 0) -> dict:
    idx = _spell_index()
    by_id = idx['by_id']
    by_name = idx['by_name']
    icons = idx['icons']
    preferred = idx['preferred']

    sid = int(spell_id or 0)
    ico = 0
    desc = ''

    if sid > 0:
        ico = int(icons.get(sid, 0))
        if sid in by_id:
            desc = by_id[sid][2]

    if (sid <= 0 or ico <= 0) and name in preferred:
        p_sid, p_ico = preferred[name]
        if sid <= 0:
            sid = p_sid
        if ico <= 0:
            ico = p_ico
        if not desc and p_sid in by_id:
            desc = by_id[p_sid][2]

    if (sid <= 0 or ico <= 0) and name in by_name:
        # Prefer entries with "等级" rank subtext (player spells) and valid icon
        cands = by_name[name]
        ranked = [c for c in cands if '等级' in c[1] or 'Rank' in c[1]]
        pool = list(reversed(ranked)) + list(reversed(cands))
        for c_sid, _sub, c_desc in pool:
            c_ico = int(icons.get(c_sid, 0))
            if c_ico > 0:
                if sid <= 0:
                    sid = c_sid
                if ico <= 0:
                    ico = c_ico
                if not desc and c_desc:
                    desc = c_desc
                break

    if ico <= 0 and fallback_icon > 0:
        ico = int(fallback_icon)

    return dict(spellId=sid, icon=ico, desc=desc)


# ---------- GVKEY1 Codec, bindings-cache.wtf & Native /run Generator ----------

def _djb24(s: str) -> str:
    h = 5381
    for b in s.encode('utf-8'):
        h = (h * 33 + b) % 16777216
    return f'{h:06x}'


def normalize_wow_key(key: str) -> str:
    """Normalize a user key label into a valid WoW SetBinding key token (e.g. SHIFT-Q, BUTTON4, `)."""
    k = str(key or '').strip().upper()
    if not k or k in ('NONE', '未绑定', '-'):
        return ''
    k = k.replace('+', '-')
    parts = [p.strip() for p in k.split('-') if p.strip()]
    if not parts:
        return ''
    mods = []
    main = parts[-1]
    for m in parts[:-1]:
        if m in ('S', 'SHIFT'):
            if 'SHIFT' not in mods:
                mods.append('SHIFT')
        elif m in ('C', 'CTRL', 'CONTROL'):
            if 'CTRL' not in mods:
                mods.append('CTRL')
        elif m in ('A', 'ALT'):
            if 'ALT' not in mods:
                mods.append('ALT')
    aliases = {
        'M4': 'BUTTON4', 'MOUSE4': 'BUTTON4', 'MB4': 'BUTTON4',
        'M5': 'BUTTON5', 'MOUSE5': 'BUTTON5', 'MB5': 'BUTTON5',
        'M3': 'BUTTON3', 'MOUSE3': 'BUTTON3', 'MB3': 'BUTTON3',
        'MWU': 'MOUSEWHEELUP', 'WHEELUP': 'MOUSEWHEELUP',
        'MWD': 'MOUSEWHEELDOWN', 'WHEELDOWN': 'MOUSEWHEELDOWN',
        'TILDE': '`', 'BACKQUOTE': '`', '~': '`',
        'SPACEBAR': 'SPACE', 'ESC': 'ESCAPE',
    }
    main = aliases.get(main, main)
    # Canonical modifier order: ALT-CTRL-SHIFT or SHIFT-CTRL-ALT (WoW accepts ALT-CTRL-SHIFT)
    order = {'ALT': 0, 'CTRL': 1, 'SHIFT': 2}
    mods.sort(key=lambda x: order.get(x, 9))
    return '-'.join(mods + [main])


def short_key_label(key: str) -> str:
    """Compact keycap label for WoW action bar slot badge (e.g. SHIFT-1 -> S-1, BUTTON4 -> M4)."""
    k = normalize_wow_key(key)
    if not k:
        return ''
    k = k.replace('SHIFT-', 'S-').replace('CTRL-', 'C-').replace('ALT-', 'A-')
    k = k.replace('BUTTON4', 'M4').replace('BUTTON5', 'M5').replace('BUTTON3', 'M3')
    k = k.replace('MOUSEWHEELUP', '滚↑').replace('MOUSEWHEELDOWN', '滚↓').replace('SPACE', '空格')
    return k


def encode_gvkey1(cls: str, spec: str, label: str, preset: str, bars_slots: list[dict]) -> str:
    """Encode bindings + action bar spells + optional macros into compact GVKEY1.<B64URL>.<DJB24>."""
    bindings: list[list[str]] = []
    actions: list[list] = []
    macros: list[list[str]] = []
    macro_idx_by_name: dict[str, int] = {}

    for sl in bars_slots:
        bar_id = int(sl.get('bar') or 1)
        slot_num = int(sl.get('slot') or 1)
        cmd = str(sl.get('cmd') or '')
        key = normalize_wow_key(sl.get('key') or '')
        if cmd and key:
            bindings.append([cmd, key])

        kind = str(sl.get('kind') or 'spell')
        name = str(sl.get('name') or '').strip()
        spell_id = int(sl.get('spellId') or 0)
        m_name = str(sl.get('macroName') or '').strip()
        m_body = str(sl.get('macroBody') or '').strip()

        if m_name and m_body:
            if m_name not in macro_idx_by_name:
                macros.append([m_name[:16], m_body[:255]])
                macro_idx_by_name[m_name] = len(macros)  # 1-indexed for Lua
            actions.append([bar_id, slot_num, spell_id, name, macro_idx_by_name[m_name]])
        elif kind == 'spell' and (spell_id > 0 or name):
            actions.append([bar_id, slot_num, spell_id, name])

    payload = dict(
        v=1,
        c=str(cls).upper(),
        s=str(spec),
        n=str(label)[:32],
        p=str(preset),
        b=bindings,
        a=actions,
        m=macros,
    )
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    b64 = base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')
    body = 'GVKEY1.' + b64
    return f'{body}.{_djb24(body)}'


def decode_gvkey1(code: str) -> dict:
    s = str(code or '').strip()
    parts = s.split('.')
    if len(parts) != 3 or parts[0] != 'GVKEY1':
        raise ValueError('键位导入串格式无效（需以 GVKEY1. 开头）')
    body = f'{parts[0]}.{parts[1]}'
    if _djb24(body) != parts[2].lower():
        raise ValueError('键位导入串校验失败，请确认复制完整')
    pad = '=' * ((4 - len(parts[1]) % 4) % 4)
    raw = base64.urlsafe_b64decode(parts[1] + pad).decode('utf-8')
    return json.loads(raw)


def generate_bindings_wtf(bars_slots: list[dict], cls_name: str = '', spec_name: str = '') -> str:
    """Generate native WoW bindings-cache.wtf snippet."""
    lines = []
    # Deduplicate by key (last wins) while preserving bar order
    seen_keys: set[str] = set()
    for sl in bars_slots:
        cmd = str(sl.get('cmd') or '')
        key = normalize_wow_key(sl.get('key') or '')
        if not cmd or not key or key in seen_keys:
            continue
        seen_keys.add(key)
        lines.append(f'bind {key} {cmd}')
    return '\n'.join(lines) + '\n'


def generate_run_scripts(bars_slots: list[dict], save_set: int = 2) -> list[str]:
    """Generate zero-addon native WoW /run chat scripts (each <= 250 chars) to apply all keybinds."""
    pairs = []
    for sl in bars_slots:
        cmd = str(sl.get('cmd') or '')
        key = normalize_wow_key(sl.get('key') or '')
        if cmd and key:
            pairs.append((key, cmd))

    # Map command prefixes to short helper to fit as many binds per 255-char chat line as possible
    # Using a tiny loop per bar or pairs table
    by_bar = {1: [], 2: [], 3: []}
    for sl in bars_slots:
        b = int(sl.get('bar') or 1)
        s = int(sl.get('slot') or 1)
        k = normalize_wow_key(sl.get('key') or '')
        if b in by_bar and k:
            by_bar[b].append((s, k))

    prefix_map = {1: 'ACTIONBUTTON', 2: 'MULTIACTIONBAR1BUTTON', 3: 'MULTIACTIONBAR2BUTTON'}
    scripts: list[str] = []
    for b in (1, 2, 3):
        items = by_bar[b]
        if not items:
            continue
        # Chunk into lines <= 245 chars
        pref = prefix_map[b]
        cur_entries: list[str] = []
        for s, k in items:
            safe_k = k.replace('\\', '\\\\').replace('"', '\\"')
            tok = f'[{s}]="{safe_k}"'
            cand = f'/run local p="{pref}" for i,k in pairs({{{",".join(cur_entries + [tok])}}})do SetBinding(k,p..i)end SaveBindings({save_set})'
            if len(cand) > 250 and cur_entries:
                scripts.append(f'/run local p="{pref}" for i,k in pairs({{{",".join(cur_entries)}}})do SetBinding(k,p..i)end SaveBindings({save_set})')
                cur_entries = [tok]
            else:
                cur_entries.append(tok)
        if cur_entries:
            scripts.append(f'/run local p="{pref}" for i,k in pairs({{{",".join(cur_entries)}}})do SetBinding(k,p..i)end SaveBindings({save_set})')
    return scripts


# ---------- Public Query API ----------

def get_meta() -> dict:
    classes = []
    for c in halls.CLASS_DEFS:
        specs = []
        for sp in halls.SPEC_DEFS.get(c['id'], []):
            specs.append(dict(
                id=sp['id'], name=sp['name'], role=sp['role'],
                hasLayout=sp['id'] in SPEC_LAYOUTS.get(c['id'], {}),
            ))
        classes.append(dict(id=c['id'], name=c['name'], color=c['color'], specs=specs))
    return dict(
        classes=classes,
        presets=KEY_PRESETS,
        bars=BAR_DEFS,
        roles=ROLE_META,
        rules=MUSCLE_MEMORY_RULES,
        addonInstalled=(CLIENT / 'Interface' / 'AddOns' / 'GoldveinSync' / 'GoldveinSync.lua').is_file(),
    )


def build_spec_layout(cls: str, spec: str, preset: str = 'ergo', custom_slots: list[dict] | None = None) -> dict:
    cls_u = str(cls or 'WARRIOR').upper()
    if cls_u not in SPEC_LAYOUTS:
        raise ValueError(f'未知职业：{cls}')
    cdef = halls.CLASS_BY_ID[cls_u]
    spec_list = halls.SPEC_DEFS[cls_u]
    sp_def = next((s for s in spec_list if s['id'] == spec), None) or spec_list[0]
    spec_id = sp_def['id']
    raw_spec = SPEC_LAYOUTS[cls_u][spec_id]

    pr = PRESET_BY_ID.get(preset) or PRESET_BY_ID['ergo']

    all_slots: list[dict] = []
    bars_out: list[dict] = []
    macros_out: list[dict] = []
    seen_macros: set[str] = set()

    custom_map: dict[tuple[int, int], dict] = {}
    if isinstance(custom_slots, list):
        for cs in custom_slots:
            try:
                custom_map[(int(cs['bar']), int(cs['slot']))] = cs
            except (KeyError, TypeError, ValueError):
                pass

    for bdef in BAR_DEFS:
        bid = bdef['id']
        raw_bar = raw_spec['bars'][bid]
        preset_keys = raw_spec.get('keys', {}).get(pr['id'], pr['bars'])[bid]
        b_slots = []
        for idx_0 in range(12):
            slot_num = idx_0 + 1
            base = raw_bar[idx_0] if idx_0 < len(raw_bar) else _slot('空槽位', 'util', '自由摆放', kind='util')
            override = custom_map.get((bid, slot_num))

            nm = str(override.get('name', base['name'])) if override else base['name']
            role = str(override.get('role', base['role'])) if override else base['role']
            tip = str(override.get('tip', base['tip'])) if override else base['tip']
            kind = str(override.get('kind', base['kind'])) if override else base['kind']
            raw_sid = int(override.get('spellId', base['spellId'])) if override else int(base['spellId'])
            m_name = str(override.get('macroName', base['macroName'])) if override else base['macroName']
            m_body = str(override.get('macroBody', base['macroBody'])) if override else base['macroBody']
            fb_ico = int(override.get('fallbackIcon', base['fallbackIcon'])) if override else int(base['fallbackIcon'])
            key_raw = str(override['key']) if (override and 'key' in override) else preset_keys[idx_0]
            key_norm = normalize_wow_key(key_raw)

            resolved = resolve_spell(nm, raw_sid, fb_ico) if kind == 'spell' else dict(
                spellId=raw_sid, icon=fb_ico or 134400, desc='',
            )
            cmd = f"{bdef['cmdPrefix']}{slot_num}"
            action_slot = bdef['slotBase'] + slot_num

            slot_obj = dict(
                bar=bid,
                slot=slot_num,
                actionSlot=action_slot,
                cmd=cmd,
                key=key_norm,
                keyShort=short_key_label(key_norm),
                name=nm,
                role=role,
                roleLabel=ROLE_META.get(role, ROLE_META['util'])['label'],
                roleColor=ROLE_META.get(role, ROLE_META['util'])['color'],
                tip=tip,
                kind=kind,
                spellId=resolved['spellId'],
                icon=resolved['icon'],
                desc=resolved['desc'],
                macroName=m_name,
                macroBody=m_body,
            )
            b_slots.append(slot_obj)
            all_slots.append(slot_obj)

            if m_name and m_body and m_name not in seen_macros:
                seen_macros.add(m_name)
                macros_out.append(dict(
                    name=m_name, body=m_body, key=key_norm, keyShort=short_key_label(key_norm),
                    bar=bid, slot=slot_num, spellName=nm, tip=tip, icon=resolved['icon'],
                ))

        desc = raw_spec.get('barDescriptions', {}).get(bid, bdef['desc'])
        if custom_map and 'barDescriptions' in raw_spec:
            desc = '随姿态翻页' if bid == 1 else '固定 · 切姿态后键位不变'
        bars_out.append(dict(
            id=bid, name=bdef['name'], short=bdef['short'], desc=desc,
            cmdPrefix=bdef['cmdPrefix'], slots=b_slots,
        ))

    label = f"{cdef['name']} · {sp_def['name']}"
    gvkey1 = encode_gvkey1(cls_u, spec_id, label, pr['id'], all_slots)
    wtf_text = generate_bindings_wtf(all_slots, cdef['name'], sp_def['name'])
    run_scripts = generate_run_scripts(all_slots, save_set=2)

    return dict(
        cls=cls_u,
        clsName=cdef['name'],
        clsColor=cdef['color'],
        spec=spec_id,
        specName=sp_def['name'],
        specRole=sp_def['role'],
        preset=pr['id'],
        presetName=pr['name'],
        strafeTip=raw_spec.get('strafeTips', {}).get(pr['id'], pr['strafeTip']),
        summary=raw_spec['summary'],
        stanceNote=raw_spec.get('stanceNote', ''),
        bars=bars_out,
        macros=macros_out,
        gvkey1=gvkey1,
        wtfText=wtf_text,
        runScripts=run_scripts,
        iconIds=sorted({s['icon'] for s in all_slots if s['icon'] > 0}),
    )


def all_icon_ids() -> set[int]:
    """Return every spell icon FileDataID referenced across all 28 specs."""
    fids: set[int] = set()
    for cls_id, specs in SPEC_LAYOUTS.items():
        for sp_id in specs:
            d = build_spec_layout(cls_id, sp_id, 'ergo')
            fids.update(d['iconIds'])
    return fids


def install_goldvein_sync(client: Path = CLIENT) -> Path:
    """Safely install or update only the GoldveinSync addon folder inside _forever_/Interface/AddOns."""
    addons_dir = client / 'Interface' / 'AddOns'
    if not addons_dir.is_dir():
        raise FileNotFoundError(f'未找到无限服插件目录：{addons_dir}')
    src = BASE / 'addon' / 'GoldveinSync'
    dest = addons_dir / 'GoldveinSync'
    if dest.is_symlink():
        raise ValueError(f'跳过符号链接目录：{dest}')
    dest.mkdir(parents=True, exist_ok=True)
    for fname in ('GoldveinSync.toc', 'GoldveinSync.lua'):
        payload = (src / fname).read_bytes()
        target = dest / fname
        if target.is_symlink():
            raise ValueError(f'跳过符号链接文件：{target}')
        target.write_bytes(payload)
    return dest
