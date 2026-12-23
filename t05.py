"""All-9-class T0.5 (Dungeon Set 2) acquisition guide, time estimates & live AH cost engine.

Every item ID, set ID, quest ID, NPC ID, vendor price, and drop source is verified
against `data/wow_encyclopedia.sqlite` (WoW Infinite 1.60.1, including the Infinite
custom Q8961 boss `#270451 执行官阿沙瑞尔` in Burning Steppes).
"""
from __future__ import annotations

import json
import sqlite3
from typing import Callable

import engine

# Canonical 8-piece upgrade slot ordering
SLOT_ORDER = ['wrist', 'waist', 'hands', 'feet', 'legs', 'shoulder', 'head', 'chest']
SLOT_LABELS = {
    'wrist': '手腕',
    'waist': '腰部',
    'hands': '手部',
    'feet': '脚部',
    'legs': '腿部',
    'shoulder': '肩部',
    'head': '头部',
    'chest': '胸部',
}
SLOT_STAGE = {
    'wrist': 1,
    'waist': 2,
    'hands': 2,
    'feet': 3,
    'legs': 3,
    'shoulder': 3,
    'head': 4,
    'chest': 4,
}
INV_TO_SLOT = {
    1: 'head',
    3: 'shoulder',
    5: 'chest',
    6: 'waist',
    7: 'legs',
    8: 'feet',
    9: 'wrist',
    10: 'hands',
    20: 'chest',
}

# Target milestone presets for the interactive cost/time calculator
MILESTONES = [
    dict(stage=1, pieces=1, label='阶段 1（护腕 · 1件）', short='1件'),
    dict(stage=2, pieces=3, label='阶段 2（+腰/手 · 3件）', short='3件'),
    dict(stage=3, pieces=6, label='阶段 3（+鞋/腿/肩 · 6件）', short='6件'),
    dict(stage=4, pieces=8, label='阶段 4（+头/胸 · 全套8件）', short='8件全套'),
]

# Class-specific Stage 4 Valathak summon branches (verified from quests.req_classes)
# Keys: 'mor' | 'isalien' | 'jarien' | 'kormok'
SUMMON_BRANCHES = {
    'mor': dict(
        key='mor',
        bossName='莫尔·灰蹄',
        bossId=16080,
        dungeon='黑石塔下层',
        dungeonId='lower_blackrock_spire',
        spot='黑石塔下层·烟网蛛后附近平台（使用召唤火盆）',
        matItemId=22226,
        matName='德鲁伊的遗骸',
        matWhere='希利苏斯·雷戈虫巢（雷戈异种虫洞内击杀精英虫群获取）',
        leftMatQ=8962,
        leftBossQ=8966,
        rightMatQ=8986,
        rightBossQ=8989,
    ),
    'isalien': dict(
        key='isalien',
        bossName='伊萨莉恩',
        bossId=16097,
        dungeon='厄运之槌：东',
        dungeonId='dire_maul_east',
        spot='厄运之槌东区·奥兹恩的房间神龛旁（使用召唤火盆）',
        matItemId=22227,
        matName='星风村遗物',
        matWhere='冬泉谷·霜槌巨人营地（击杀霜槌巨人/保卫者获取）',
        leftMatQ=8963,
        leftBossQ=8967,
        rightMatQ=8985,
        rightBossQ=8990,
    ),
    'jarien': dict(
        key='jarien',
        bossName='亚雷恩与索托斯',
        bossId=16101,
        bossId2=16102,
        dungeon='斯坦索姆正门',
        dungeonId='stratholme_main',
        spot='斯坦索姆血色区大厅（巴纳扎尔前庭放置召唤火盆，双首领同战）',
        matItemId=22228,
        matName='狂热光芒之剑',
        matWhere='东瘟疫之地·提尔之手（击杀血色禁卫队精英获取）',
        leftMatQ=8964,
        leftBossQ=8968,
        rightMatQ=8987,
        rightBossQ=8991,
    ),
    'kormok': dict(
        key='kormok',
        bossName='库尔莫克',
        bossId=16118,
        dungeon='通灵学院',
        dungeonId='scholomance',
        spot='通灵学院·观察室区域（使用召唤火盆，战斗中会召唤小骷髅）',
        matItemId=22229,
        matName='放逐者的灵魂灰烬',
        matWhere='希尔斯布莱德丘陵（击杀有罪的侍僧 / 僧侣获取）',
        leftMatQ=8965,
        leftBossQ=8969,
        rightMatQ=8988,
        rightBossQ=8992,
    ),
}

# Fixed NPC fees & AH-buyable quest materials per stage (shared by all 9 classes)
STAGE_META = [
    dict(
        stage=1,
        title='阶段 1 · 升级护腕',
        slots=['wrist'],
        groupSize='单人',
        hoursMin=0.5,
        hoursMax=1.5,
        summary='主城接起始任务，野外刷 15 份样品并交付 20 金与 T0 护腕，即可升级为 T0.5 护腕。',
        fixedFees=[
            dict(
                label='任务交付费用',
                copper=200000,
                note='直接交给铁炉堡德莉亚娜（联盟）或奥格瑞玛莫克瓦尔（部落）',
                npcA=16013,
                npcH=16012,
            ),
        ],
        ahMaterials=[],
        worldTasks={
            'A': ['冬泉谷刷霜刃豹（30% 掉率）收集 15 份「冬泉谷血样」(#21928)'],
            'H': ['希利苏斯刷石鞭蝎（30% 掉率）收集 15 份「希利苏斯毒液样品」(#22381)'],
        },
        tips='T0 护腕为装备绑定，拍卖行通常仅数金即可买齐，本阶段性价比极高。',
    ),
    dict(
        stage=2,
        title='阶段 2 · 升级腰带 + 手套',
        slots=['waist', 'hands'],
        groupSize='单人 / 2人',
        hoursMin=2.5,
        hoursMax=4.0,
        summary='前往加基森制作灵质提纯器，在三张 60 级地图收集灵质、击杀熔岩领主并向冬泉谷小鬼购杖，升级 T0.5 腰带与手套（含首件紫装手套）。',
        fixedFees=[
            dict(
                label='灵质提纯器制作费',
                copper=400000,
                note='任务「灵质提纯器」直接交给加基森穆克斯·玛纳斯卡波',
                npcA=16014,
                npcH=16014,
            ),
            dict(
                label='恶魔元素之杖（商人购买）',
                copper=400000,
                itemId=21939,
                note='冬泉谷暗语峡谷入口洞穴找小鬼「维尔」(58.9, 78.4) 购买',
                npcA=16015,
                npcH=16015,
            ),
        ],
        ahMaterials=[
            dict(itemId=16006, qty=1, note='工程学制作，交 Q8921'),
            dict(itemId=16203, qty=4, note='附魔分解材料，交 Q8921'),
            dict(itemId=13423, qty=10, note='炼金制作，交 Q8921'),
            dict(itemId=9061, qty=4, note='每次部署提纯器消耗 1 瓶（三地最少 3 瓶，建议备 4–6 瓶防超时）'),
        ],
        worldTasks={
            'A': [
                '燃烧平原拾取地面 25 份「火山灰」(#22338)',
                '携带提纯器与地精火箭燃油，在希利苏斯 / 冬泉谷 / 东瘟疫之地各刷 12 份灵质',
                '燃烧平原击杀 60 级元素「熔岩领主博奥克」(#16043) 取得岩浆核心（建议 2 人或备药）',
                '冬泉谷暗语峡谷入口山洞购买「恶魔元素之杖」(#21939)',
            ],
            'H': [
                '燃烧平原拾取地面 25 份「火山灰」(#22338)',
                '携带提纯器与地精火箭燃油，在希利苏斯 / 冬泉谷 / 东瘟疫之地各刷 12 份灵质',
                '燃烧平原击杀 60 级元素「熔岩领主博奥克」(#16043) 取得岩浆核心（建议 2 人或备药）',
                '冬泉谷暗语峡谷入口山洞购买「恶魔元素之杖」(#21939)',
            ],
        },
        tips='T0 腰带与手套同样为装绑，本阶段完成后即可达成 3 件套（手腕/腰带/手套，且手套已是史诗紫装），完全无需打高难副本。',
    ),
    dict(
        stage=3,
        title='阶段 3 · 升级长靴 + 护腿 + 护肩',
        slots=['feet', 'legs', 'shoulder'],
        groupSize='5人地下城',
        hoursMin=3.5,
        hoursMax=5.5,
        summary='进入核心 5 人挑战：完成 45 分钟限时斯坦索姆 DK 区救人，筹齐高阶制造材料与附魔旗帜，最后在黑石深渊竞技场 5 人击败塞尔德林小队。',
        fixedFees=[],
        ahMaterials=[
            dict(itemId=11371, qty=3, note='黑石深渊熔炉冶炼，交 Q8947'),
            dict(itemId=12810, qty=20, note='附魔熟化硬甲皮，交 Q8947'),
            dict(itemId=14342, qty=3, note='裁缝冷却产物（成本大头，裁缝可自洗），交 Q8947'),
            dict(itemId=15407, qty=4, note='制皮熟化毛皮（3天CD），交 Q8947'),
            dict(itemId=20520, qty=4, note='通灵学院小怪可顺路刷，交 Q8950'),
            dict(itemId=14344, qty=8, note='60 级蓝装分解产物，交 Q8950'),
        ],
        worldTasks={
            'A': [
                '斯坦索姆侧门（DK 区）45 分钟限时击杀瑞文戴尔男爵并救出「伊思达」（开门即计时）',
                '厄运之槌 / 黑石塔击杀食人魔收集 25 串「食人魔珠串」(#21982)',
                '厄运之槌西区击杀鬼灵收集 1 份「游荡鬼灵的精华」(#22224)',
                '5 人前往黑石深渊竞技场插旗召唤并击败「塞尔德林」(#16059) 与其 4 名随从',
            ],
            'H': [
                '斯坦索姆侧门（DK 区）45 分钟限时击杀瑞文戴尔男爵并救出「伊思达」（开门即计时）',
                '厄运之槌 / 黑石塔击杀食人魔收集 25 串「食人魔珠串」(#21982)',
                '厄运之槌西区击杀鬼灵收集 1 份「游荡鬼灵的精华」(#22224)',
                '5 人前往黑石深渊竞技场插旗召唤并击败「塞尔德林」(#16059) 与其 4 名随从',
            ],
        },
        tips='本阶段材料花费最高（月布、熟化毛皮、魔化皮）。建议先刷齐 T0 鞋子/护腿/护肩并攒齐黑暗符文，再一气呵成打 45 分钟 STSM 与 BRD 竞技场；完成后立刻拥有 6 件套效果（含史诗紫鞋）。',
    ),
    dict(
        stage=4,
        title='阶段 4 · 升级头盔 + 胸甲（终极史诗）',
        slots=['head', 'chest'],
        groupSize='5人 + 10人黑上',
        hoursMin=5.5,
        hoursMax=9.0,
        summary='黑石山寻访灵魂伯德雷，购置银色黎明空火盆并收集三道烈焰灰烬，依次完成本职业专属的左瓣 / 右瓣 5 人隐藏首领召唤，最后在 10 人黑石塔上层击败瓦塔拉克公爵升级紫头与紫胸。',
        fixedFees=[
            dict(
                label='空火盆（银色黎明军需官）',
                copper=1200000,
                baseCopper=1333333,
                itemId=22014,
                note='银色黎明友善/尊敬 9 折 120 金（中立原价 133金33银33铜；若叠加 PvP R3 折上折约 108 金）。东/西瘟疫或提瑞斯法银色黎明军需官购买。',
                npcA=11536,
                npcH=10856,
            ),
        ],
        ahMaterials=[
            dict(itemId=13512, qty=1, note='炼金合剂，交 Q8994 最后的准备'),
        ],
        worldTasks={
            'A': [
                '收集三份烈焰灰烬：黑石深渊「伊森迪奥斯」、黑石塔上层「烈焰卫士艾博希尔」、燃烧平原 62 级精英「执行官阿沙瑞尔」(#270451，坐标 72.1, 69.6，无限服专属调整）',
                '完成本职业专属【左瓣】野外材料与 5 人本召唤首领战',
                '尘泥沼泽奥卡兹岛刷斯塔莎兹纳迦收集 20 份「血藻」(#22094)（精英怪密集，建议组队）',
                '完成本职业专属【右瓣】野外材料与 5 人本召唤首领战',
                '黑石塔（上/下层）刷兽人收集 40 副「黑石护腕」(#22138) + 1 瓶超级能量合剂',
                '10 人黑石塔上层在比斯巨兽房间召唤并击杀「瓦塔拉克公爵」(#16042)，对话公爵之魂完成最终任务',
            ],
            'H': [
                '收集三份烈焰灰烬：黑石深渊「伊森迪奥斯」、黑石塔上层「烈焰卫士艾博希尔」、燃烧平原 62 级精英「执行官阿沙瑞尔」(#270451，坐标 72.1, 69.6，无限服专属调整）',
                '完成本职业专属【左瓣】野外材料与 5 人本召唤首领战',
                '尘泥沼泽奥卡兹岛刷斯塔莎兹纳迦收集 20 份「血藻」(#22094)（精英怪密集，建议组队）',
                '完成本职业专属【右瓣】野外材料与 5 人本召唤首领战',
                '黑石塔（上/下层）刷兽人收集 40 副「黑石护腕」(#22138) + 1 瓶超级能量合剂',
                '10 人黑石塔上层在比斯巨兽房间召唤并击杀「瓦塔拉克公爵」(#16042)，对话公爵之魂完成最终任务',
            ],
        },
        tips='无限服 1.60.1 已将「烈焰之王」第三份灰烬改为燃烧平原精英「执行官阿沙瑞尔」(#270451)，无需再去希利苏斯开风石！完成本阶段后即可永久保留「符咒火盆」(#22057)，随时帮队友召唤所有隐藏 Boss。',
    ),
]

# All 9 classes' exact T0 -> T0.5 mapping, quest IDs, branches, and BoP dungeon farm profiles
CLASS_SPECS = [
    dict(
        id='WARRIOR', name='战士', color='#c69b6d', armor='板甲', factionOnly='',
        t0SetId=189, t05SetId=511,
        highlight='偏输出/半坦混合属性，4 件回血特效在单刷与五人本表现不俗；T0 拾取件全部集中在三大本顺路刷。',
        recommendedMilestone=4,
        farmHoursMin=14.0, farmHoursMax=28.0,
        farmRoute='通灵学院（鞋+头）、斯坦索姆侧门（腿）、黑石塔上层（肩+胸），仅需三大本无需跑黑下/血色区。',
        leftBranch='mor', rightBranch='isalien',
        turnins=dict(
            A={1: 8912, 2: 8937, 3: 8959, 4: 9006},
            H={1: 8920, 2: 8944, 3: 9022, 4: 9013},
        ),
        bopDrops=dict(
            feet=('通灵学院', '传令官基尔图诺斯', 10506),
            legs=('斯坦索姆侧门', '瑞文戴尔男爵', 10440),
            shoulder=('黑石塔上层', '大酋长雷德·黑手', 10429),
            head=('通灵学院', '黑暗院长加丁', 1853),
            chest=('黑石塔上层', '达基萨斯将军', 10363),
        ),
    ),
    dict(
        id='ROGUE', name='潜行者', color='#fff468', armor='皮甲', factionOnly='',
        t0SetId=184, t05SetId=512,
        highlight='公认全职业性价比最高的 T0.5 套装！4 件套「攻击几率回 20 能量」极强，很多盗贼优先冲 4 件甚至全 8 件。',
        recommendedMilestone=4,
        farmHoursMin=16.0, farmHoursMax=32.0,
        farmRoute='通灵学院（鞋+头）、斯坦索姆侧门（腿）、斯坦索姆正门（肩·炮手威利）、黑石塔上层（胸）。',
        leftBranch='jarien', rightBranch='isalien',
        turnins=dict(
            A={1: 8910, 2: 8935, 3: 8956, 4: 9004},
            H={1: 8917, 2: 8941, 3: 9020, 4: 9010},
        ),
        bopDrops=dict(
            feet=('通灵学院', '血骨傀儡', 11622),
            legs=('斯坦索姆侧门', '瑞文戴尔男爵', 10440),
            shoulder=('斯坦索姆正门', '炮手威利', 10997),
            head=('通灵学院', '黑暗院长加丁', 1853),
            chest=('黑石塔上层', '达基萨斯将军', 10363),
        ),
    ),
    dict(
        id='MAGE', name='法师', color='#3fc7eb', armor='布甲', factionOnly='',
        t0SetId=181, t05SetId=517,
        highlight='提供高耐智与法伤及全抗，4 件受击冰环控场与 6 件 +23 法伤在 AOE 刷本与 PvP 中非常实用。',
        recommendedMilestone=3,
        farmHoursMin=16.0, farmHoursMax=32.0,
        farmRoute='通灵学院（肩+头）、斯坦索姆正门（鞋·稀有弗雷斯特恩，需多留意刷新）、斯坦索姆侧门（腿）、黑石塔上层（胸）。',
        leftBranch='mor', rightBranch='jarien',
        turnins=dict(
            A={1: 8907, 2: 8932, 3: 8953, 4: 9001},
            H={1: 8915, 2: 8939, 3: 9018, 4: 9014},
        ),
        bopDrops=dict(
            feet=('斯坦索姆正门', '弗雷斯特恩（稀有）', 10558),
            legs=('斯坦索姆侧门', '瑞文戴尔男爵', 10440),
            shoulder=('通灵学院', '莱斯·霜语', 10508),
            head=('通灵学院', '黑暗院长加丁', 1853),
            chest=('黑石塔上层', '达基萨斯将军', 10363),
        ),
    ),
    dict(
        id='HUNTER', name='猎人', color='#aad372', armor='锁甲', factionOnly='',
        t0SetId=186, t05SetId=515,
        highlight='高敏耐+命中/攻强组合，4 件回蓝特效显著提升续航，单刷阶段 1–2 速度全职业最快。',
        recommendedMilestone=4,
        farmHoursMin=16.0, farmHoursMax=32.0,
        farmRoute='斯坦索姆侧门（鞋+腿）、黑石塔下层（肩·维姆萨拉克）、通灵学院（头）、黑石塔上层（胸）。',
        leftBranch='jarien', rightBranch='kormok',
        turnins=dict(
            A={1: 8906, 2: 8931, 3: 8952, 4: 9000},
            H={1: 8914, 2: 8938, 3: 9017, 4: 9008},
        ),
        bopDrops=dict(
            feet=('斯坦索姆侧门', '奈鲁布恩坎', 10437),
            legs=('斯坦索姆侧门', '瑞文戴尔男爵', 10440),
            shoulder=('黑石塔下层', '维姆萨拉克', 9568),
            head=('通灵学院', '黑暗院长加丁', 1853),
            chest=('黑石塔上层', '达基萨斯将军', 10363),
        ),
    ),
    dict(
        id='WARLOCK', name='术士', color='#9b8cff', armor='布甲', factionOnly='',
        t0SetId=183, t05SetId=518,
        highlight='高耐高法伤且附带法术命中，团本前过渡与 PvP 表现均衡；T0 拾取件仅需三大本即可刷齐。',
        recommendedMilestone=4,
        farmHoursMin=14.0, farmHoursMax=28.0,
        farmRoute='斯坦索姆侧门（鞋+腿）、通灵学院（肩+头）、黑石塔上层（胸），三大本闭环效率很高。',
        leftBranch='isalien', rightBranch='kormok',
        turnins=dict(
            A={1: 8911, 2: 8936, 3: 8958, 4: 9005},
            H={1: 8919, 2: 8943, 3: 9021, 4: 9012},
        ),
        bopDrops=dict(
            feet=('斯坦索姆侧门', '安娜丝塔丽男爵夫人', 10436),
            legs=('斯坦索姆侧门', '瑞文戴尔男爵', 10440),
            shoulder=('通灵学院', '詹迪斯·巴罗夫', 10503),
            head=('通灵学院', '黑暗院长加丁', 1853),
            chest=('黑石塔上层', '达基萨斯将军', 10363),
        ),
    ),
    dict(
        id='PRIEST', name='牧师', color='#f0f4fa', armor='布甲', factionOnly='',
        t0SetId=182, t05SetId=514,
        highlight='兼顾治疗/法伤与精神回蓝，4 件套受击几率给目标加护盾；T0 拾取件全部在三大本顺路获取。',
        recommendedMilestone=3,
        farmHoursMin=14.0, farmHoursMax=28.0,
        farmRoute='斯坦索姆侧门（鞋+腿）、黑石塔上层（肩+胸）、通灵学院（头），三大本顺路刷完。',
        leftBranch='kormok', rightBranch='jarien',
        turnins=dict(
            A={1: 8909, 2: 8934, 3: 8955, 4: 9003},
            H={1: 8916, 2: 8940, 3: 9019, 4: 9009},
        ),
        bopDrops=dict(
            feet=('斯坦索姆侧门', '苍白的玛勒基', 10438),
            legs=('斯坦索姆侧门', '瑞文戴尔男爵', 10440),
            shoulder=('黑石塔上层', '索拉卡·火冠', 10264),
            head=('通灵学院', '黑暗院长加丁', 1853),
            chest=('黑石塔上层', '达基萨斯将军', 10363),
        ),
    ),
    dict(
        id='DRUID', name='德鲁伊', color='#ff7c0a', armor='皮甲', factionOnly='',
        t0SetId=185, t05SetId=513,
        highlight='全能混合属性套装，4 件套「施法/攻击几率回复能量、怒气或法力」，对多修德鲁伊尤其友好。',
        recommendedMilestone=4,
        farmHoursMin=18.0, farmHoursMax=34.0,
        farmRoute='黑石塔下层（鞋·烟网蛛后 + 肩·奴役者基兹鲁尔）、斯坦索姆侧门（腿）、通灵学院（头）、黑石塔上层（胸），需跑四大本。',
        leftBranch='isalien', rightBranch='mor',
        turnins=dict(
            A={1: 8905, 2: 8926, 3: 8951, 4: 8999},
            H={1: 8913, 2: 8927, 3: 9016, 4: 9007},
        ),
        bopDrops=dict(
            feet=('黑石塔下层', '烟网蛛后', 10596),
            legs=('斯坦索姆侧门', '瑞文戴尔男爵', 10440),
            shoulder=('黑石塔下层', '奴役者基兹鲁尔', 10268),
            head=('通灵学院', '黑暗院长加丁', 1853),
            chest=('黑石塔上层', '达基萨斯将军', 10363),
        ),
    ),
    dict(
        id='PALADIN', name='圣骑士', color='#f48cba', armor='板甲', factionOnly='A',
        t0SetId=188, t05SetId=516,
        highlight='联盟专属混合板甲，集力量/智力/法伤于一体，极适合防骑群拉与惩戒/法伤骑过渡。',
        recommendedMilestone=4,
        farmHoursMin=16.0, farmHoursMax=32.0,
        farmRoute='斯坦索姆正门（鞋·大十字军达索汉/巴纳扎尔）、斯坦索姆侧门（腿）、黑石塔上层（肩·比斯巨兽 + 胸）、通灵学院（头）。',
        leftBranch='kormok', rightBranch='mor',
        turnins=dict(
            A={1: 8908, 2: 8933, 3: 8954, 4: 9002},
            H={},
        ),
        bopDrops=dict(
            feet=('斯坦索姆正门', '大十字军战士达索汉 / 巴纳扎尔', 10812),
            legs=('斯坦索姆侧门', '瑞文戴尔男爵', 10440),
            shoulder=('黑石塔上层', '比斯巨兽', 10430),
            head=('通灵学院', '黑暗院长加丁', 1853),
            chest=('黑石塔上层', '达基萨斯将军', 10363),
        ),
    ),
    dict(
        id='SHAMAN', name='萨满祭司', color='#3b9eff', armor='锁甲', factionOnly='H',
        t0SetId=187, t05SetId=519,
        highlight='部落专属多修锁甲，兼具智力/法伤/耐力与 4 件套回蓝触发，元素/增强/恢复过渡均好用。',
        recommendedMilestone=4,
        farmHoursMin=16.0, farmHoursMax=32.0,
        farmRoute='黑石塔下层（鞋·欧莫克大王）、黑石塔上层（肩·雷德/盖斯 + 胸）、斯坦索姆侧门（腿）、通灵学院（头）。',
        leftBranch='kormok', rightBranch='mor',
        turnins=dict(
            A={},
            H={1: 8918, 2: 8942, 3: 8957, 4: 9011},
        ),
        bopDrops=dict(
            feet=('黑石塔下层', '欧莫克大王', 9196),
            legs=('斯坦索姆侧门', '瑞文戴尔男爵', 10440),
            shoulder=('黑石塔上层', '盖斯 / 大酋长雷德·黑手', 10339),
            head=('通灵学院', '黑暗院长加丁', 1853),
            chest=('黑石塔上层', '达基萨斯将军', 10363),
        ),
    ),
]

CLASS_BY_ID = {c['id']: c for c in CLASS_SPECS}
SET_TO_CLASS = {}
for _c in CLASS_SPECS:
    SET_TO_CLASS[_c['t0SetId']] = (_c, 't0')
    SET_TO_CLASS[_c['t05SetId']] = (_c, 't05')


def _price_item(item_id: int, qty: int, book: dict | None, vendors: dict | None) -> dict:
    """Compute live acquisition cost for `qty` units of `item_id` using market depth."""
    if not book:
        return dict(unitCost=None, cost=None, avail=0, source='', thin=False, missing=True)
    row = book.get(item_id) or {}
    levels = row.get('levels', ())
    offer = (vendors or {}).get(item_id)
    avail = int(row.get('units', row.get('quantity', 0)) or 0)
    res = engine.buy(levels, qty, offer)
    if res is not None:
        total, ah_u, _, npc_u = res
        src = 'npc' if (npc_u > 0 and ah_u == 0) else ('mix' if (npc_u > 0 and ah_u > 0) else 'ah')
        unit = int(round(total / max(1, qty)))
        return dict(unitCost=unit, cost=int(total), avail=avail, source=src, thin=False, missing=False)
    low = row.get('low')
    if low:
        unit = int(low)
        return dict(unitCost=unit, cost=unit * qty, avail=avail, source='ah', thin=True, missing=False)
    return dict(unitCost=None, cost=None, avail=avail, source='', thin=False, missing=True)


def _stage_quests(cls_spec: dict, faction: str, stage: int, qmap: dict[int, dict]) -> list[dict]:
    """Return ordered clickable quest steps for a given class, faction, and stage."""
    fac = cls_spec['factionOnly'] or ('A' if faction == 'A' else 'H')
    turnin = cls_spec['turnins'].get(fac, {}).get(stage)
    left = SUMMON_BRANCHES[cls_spec['leftBranch']]
    right = SUMMON_BRANCHES[cls_spec['rightBranch']]

    if stage == 1:
        qids = [turnin]
    elif stage == 2:
        qids = [
            8922 if fac == 'A' else 8923,
            8921,
            8924,
            8925,
            8928,
            turnin,
        ]
    elif stage == 3:
        qids = [
            8929 if fac == 'A' else 8930,
            8945,
            8946,
            8947,
            8948,
            8949,
            8950,
            9015,
            turnin,
        ]
    else:
        qids = [
            8960 if fac == 'A' else 9032,
            8961,
            left['leftMatQ'],
            left['leftBossQ'],
            8970,
            right['rightMatQ'],
            right['rightBossQ'],
            8994,
            8995,
            8996,
            8997 if fac == 'A' else 8998,
            turnin,
        ]

    steps = []
    for qid in qids:
        if not qid:
            continue
        q = qmap.get(qid)
        if not q:
            continue
        tag = ''
        if qid == turnin:
            tag = '交付升级'
        elif qid in (left['leftMatQ'], left['leftBossQ']):
            tag = f"职业左瓣·{left['dungeon']}"
        elif qid in (right['rightMatQ'], right['rightBossQ']):
            tag = f"职业右瓣·{right['dungeon']}"
        elif qid == 8945:
            tag = '45分钟限时'
        elif qid == 9015:
            tag = '5人竞技场'
        elif qid == 8961:
            tag = '无限服调整'
        elif qid == 8995:
            tag = '10人最终战'
        steps.append(dict(
            id=qid,
            name=q['name'],
            zone=q['zone'],
            obj=q['obj'],
            tag=tag,
            isTurnin=(qid == turnin),
            isBranch=(qid in (left['leftMatQ'], left['leftBossQ'], right['rightMatQ'], right['rightBossQ'])),
        ))
    return steps


def _load_core_maps(con: sqlite3.Connection, item_summary_fn: Callable, book: dict | None):
    """Batch-fetch sets, items, drop rates, and quests referenced across all 9 classes."""
    set_ids = [c['t0SetId'] for c in CLASS_SPECS] + [c['t05SetId'] for c in CLASS_SPECS]
    ph = ','.join('?' for _ in set_ids)
    sets_raw = {
        r['id']: dict(
            id=r['id'],
            name=r['name'],
            itemIds=json.loads(r['item_ids_json'] or '[]'),
            bonuses=json.loads(r['bonuses_json'] or '[]'),
        )
        for r in con.execute(f'SELECT id, name, item_ids_json, bonuses_json FROM item_sets WHERE id IN ({ph})', set_ids)
    }

    all_iids = set()
    for s in sets_raw.values():
        all_iids.update(s['itemIds'])
    for st in STAGE_META:
        for m in st['ahMaterials']:
            all_iids.add(m['itemId'])
        for f in st['fixedFees']:
            if f.get('itemId'):
                all_iids.add(f['itemId'])
    for b in SUMMON_BRANCHES.values():
        all_iids.add(b['matItemId'])

    iph = ','.join('?' for _ in all_iids)
    items_map = {}
    for r in con.execute(f'SELECT * FROM items WHERE id IN ({iph})', list(all_iids)):
        s = item_summary_fn(r, book)
        s['bondingId'] = int(r['bonding'] or 0)
        items_map[r['id']] = s

    # Fetch exact drop rates for all BoP T0 pieces
    t0_iids = []
    for c in CLASS_SPECS:
        t0_iids.extend(sets_raw.get(c['t0SetId'], {}).get('itemIds', []))
    drop_rates = {}
    if t0_iids:
        tph = ','.join('?' for _ in t0_iids)
        for r in con.execute(
            f'SELECT item_id, npc_id, rate FROM item_drops WHERE item_id IN ({tph})', t0_iids
        ):
            drop_rates[(r['item_id'], r['npc_id'])] = r['rate']

    # Fetch all T0.5 quests 8905..9032
    qmap = {}
    for r in con.execute(
        'SELECT id, name, zone_name, faction, objectives_text_json FROM quests WHERE id BETWEEN 8905 AND 9032'
    ):
        objs = json.loads(r['objectives_text_json'] or '[]')
        qmap[r['id']] = dict(
            id=r['id'],
            name=r['name'],
            zone=r['zone_name'] or '',
            faction=r['faction'] or 'N',
            obj=' '.join(objs),
        )
    return sets_raw, items_map, drop_rates, qmap


def build_guide(
    con: sqlite3.Connection,
    item_summary_fn: Callable,
    book: dict | None = None,
    vendors: dict | None = None,
    faction: str = 'H',
) -> dict:
    """Build complete all-9-class T0.5 guide payload with live market pricing."""
    fac = 'A' if str(faction).upper().startswith('A') else 'H'
    sets_raw, items_map, drop_rates, qmap = _load_core_maps(con, item_summary_fn, book)

    # Pre-price shared stage AH materials once
    priced_stage_mats: dict[int, list[dict]] = {}
    shared_stage_totals: dict[int, dict] = {}
    for st in STAGE_META:
        s_num = st['stage']
        fixed_total = sum(f['copper'] for f in st['fixedFees'])
        mats_out = []
        mat_cost = 0
        missing_count = 0
        for m in st['ahMaterials']:
            iid = m['itemId']
            qty = m['qty']
            info = items_map.get(iid, dict(id=iid, name=f'物品 #{iid}', icon=0, quality=1))
            pr = _price_item(iid, qty, book, vendors)
            if pr['cost'] is not None:
                mat_cost += pr['cost']
            else:
                missing_count += 1
            mats_out.append(dict(
                id=iid,
                name=info['name'],
                icon=info.get('icon', 0),
                quality=info.get('quality', 1),
                qty=qty,
                stage=s_num,
                note=m['note'],
                unitCost=pr['unitCost'],
                cost=pr['cost'],
                avail=pr['avail'],
                source=pr['source'],
                thin=pr['thin'],
                missing=pr['missing'],
            ))
        priced_stage_mats[s_num] = mats_out
        shared_stage_totals[s_num] = dict(
            fixedCopper=fixed_total,
            matCopper=mat_cost,
            questCopper=fixed_total + mat_cost,
            missingMats=missing_count,
            hoursMin=st['hoursMin'],
            hoursMax=st['hoursMax'],
        )

    classes_out = []
    for c in CLASS_SPECS:
        eff_fac = c['factionOnly'] or fac
        t0_set = sets_raw.get(c['t0SetId'], dict(id=c['t0SetId'], name='T0', itemIds=[], bonuses=[]))
        t05_set = sets_raw.get(c['t05SetId'], dict(id=c['t05SetId'], name='T0.5', itemIds=[], bonuses=[]))

        t0_by_slot = {}
        for iid in t0_set['itemIds']:
            it = items_map.get(iid)
            if it:
                sl = INV_TO_SLOT.get(it.get('invType', 0))
                if sl:
                    t0_by_slot[sl] = it
        t05_by_slot = {}
        for iid in t05_set['itemIds']:
            it = items_map.get(iid)
            if it:
                sl = INV_TO_SLOT.get(it.get('invType', 0))
                if sl:
                    t05_by_slot[sl] = it

        pieces = []
        boe_by_stage = {1: 0, 2: 0, 3: 0, 4: 0}
        boe_missing_by_stage = {1: 0, 2: 0, 3: 0, 4: 0}
        boe_items = []
        for sl in SLOT_ORDER:
            st_num = SLOT_STAGE[sl]
            t0_it = t0_by_slot.get(sl)
            t05_it = t05_by_slot.get(sl)
            is_boe = bool(t0_it and t0_it.get('bondingId') == 2)
            pr = _price_item(t0_it['id'], 1, book, vendors) if (t0_it and is_boe) else None
            if is_boe and pr:
                if pr['cost'] is not None:
                    boe_by_stage[st_num] += pr['cost']
                else:
                    boe_missing_by_stage[st_num] += 1
                boe_items.append(dict(
                    id=t0_it['id'],
                    name=t0_it['name'],
                    icon=t0_it.get('icon', 0),
                    quality=t0_it.get('quality', 3),
                    slot=SLOT_LABELS[sl],
                    stage=st_num,
                    unitCost=pr['unitCost'],
                    cost=pr['cost'],
                    avail=pr['avail'],
                    thin=pr['thin'],
                    missing=pr['missing'],
                ))
            bop_info = c['bopDrops'].get(sl)
            drop_rate = None
            bop_drop = None
            if bop_info and t0_it:
                dng_name, boss_name, npc_id = bop_info
                dng_id_map = {
                    '通灵学院': 'scholomance',
                    '斯坦索姆侧门': 'stratholme_service',
                    '斯坦索姆正门': 'stratholme_main',
                    '黑石塔上层': 'upper_blackrock_spire',
                    '黑石塔下层': 'lower_blackrock_spire',
                }
                drop_rate = drop_rates.get((t0_it['id'], npc_id))
                bop_drop = dict(
                    dungeon=dng_name,
                    dungeonId=dng_id_map.get(dng_name, ''),
                    boss=boss_name,
                    npcId=npc_id,
                    rate=drop_rate,
                )
            turnin_qid = c['turnins'].get(eff_fac, {}).get(st_num)
            turnin_q = qmap.get(turnin_qid) if turnin_qid else None
            pieces.append(dict(
                slotKey=sl,
                slot=SLOT_LABELS[sl],
                stage=st_num,
                isBoe=is_boe,
                t0=t0_it,
                t05=t05_it,
                boePrice=pr['cost'] if pr else None,
                boeAvail=pr['avail'] if pr else 0,
                boeMissing=bool(pr['missing']) if pr else False,
                bopDrop=bop_drop,
                turninQuest=dict(id=turnin_qid, name=turnin_q['name']) if turnin_q else None,
            ))

        left_b = SUMMON_BRANCHES[c['leftBranch']]
        right_b = SUMMON_BRANCHES[c['rightBranch']]

        stages_out = []
        cum_fixed = 0
        cum_mat = 0
        cum_boe = 0
        cum_h_min = 0.0
        cum_h_max = 0.0
        cum_missing_mats = 0
        cum_missing_boe = 0
        for st in STAGE_META:
            s_num = st['stage']
            tot = shared_stage_totals[s_num]
            boe_c = boe_by_stage[s_num]
            boe_m = boe_missing_by_stage[s_num]
            cum_fixed += tot['fixedCopper']
            cum_mat += tot['matCopper']
            cum_boe += boe_c
            cum_h_min += st['hoursMin']
            cum_h_max += st['hoursMax']
            cum_missing_mats += tot['missingMats']
            cum_missing_boe += boe_m

            world_tasks = list(st['worldTasks'].get(eff_fac, st['worldTasks']['H']))
            branch_info = None
            if s_num == 4:
                branch_info = dict(
                    left=dict(
                        bossName=left_b['bossName'],
                        bossId=left_b['bossId'],
                        dungeon=left_b['dungeon'],
                        dungeonId=left_b['dungeonId'],
                        spot=left_b['spot'],
                        matItemId=left_b['matItemId'],
                        matName=left_b['matName'],
                        matWhere=left_b['matWhere'],
                        matQuestId=left_b['leftMatQ'],
                        bossQuestId=left_b['leftBossQ'],
                    ),
                    right=dict(
                        bossName=right_b['bossName'],
                        bossId=right_b['bossId'],
                        dungeon=right_b['dungeon'],
                        dungeonId=right_b['dungeonId'],
                        spot=right_b['spot'],
                        matItemId=right_b['matItemId'],
                        matName=right_b['matName'],
                        matWhere=right_b['matWhere'],
                        matQuestId=right_b['rightMatQ'],
                        bossQuestId=right_b['rightBossQ'],
                    ),
                )
                world_tasks[1] = f"【职业左瓣】前往{left_b['matWhere']}获取「{left_b['matName']}」，再赴{left_b['dungeon']}召唤击杀「{left_b['bossName']}」"
                world_tasks[3] = f"【职业右瓣】前往{right_b['matWhere']}获取「{right_b['matName']}」，再赴{right_b['dungeon']}召唤击杀「{right_b['bossName']}」"

            fixed_list = []
            for f in st['fixedFees']:
                npc_id = f.get('npcA') if eff_fac == 'A' else f.get('npcH')
                fixed_list.append(dict(
                    label=f['label'],
                    copper=f['copper'],
                    baseCopper=f.get('baseCopper', f['copper']),
                    itemId=f.get('itemId', 0),
                    npcId=npc_id or 0,
                    note=f['note'],
                ))

            stages_out.append(dict(
                stage=s_num,
                title=st['title'],
                slots=[SLOT_LABELS[x] for x in st['slots']],
                groupSize=st['groupSize'],
                hoursMin=st['hoursMin'],
                hoursMax=st['hoursMax'],
                summary=st['summary'],
                tips=st['tips'],
                fixedFees=fixed_list,
                ahMaterials=priced_stage_mats[s_num],
                boeItems=[x for x in boe_items if x['stage'] == s_num],
                worldTasks=world_tasks,
                quests=_stage_quests(c, eff_fac, s_num, qmap),
                branch=branch_info,
                fixedCopper=tot['fixedCopper'],
                matCopper=tot['matCopper'],
                questCopper=tot['questCopper'],
                boeCopper=boe_c,
                totalWithBoeCopper=tot['questCopper'] + boe_c,
                missingMats=tot['missingMats'],
                missingBoe=boe_m,
                cumFixedCopper=cum_fixed,
                cumMatCopper=cum_mat,
                cumQuestCopper=cum_fixed + cum_mat,
                cumBoeCopper=cum_boe,
                cumTotalWithBoeCopper=cum_fixed + cum_mat + cum_boe,
                cumHoursMin=round(cum_h_min, 1),
                cumHoursMax=round(cum_h_max, 1),
                cumMissingMats=cum_missing_mats,
                cumMissingBoe=cum_missing_boe,
            ))

        classes_out.append(dict(
            id=c['id'],
            name=c['name'],
            color=c['color'],
            armor=c['armor'],
            factionOnly=c['factionOnly'],
            effectiveFaction=eff_fac,
            t0SetId=c['t0SetId'],
            t0SetName=t0_set['name'],
            t05SetId=c['t05SetId'],
            t05SetName=t05_set['name'],
            t05Bonuses=t05_set['bonuses'],
            highlight=c['highlight'],
            recommendedMilestone=c['recommendedMilestone'],
            farmHoursMin=c['farmHoursMin'],
            farmHoursMax=c['farmHoursMax'],
            farmRoute=c['farmRoute'],
            pieces=pieces,
            boeItems=boe_items,
            stages=stages_out,
            summary=dict(
                fixedCopper=cum_fixed,
                matCopper=cum_mat,
                questCopper=cum_fixed + cum_mat,
                boeCopper=cum_boe,
                totalWithBoeCopper=cum_fixed + cum_mat + cum_boe,
                questHoursMin=round(cum_h_min, 1),
                questHoursMax=round(cum_h_max, 1),
                farmHoursMin=c['farmHoursMin'],
                farmHoursMax=c['farmHoursMax'],
                allHoursMin=round(cum_h_min + c['farmHoursMin'], 1),
                allHoursMax=round(cum_h_max + c['farmHoursMax'], 1),
                missingMats=cum_missing_mats,
                missingBoe=cum_missing_boe,
            ),
        ))

    shared_fixed = sum(shared_stage_totals[i]['fixedCopper'] for i in (1, 2, 3, 4))
    shared_mats = sum(shared_stage_totals[i]['matCopper'] for i in (1, 2, 3, 4))
    shared_missing = sum(shared_stage_totals[i]['missingMats'] for i in (1, 2, 3, 4))
    return dict(
        hasMarket=bool(book),
        faction=fac,
        milestones=MILESTONES,
        shared=dict(
            fixedCopper=shared_fixed,
            matCopper=shared_mats,
            questCopper=shared_fixed + shared_mats,
            missingMats=shared_missing,
            questHoursMin=round(sum(s['hoursMin'] for s in STAGE_META), 1),
            questHoursMax=round(sum(s['hoursMax'] for s in STAGE_META), 1),
            npcBreakdown='阶段1交付 20金 + 阶段2提纯器 40金 + 恶魔元素之杖 40金 + 阶段4银色黎明空火盆 120金（尊敬9折，原价133.33金）',
        ),
        classes=classes_out,
    )


def set_link_summary(
    con: sqlite3.Connection,
    set_id: int,
    item_summary_fn: Callable,
    book: dict | None = None,
    vendors: dict | None = None,
) -> dict | None:
    """Return compact T0.5 upgrade metadata when viewing a T0 (181-189) or T0.5 (511-519) set."""
    pair = SET_TO_CLASS.get(int(set_id))
    if not pair:
        return None
    cls_spec, tier = pair
    partner_id = cls_spec['t05SetId'] if tier == 't0' else cls_spec['t0SetId']
    pr_row = con.execute('SELECT name FROM item_sets WHERE id=?', (partner_id,)).fetchone()
    partner_name = pr_row['name'] if pr_row else ''

    # Compute live shared quest cost + this class's BoE T0 3pc cost quickly
    fixed_copper = sum(f['copper'] for st in STAGE_META for f in st['fixedFees'])
    mat_copper = 0
    missing_mats = 0
    for st in STAGE_META:
        for m in st['ahMaterials']:
            p = _price_item(m['itemId'], m['qty'], book, vendors)
            if p['cost'] is not None:
                mat_copper += p['cost']
            else:
                missing_mats += 1

    t0_row = con.execute('SELECT item_ids_json FROM item_sets WHERE id=?', (cls_spec['t0SetId'],)).fetchone()
    t0_iids = json.loads(t0_row['item_ids_json'] or '[]') if t0_row else []
    boe_copper = 0
    missing_boe = 0
    if t0_iids:
        ph = ','.join('?' for _ in t0_iids)
        for r in con.execute(f'SELECT id FROM items WHERE id IN ({ph}) AND bonding=2', t0_iids):
            p = _price_item(r['id'], 1, book, vendors)
            if p['cost'] is not None:
                boe_copper += p['cost']
            else:
                missing_boe += 1

    q_min = round(sum(s['hoursMin'] for s in STAGE_META), 1)
    q_max = round(sum(s['hoursMax'] for s in STAGE_META), 1)
    return dict(
        tier=tier,
        classId=cls_spec['id'],
        className=cls_spec['name'],
        color=cls_spec['color'],
        armor=cls_spec['armor'],
        factionOnly=cls_spec['factionOnly'],
        partnerSetId=partner_id,
        partnerSetName=partner_name,
        hasMarket=bool(book),
        fixedCopper=fixed_copper,
        matCopper=mat_copper,
        questCopper=fixed_copper + mat_copper,
        boeCopper=boe_copper,
        totalWithBoeCopper=fixed_copper + mat_copper + boe_copper,
        missingMats=missing_mats,
        missingBoe=missing_boe,
        questHoursMin=q_min,
        questHoursMax=q_max,
        farmHoursMin=cls_spec['farmHoursMin'],
        farmHoursMax=cls_spec['farmHoursMax'],
        highlight=cls_spec['highlight'],
    )
