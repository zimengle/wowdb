"""Personal Assistant Session Planner & Growth Roadmap Engine for Goldvein.

Takes a live analyzed character snapshot (from `character.analyze_character`),
the player's available online duration (`hours`), goal (`gold` | `gear` | `balanced`),
playstyle (`any` | `solo` | `group`), and cash preference (`useCash`), and builds:
  1. A time-budgeted, minute-by-minute action plan for THIS session
  2. A multi-horizon future growth roadmap (7d / 14d / 30d wealth & gear forecast,
     dungeon/raid drop-density ranking, AH upgrade ETA, and bottleneck diagnosis).
"""
from __future__ import annotations

from collections import defaultdict
from math import ceil
from typing import Any

import engine
import halls

# Live-priced Classic & Infinite 1.60.1 farming routes (verified item IDs)
FARM_ROUTES: list[dict[str, Any]] = [
    dict(
        id='herb_60', name='东瘟疫 / 冬泉谷双采草药巡线', reqProf='herbalism', minProf=275, minLv=55, group=False,
        items=[(13468, 0.7), (13466, 10), (13467, 8), (13465, 10)],
        note='紧盯黑莲花刷新点并顺手收瘟疫花、冰盖草与山鼠草，团本消耗品刚需极易出货',
    ),
    dict(
        id='mine_60', name='东瘟疫 / 艾萨拉富瑟银矿脉巡线', reqProf='mining', minProf=275, minLv=55, group=False,
        items=[(12363, 1.8), (12359, 14), (248819, 0.4)],
        note='优先挖富瑟银矿脉赌奥术水晶与无限服邪能水晶，瑟银锭自用转化或直卖皆可',
    ),
    dict(
        id='skin_60', name='安戈洛环形山魔暴龙剥皮线', reqProf='skinning', minProf=250, minLv=52, group=False,
        items=[(15417, 6), (8171, 2)],
        note='定点巡逻魔暴龙刷新点，魔暴龙皮与硬甲毛皮是制皮毕业装核心耗材',
    ),
    dict(
        id='water_elem', name='艾萨拉 / 东瘟疫水元素刷水之精华', reqProf='', minProf=0, minLv=55, group=False,
        items=[(7080, 5.5)],
        note='单人零组队门槛，水之精华单价高且流动性极佳',
    ),
    dict(
        id='felcloth', name='艾萨拉 / 费伍德萨特营地刷恶魔布', reqProf='', minProf=0, minLv=54, group=False,
        items=[(14256, 7.5), (14047, 36)],
        note='恶魔布既是裁缝月布刚需材料又可直挂 AH，顺带产大量符文布与绿装',
    ),
    dict(
        id='strat_orb', name='斯坦索姆血色区正义宝珠队', reqProf='', minProf=0, minLv=58, group=True,
        items=[(12811, 2.2), (14047, 35)],
        note='十字军附魔刚需正义宝珠，同时可摸 5 人本毕业蓝紫装与附魔拆解材料',
    ),
    dict(
        id='fire_elem', name='安戈洛火山 / 灼热峡谷刷火焰精华', reqProf='', minProf=0, minLv=52, group=False,
        items=[(7078, 5.5)],
        note='火焰精华与元素火焰稳定产出，适合单人碎片时间刷金',
    ),
    dict(
        id='mid_cloth', name='血色修道院 / 祖尔法拉克刷布与绿装', reqProf='', minProf=0, minLv=32, maxLv=54, group=False,
        items=[(4338, 40), (14047, 15)],
        note='兼顾经验升级与布料/绿装卖店收益，稳步攒坐骑与满级启动资金',
    ),
    dict(
        id='low_gather', name='野外顺路任务 + 采集/剥皮攒启动金', reqProf='', minProf=0, minLv=1, maxLv=35, group=False,
        items=[],
        note='低等级阶段升级优先级最高，任务奖励金币与顺手采集足够支撑学技能与买包',
    ),
]

GOAL_LABELS = {
    'gold': '专注赚金',
    'gear': '专注提升装备',
    'balanced': '均衡推进（赚金 + 提升）',
}
PLAYSTYLE_LABELS = {
    'any': '单人 / 组队均可',
    'solo': '仅单人玩法',
    'group': '优先组队副本 / 团本',
}


def _fmt_g(copper: int) -> str:
    g = copper / 10000.0
    if abs(g) >= 10:
        return f'{g:.1f} 金'
    if abs(g) >= 1:
        return f'{g:.2f} 金'
    return f'{round(copper / 100)} 银'


def _aggregate_gear_targets(analysis: dict, hl: halls.Halls, book: dict) -> tuple[list[dict], list[dict]]:
    """Aggregate all genuine gear upgrades for this character by Dungeon/Raid and by Quest."""
    p = analysis['profile']
    gr = analysis['gearRecs']
    cls_u = p['cls']
    spec = gr['spec']
    stage = gr['stage']

    bis_main = hl.gear_bis(cls_u, spec, stage, book)
    bis_pre = hl.gear_bis(cls_u, spec, 'pre', book) if stage == 'p1' else None

    # Build slot current score & equipped id lookup from gearRecs
    slot_info: dict[str, dict] = {}
    for s in gr.get('slots') or []:
        slot_info[s['slot']] = s

    # Map character lockouts by normalized name
    lock_by_name: dict[str, dict] = {}
    for lk in (analysis.get('details', {}).get('lockouts') or []):
        if lk.get('active'):
            lock_by_name[lk['n'].strip()] = lk

    d_buckets: dict[str, dict] = {}
    q_buckets: dict[int, dict] = {}

    pools = [bis_main] + ([bis_pre] if bis_pre else [])
    for bis_obj in pools:
        for sk, s_meta in slot_info.items():
            if s_meta['status'] == 'bis':
                continue
            cur_id = (s_meta.get('curItem') or {}).get('id', 0)
            cur_sc = float(s_meta.get('curScore') or 0)
            cur_rank = int(s_meta.get('curRank') or 0)
            ranked = bis_obj['slots'].get(sk) or []
            for cand in ranked[:6]:
                cid = cand['id']
                if cid == cur_id:
                    continue
                csc = float(cand.get('score') or 0)
                if cur_id > 0 and csc <= cur_sc and (cur_rank == 0 or cand.get('rank', 99) >= cur_rank):
                    continue
                delta = round(max(1.0, csc - cur_sc), 1)
                for src in (cand.get('sources') or []):
                    kind = src.get('kind')
                    if src.get('linkType') == 'dungeon' and src.get('linkId'):
                        did = str(src['linkId'])
                        txt = str(src.get('text') or did)
                        dname = txt.split(' · ')[0].strip()
                        boss = txt.split(' · ')[1].strip() if ' · ' in txt else ''
                        is_raid = (kind == 'raid')
                        b = d_buckets.setdefault(did, dict(
                            id=did, name=dname, isRaid=is_raid,
                            runMin=90 if is_raid else 42,
                            bySlot={},
                        ))
                        prev = b['bySlot'].get(sk)
                        if not prev or delta > prev['deltaScore']:
                            b['bySlot'][sk] = dict(
                                slot=sk, slotLabel=s_meta['slotLabel'],
                                itemId=cid, name=cand['name'], icon=cand.get('icon', 0),
                                quality=cand.get('quality', 3), ilvl=cand.get('ilvl', 0),
                                rank=cand.get('rank', 0), boss=boss, deltaScore=delta,
                            )
                    elif kind == 'quest' and src.get('linkType') == 'quest' and src.get('linkId'):
                        qid = int(src['linkId'])
                        prev_q = q_buckets.get(qid)
                        if not prev_q or delta > prev_q['deltaScore']:
                            q_buckets[qid] = dict(
                                questId=qid, questName=str(src.get('text') or f'任务 #{qid}'),
                                slot=sk, slotLabel=s_meta['slotLabel'],
                                itemId=cid, name=cand['name'], icon=cand.get('icon', 0),
                                quality=cand.get('quality', 3), ilvl=cand.get('ilvl', 0),
                                deltaScore=delta, estMin=35,
                            )

    dungeon_targets = []
    for did, b in d_buckets.items():
        drops = sorted(b['bySlot'].values(), key=lambda x: -x['deltaScore'])
        if not drops:
            continue
        sum_delta = round(sum(x['deltaScore'] for x in drops), 1)
        # Match raid lockout status
        lk = None
        if b['isRaid']:
            for ln, lobj in lock_by_name.items():
                if ln in b['name'] or b['name'] in ln:
                    lk = lobj
                    break
        if lk:
            if lk['total'] > 0 and lk['killed'] >= lk['total']:
                lock_st = 'cleared'
                lock_lbl = f"本周已全通 ({lk['killed']}/{lk['total']})"
                run_min = b['runMin']
            else:
                lock_st = 'partial'
                rem_b = max(1, lk['total'] - lk['killed'])
                lock_lbl = f"本周已打 {lk['killed']}/{lk['total']}，余 {rem_b} 个Boss"
                run_min = max(30, round(b['runMin'] * rem_b / max(1, lk['total'])))
        else:
            lock_st = 'open'
            lock_lbl = '本周 CD 可用' if b['isRaid'] else '可反复刷取'
            run_min = b['runMin']

        dungeon_targets.append(dict(
            id=did,
            name=b['name'],
            isRaid=b['isRaid'],
            slotCount=len(drops),
            sumDeltaScore=sum_delta,
            runMin=run_min,
            scorePerHour=round(sum_delta * 60.0 / max(15, run_min), 1),
            lockStatus=lock_st,
            lockLabel=lock_lbl,
            resetRemSec=lk['remSec'] if lk else 0,
            drops=drops[:5],
        ))

    dungeon_targets.sort(key=lambda x: (
        1 if x['lockStatus'] == 'cleared' else 0,
        -x['slotCount'],
        -x['sumDeltaScore'],
    ))

    quest_targets = sorted(q_buckets.values(), key=lambda x: -x['deltaScore'])
    return dungeon_targets[:8], quest_targets[:6]


def _best_farm_routes(analysis: dict, book: dict, items_db: dict, cfg: dict, playstyle: str) -> list[dict]:
    """Rank live-priced farming routes suited to this character's level, profs & playstyle."""
    p = analysis['profile']
    lvl = int(p.get('lvl') or 60)
    profs = {pr['key']: pr['rank'] for pr in (analysis.get('details', {}).get('profs') or [])}
    fee_pct = float(cfg.get('fee', engine.DEFAULTS['fee']))
    net_mult = max(0.0, (100.0 - fee_pct) / 100.0)

    out = []
    for rt in FARM_ROUTES:
        if lvl < rt.get('minLv', 1) or lvl > rt.get('maxLv', 60):
            continue
        if rt['reqProf'] and profs.get(rt['reqProf'], 0) < rt['minProf']:
            continue
        if playstyle == 'solo' and rt['group']:
            continue
        gph = 0
        drops_detail = []
        for iid, rate_hr in rt['items']:
            bk = book.get(iid) or {}
            ref = items_db.get(iid, {})
            low = float(bk.get('low') or 0) if bk.get('levels') else 0.0
            nm = bk.get('name') or ref.get('name') or f'物品 #{iid}'
            ico = int(bk.get('icon') or 0)
            qual = int(bk.get('quality', ref.get('quality', 1)) or 1)
            if low > 0:
                gph += round(low * net_mult * rate_hr)
            drops_detail.append(dict(id=iid, name=nm, icon=ico, quality=qual, rateHr=rate_hr, ahLow=round(low)))
        if not rt['items']:
            gph = 30000 if lvl < 25 else 80000  # Baseline questing/vendor gold for low levels
        elif gph <= 0:
            gph = 180000 if lvl >= 55 else 60000
        out.append(dict(
            id=rt['id'], name=rt['name'], note=rt['note'],
            group=rt['group'], reqProf=rt['reqProf'],
            estGph=gph, drops=drops_detail,
        ))
    out.sort(key=lambda x: (-x['estGph'], 0 if x['reqProf'] else 1))
    return out


def build_assistant_plan(
    analysis: dict,
    *,
    hl: halls.Halls,
    book: dict | None,
    items_db: dict,
    cfg: dict,
    hours: float = 2.0,
    goal: str = 'balanced',
    playstyle: str = 'any',
    use_cash: bool = True,
    days_per_week: int = 5,
) -> dict:
    """Build a personalized time-budgeted session plan & future growth roadmap."""
    book = book or {}
    hours = max(0.25, min(12.0, float(hours or 2.0)))
    total_min = max(15, round(hours * 60))
    if goal not in GOAL_LABELS:
        goal = 'balanced'
    if playstyle not in PLAYSTYLE_LABELS:
        playstyle = 'any'
    days_per_week = max(1, min(7, int(days_per_week or 5)))

    p = analysis['profile']
    st = analysis['stats']
    assets = analysis['assets']
    cds = analysis['cooldowns']
    g_recs = analysis['goldRecs']
    gr = analysis['gearRecs']
    details = analysis['details']

    lvl = int(p.get('lvl') or 60)
    cash_start = int(assets.get('cashGold') or 0)
    net_start = int(assets.get('totalNetWorth') or 0)

    # 1. Aggregate dungeon/raid & quest upgrade targets + live farm routes
    dungeon_targets, quest_targets = _aggregate_gear_targets(analysis, hl, book)
    farm_routes = _best_farm_routes(analysis, book, items_db, cfg, playstyle)

    # 2. Time-budgeted Session Block Scheduler
    blocks: list[dict] = []
    cur_min = 0
    running_cash = cash_start
    gold_earned = 0
    gold_spent = 0
    gold_work_min = 0
    upgrades_planned = 0
    enchants_planned = 0
    score_gain_planned = 0.0
    # Exclude ALL tracked cooldown spells (both ready and on-CD) from non-CD bag/craft blocks
    all_cd_spells: set[int] = {int(c['id']) for c in (cds.get('items') or []) if c.get('kind') == 's'}
    planned_buy_ids: set[int] = set()

    def rem_min() -> int:
        return max(0, total_min - cur_min)

    def add_block(
        *, phase: str, kind: str, duration: int, title: str, summary: str, why: str,
        gold_delta: int = 0, power_note: str = '', steps: list[dict] | None = None,
        action: dict | None = None, is_gold_work: bool = False,
    ) -> bool:
        nonlocal cur_min, running_cash, gold_earned, gold_spent, gold_work_min
        dur = min(duration, rem_min())
        if dur < 3:
            return False
        start = cur_min
        end = cur_min + dur
        cur_min = end
        running_cash = max(0, running_cash + gold_delta)
        if gold_delta > 0:
            gold_earned += gold_delta
        elif gold_delta < 0:
            gold_spent += -gold_delta
        if is_gold_work:
            gold_work_min += dur
        blocks.append(dict(
            index=len(blocks) + 1,
            phase=phase,
            kind=kind,
            startMin=start,
            endMin=end,
            durationMin=dur,
            title=title,
            summary=summary,
            why=why,
            goldDelta=gold_delta,
            powerNote=power_note,
            steps=steps or [],
            action=action,
        ))
        return True

    # ---- Phase 1: Zero-Risk High-ROI Warmup (Ready & Known CDs + Owned-Mat Crafts/Liquidate) ----
    ready_cds = [c for c in (g_recs.get('cdOps') or [])
                 if c.get('usableNow', c.get('ready')) and not c.get('needsLearn') and c.get('profit', 0) >= 2000]
    on_cd_known = [c for c in (g_recs.get('cdOps') or [])
                   if not c.get('ready') and not c.get('needsLearn') and c.get('remSec', 0) > 0]
    if ready_cds and rem_min() >= 5:
        cd_profit = sum(c['profit'] for c in ready_cds)
        cd_steps = []
        for c in ready_cds[:4]:
            if c.get('kind') == 's':
                all_cd_spells.add(int(c['id']))
            mat_tag = '材料已齐' if c.get('matsOwned') else '先去AH补料'
            cd_steps.append(dict(
                text=f"{c['name']}（{mat_tag}）→ 预计净赚 {_fmt_g(c['profit'])}",
                itemId=c.get('outputId') or 0, icon=c.get('outputIcon', 0), quality=c.get('outputQuality', 1),
            ))
        add_block(
            phase='开局收菜', kind='cd', duration=min(8, max(4, len(ready_cds) * 3)),
            title=f'立刻点完 {len(ready_cds)} 组就绪专业冷却',
            summary=f"零风险时间红利，单次收割约 {_fmt_g(cd_profit)}",
            why='冷却越早点完越早进入下一轮倒计时，单位时间收益远高于任何野外刷怪',
            gold_delta=cd_profit,
            steps=cd_steps,
            action=dict(label='查看冷却详情', type='charTab', target='overview'),
            is_gold_work=True,
        )

    # Deduplicated bag crafts (strictly exclude ALL CD spells & unlearned recipes!) + inventory liquidate
    bag_crafts = [op for op in (g_recs.get('bagCraftOps') or [])
                  if int(op.get('spell') or 0) not in all_cd_spells and op.get('learned') is not False]
    liq_ah = (g_recs.get('bagLiquidateOps') or {}).get('sellAh') or []
    junk_info = (g_recs.get('bagLiquidateOps') or {}).get('junk') or {}
    bag_craft_profit = sum(op['totalProfit'] for op in bag_crafts[:4])
    liq_top_val = sum(it['totalVal'] for it in liq_ah[:6])
    junk_val = int(junk_info.get('totalVal') or 0)

    if (bag_crafts or liq_top_val >= 20000 or junk_val >= 2000) and rem_min() >= 8 and (goal != 'gear' or total_min >= 45):
        bag_steps = []
        for op in bag_crafts[:3]:
            bag_steps.append(dict(
                text=f"加工「{op['name']}」×{op['craftableRuns']}（现有 {op['matsText']}）→ 增利 {_fmt_g(op['totalProfit'])}",
                itemId=op['id'], icon=op.get('icon', 0), quality=op.get('quality', 1),
            ))
        if liq_ah:
            top_names = '、'.join(f"{x['name']}×{x['qty']}" for x in liq_ah[:3])
            bag_steps.append(dict(
                text=f"高价未绑定库存直挂 AH：{top_names} 等（净值约 {_fmt_g(liq_top_val)}）",
                itemId=liq_ah[0]['id'], icon=liq_ah[0].get('icon', 0), quality=liq_ah[0].get('quality', 1),
            ))
        if junk_val >= 1000:
            bag_steps.append(dict(text=f"清空 {junk_info.get('count', 0)} 种灰色垃圾卖店回血 {_fmt_g(junk_val)}"))
        est_bag_gain = bag_craft_profit + junk_val + (liq_top_val if goal == 'gold' else round(liq_top_val * 0.5))
        add_block(
            phase='开局收菜', kind='bag', duration=min(12, max(6, len(bag_steps) * 3)),
            title='消化仓库现成材料 & 清理高价库存上架',
            summary=f"盘活闲置库存，预计回笼/增利约 {_fmt_g(est_bag_gain)}",
            why='先把背包和银行里的现成材料转成高利成品并挂单，同时腾出背包格数方便后续刷本/制造',
            gold_delta=est_bag_gain,
            steps=bag_steps,
            action=dict(label='打开库存变现清单', type='charTab', target='inventory'),
            is_gold_work=True,
        )

    # ---- Phase 2: Instant Character Power Prep (Enchants & Affordable AH Upgrades) ----
    miss_ench = [e for e in (gr.get('enchants', {}).get('items') or []) if e['status'] == 'missing']
    buyable_now = gr.get('buyableNow') or []

    if goal in ('gear', 'balanced') and use_cash and miss_ench and rem_min() >= 8:
        quoted = [(e, e['valueEnchant']) for e in miss_ench if (e.get('valueEnchant') or {}).get('cost')]
        picked_e = []
        spend_e = 0
        for entry, choice in sorted(quoted, key=lambda pair: pair[1]['cost']):
            if spend_e + choice['cost'] > running_cash:
                break
            picked_e.append((entry, choice))
            spend_e += choice['cost']
        take_n = len(picked_e)
        if take_n > 0:
            enchants_planned += take_n
            add_block(
                phase='战力整备', kind='enchant', duration=min(10, 4 + take_n * 2),
                title=f'补齐 {take_n} 处缺失附魔',
                summary=f"成品或材料预计 {_fmt_g(spend_e)}，未计代工费",
                why='按当前专精和装备筛选有报价的方案。声望商品需先确认购买条件。',
                gold_delta=-spend_e,
                power_note=f'补齐 {take_n} 处附魔',
                steps=[dict(
                    text=f"[{e['slotLabel']}] {e['itemName']} → {choice['effect'] or choice['name']}（{_fmt_g(choice['cost'])}）",
                    itemId=e['itemId'], icon=e.get('itemIcon', 0), quality=e.get('itemQuality', 1),
                ) for e, choice in picked_e],
                action=dict(label='查看完整附魔体检', type='charTab', target='upgrades'),
            )

    if goal in ('gear', 'balanced') and use_cash and buyable_now and rem_min() >= 8:
        # Pick affordable AH upgrades within cash (leave 15% buffer in balanced mode, 5% in gear mode)
        cash_cap = int(running_cash * (0.95 if goal == 'gear' else 0.72))
        picked_gear = []
        spent_g = 0
        used_slots = set()
        for b in buyable_now:
            sk = b.get('slotKey') or b.get('slot')
            pr = int(b.get('ahPrice') or 0)
            if sk in used_slots or pr <= 0:
                continue
            if spent_g + pr <= cash_cap:
                picked_gear.append(b)
                spent_g += pr
                used_slots.add(sk)
                if len(picked_gear) >= (3 if goal == 'gear' else 2):
                    break
        if picked_gear:
            delta_sum = round(sum(float(x.get('deltaScore') or 0) for x in picked_gear), 1)
            upgrades_planned += len(picked_gear)
            score_gain_planned += delta_sum
            for x in picked_gear:
                planned_buy_ids.add(int(x['id']))
            add_block(
                phase='战力整备', kind='buy_gear', duration=min(8, 4 + len(picked_gear) * 2),
                title=f'AH 直接购入 {len(picked_gear)} 件现成装备提升',
                summary=f"投入 {_fmt_g(spent_g)}，无需看脸掉率，评分立涨 +{delta_sum}",
                why='你的现金已足够直接拿下这些阶段高评分装绑/制造件，能大幅拉高进本表现与刷怪效率',
                gold_delta=-spent_g,
                power_note=f'{len(picked_gear)} 部位立刻升级 · 评分 +{delta_sum}',
                steps=[dict(
                    text=f"[{x['slotLabel']}] {x['name']}（装等 {x.get('ilvl', 0)} · 评分 +{x.get('deltaScore', 0)}）— AH {_fmt_g(x['ahPrice'])}",
                    itemId=x['id'], icon=x.get('icon', 0), quality=x.get('quality', 3),
                ) for x in picked_gear],
                action=dict(label='去装备提升页 3D 试穿', type='charTab', target='upgrades'),
            )

    # ---- Helper schedulers for core blocks ----
    def schedule_gear_runs(budget_min: int) -> None:
        nonlocal upgrades_planned, score_gain_planned
        if budget_min < 20:
            return
        # If character < 60, prioritize leveling first!
        if lvl < 60:
            dur = min(budget_min, rem_min(), max(30, budget_min))
            rested_note = f'（当前有 {p.get("rested", 0):,} 点双倍经验，优先清怪/副本收益极高）' if p.get('rested', 0) > 0 else ''
            add_block(
                phase='核心推进', kind='leveling', duration=dur,
                title=f'专注练级冲向 {min(60, lvl + 2)} 级',
                summary=f'当前 Lv.{lvl}，尽快满 60 级解锁全部 P1 团本装备与高利润专业{rested_note}',
                why='60 级前替换过渡装周期极短，经验推进是单位小时战力成长最高的投资',
                power_note=f'预计推进约 {round(dur / 45, 1)} 格经验 / 目标 Lv.{min(60, lvl + 1)}',
                steps=[dict(text=f'顺路完成任务链获取固定蓝装奖励{rested_note}')],
            )
            return

        used_min = 0
        # 1. Schedule best open / partial raids or 5-man dungeons if group allowed
        if playstyle != 'solo':
            avail_dng = [d for d in dungeon_targets if d['lockStatus'] != 'cleared']
            # Prefer raids only if we have enough time (or partial raid), otherwise 5-man dungeons first
            for d in avail_dng:
                if used_min >= budget_min - 15 or rem_min() < 25:
                    break
                if d['isRaid'] and (budget_min - used_min) < max(45, d['runMin'] - 15):
                    continue
                if not d['isRaid'] and (budget_min - used_min) < 30:
                    continue
                dur = min(d['runMin'], budget_min - used_min, rem_min())
                top_drops = d['drops'][:3]
                upgrades_planned += min(2, d['slotCount'])
                score_gain_planned += round(d['sumDeltaScore'] * 0.35, 1)
                ok = add_block(
                    phase='核心推进',
                    kind='raid' if d['isRaid'] else 'dungeon',
                    duration=dur,
                    title=f"进军「{d['name']}」（覆盖 {d['slotCount']} 个待提升部位）",
                    summary=f"{d['lockLabel']} · 本次预计 {dur} 分钟，命中任意件都是大提升",
                    why=f"「{d['name']}」是你当前掉率密度最高的副本之一，一次覆盖 {', '.join(x['slotLabel'] for x in top_drops)}",
                    power_note=f"狙击 {d['slotCount']} 个提升槽位（最高 +{top_drops[0]['deltaScore']} 分）",
                    steps=[dict(
                        text=f"[{x['slotLabel']}] {x['name']}（{x['boss'] or d['name']} · 装等 {x['ilvl']} · 评分 +{x['deltaScore']}）",
                        itemId=x['itemId'], icon=x['icon'], quality=x['quality'],
                    ) for x in top_drops],
                    action=dict(label=f"查看「{d['name']}」掉落", type='db', target=f"dungeon:{d['id']}"),
                )
                if ok:
                    used_min += dur
                if len([b for b in blocks if b['kind'] in ('raid', 'dungeon')]) >= (2 if goal == 'gear' else 1):
                    break

        # 2. Schedule guaranteed Quest reward upgrades (works great for solo & leftover gear time!)
        if quest_targets and (budget_min - used_min) >= 25 and rem_min() >= 25:
            q_take = quest_targets[:2] if (budget_min - used_min) >= 60 else quest_targets[:1]
            dur = min(sum(q['estMin'] for q in q_take), budget_min - used_min, rem_min())
            delta_q = round(sum(q['deltaScore'] for q in q_take), 1)
            upgrades_planned += len(q_take)
            score_gain_planned += delta_q
            add_block(
                phase='核心推进', kind='quest', duration=dur,
                title=f"清理 {len(q_take)} 条固定奖励任务链（100% 必拿提升）",
                summary=f"零看脸风险，完成后直接提升 {len(q_take)} 个部位（评分 +{delta_q}）",
                why='任务奖励无掉落竞争且单人可推进，适合作为进本前后的稳定提升补充',
                power_note=f'100% 拿 {len(q_take)} 件提升 · 评分 +{delta_q}',
                steps=[dict(
                    text=f"[{q['slotLabel']}] {q['name']} ← 任务「{q['questName']}」（评分 +{q['deltaScore']}）",
                    itemId=q['itemId'], icon=q['icon'], quality=q['quality'],
                ) for q in q_take],
                action=dict(label='查看任务详情', type='db', target=f"quest:{q_take[0]['questId']}"),
            )

    def schedule_gold_runs(budget_min: int) -> None:
        if budget_min < 12 or rem_min() < 12:
            return
        used_min = 0

        # 1. Profession Known High-Profit Crafting (strictly exclude ALL cooldown recipes & unlearned!)
        known_crafts = [c for c in (g_recs.get('profCraftKnown') or [])
                        if int(c.get('spell') or 0) not in all_cd_spells
                        and int(c.get('cd') or 0) <= 0
                        and c.get('learned') is not False
                        and c.get('econProfit', 0) > 0]
        affordable_crafts = []
        spend_sim = 0
        for c in known_crafts:
            if c['cost'] <= running_cash - spend_sim:
                affordable_crafts.append(c)
                spend_sim += c['cost']
            elif c.get('maxAffordableRuns', 0) > 0 and running_cash - spend_sim > 0:
                scale = min(1.0, (running_cash - spend_sim) / max(1, c['cost']))
                if scale >= 0.25:
                    affordable_crafts.append({
                        **c,
                        'runs': max(1, round(c['runs'] * scale)),
                        'cost': round(c['cost'] * scale),
                        'econProfit': round(c['econProfit'] * scale),
                        'profit': round(c['profit'] * scale),
                        'timeSec': round(c.get('timeSec', 120) * scale),
                    })
                    spend_sim = running_cash
            if len(affordable_crafts) >= 4:
                break

        if affordable_crafts and (budget_min - used_min) >= 12:
            raw_min = max(12, min(45, ceil(sum(c.get('timeSec', 180) for c in affordable_crafts) / 60.0) + 8))
            dur = min(raw_min, budget_min - used_min, rem_min())
            tot_prof = sum(c['profit'] for c in affordable_crafts)
            tot_cost = sum(c['cost'] for c in affordable_crafts)
            ok = add_block(
                phase='核心推进' if goal == 'gold' else '收尾冲刺',
                kind='craft', duration=dur,
                title=f"本专业批量制造上架（{len(affordable_crafts)} 个高利配方）",
                summary=f"预计投入 {_fmt_g(tot_cost)}，售出后净赚约 {_fmt_g(tot_prof)}",
                why='完全匹配你的现有专业与手头资金，扣减操作耗时后仍处于当前快照高利润梯队',
                gold_delta=tot_prof,
                steps=[dict(
                    text=f"{c['name']}（{c['prof']} · 做 {c['runs']} 轮，投入 {_fmt_g(c['cost'])}）→ 净利 {_fmt_g(c['profit'])}",
                    itemId=c['id'], icon=c.get('icon', 0), quality=c.get('quality', 1),
                ) for c in affordable_crafts],
                action=dict(label='查看完整专业制造清单', type='charTab', target='gold'),
                is_gold_work=True,
            )
            if ok:
                used_min += dur

        # 2. Affordable Flips / Vendor Arbitrage (only worth a dedicated block if >= 2g net profit)
        flips = [f for f in (g_recs.get('budgetFlips') or []) if f.get('affordable') and f.get('econProfit', 0) >= 20000]
        if flips and (budget_min - used_min) >= 12 and rem_min() >= 12:
            top_f = flips[:3]
            dur = min(18, budget_min - used_min, rem_min())
            f_prof = sum(f['profit'] for f in top_f)
            f_cost = sum(f['cost'] for f in top_f)
            ok = add_block(
                phase='核心推进' if goal == 'gold' else '收尾冲刺',
                kind='flip', duration=dur,
                title=f"AH 扫货套利 / 卖店套利（{len(top_f)} 笔）",
                summary=f"动用资金 {_fmt_g(f_cost)}，预计净赚 {_fmt_g(f_prof)}",
                why='不依赖专业冷却，利用当前快照价差快速放大现金流',
                gold_delta=f_prof,
                steps=[dict(
                    text=f"{f['name']} ×{f['qty']}（投入 {_fmt_g(f['cost'])} · {f['exit']}）→ 净利 {_fmt_g(f['profit'])}",
                    itemId=f['id'], icon=f.get('icon', 0), quality=f.get('quality', 1),
                ) for f in top_f],
                action=dict(label='去赚金推荐核价', type='charTab', target='gold'),
                is_gold_work=True,
            )
            if ok:
                used_min += dur

        # 3. High-payback unlearned recipe acquisition (if gold mode & fast payback)
        learn_fast = [r for r in (g_recs.get('profCraftLearn') or [])
                      if 0 < r.get('paybackRuns', 999) <= 10 and 0 < r.get('recipePrice', 0) <= running_cash * 0.5]
        if goal == 'gold' and learn_fast and (budget_min - used_min) >= 15 and rem_min() >= 15:
            pick_l = learn_fast[:2]
            dur = min(15, budget_min - used_min, rem_min())
            cost_l = sum(x['recipePrice'] for x in pick_l)
            ok = add_block(
                phase='核心推进', kind='learn_recipe', duration=dur,
                title=f"补学 {len(pick_l)} 张高回报图纸（快速回本）",
                summary=f"投入图纸费约 {_fmt_g(cost_l)}，最快 {pick_l[0]['paybackRuns']} 轮即可回本",
                why='你的专业技能已达标但缺少这几张高利润图纸，补学后能显著拉高后续每小时制造收益',
                gold_delta=-cost_l,
                power_note='永久解锁高利润赚钱配方',
                steps=[dict(
                    text=f"学习「{x['name']}」（单轮净利 {_fmt_g(x['unitProfit'])} · 约 {x['paybackRuns']} 轮回本）",
                    itemId=x['id'], icon=x.get('icon', 0), quality=x.get('quality', 1),
                ) for x in pick_l],
                action=dict(label='查看图纸来源', type='charTab', target='gold'),
            )
            if ok:
                used_min += dur

        # 4. Primary Profession Leveling Sprint (if any primary prof < 300)
        lvl_hints = g_recs.get('profLevelHints') or []
        if lvl_hints and (budget_min - used_min) >= 25 and rem_min() >= 25:
            h = lvl_hints[0]
            dur = min(40, budget_min - used_min, rem_min())
            gain_pts = min(h['gap'], max(15, round(dur * 1.1)))
            ok = add_block(
                phase='收尾冲刺', kind='prof_level', duration=dur,
                title=f"冲刺「{h['name']}」技能点（{h['rank']} → {h['rank'] + gain_pts}）",
                summary=f"距满级 300 还差 {h['gap']} 点，冲满即可解锁顶级 CD 与团本消耗品",
                why='未满 300 的主专业会错失月布/转化/满级附魔等长期高收益现金流',
                power_note=f"{h['name']} +{gain_pts} 技能点",
                steps=[dict(text=f"按金脉「专业冲点」最低成本路线，一次性买齐 {h['rank']}→{h['rank'] + gain_pts} 材料冲点")],
                action=dict(label=f"打开 {h['name']} 冲点路线", type='level', target=h['slug']),
            )
            if ok:
                used_min += dur

        # 5. Fill remaining time with top live-priced Farm Route!
        left = min(budget_min - used_min, rem_min())
        if left >= 15 and farm_routes:
            rt = farm_routes[0]
            est_farm_gold = round(rt['estGph'] * left / 60.0)
            drop_steps = [dict(
                text=f"{d['name']}：当前 AH 最低 {_fmt_g(d['ahLow'])}（预计约 {d['rateHr']} 个/时）",
                itemId=d['id'], icon=d.get('icon', 0), quality=d.get('quality', 1),
            ) for d in rt['drops'] if d['ahLow'] > 0]
            if not drop_steps:
                drop_steps = [dict(text=rt['note'])]
            add_block(
                phase='核心推进' if goal == 'gold' else '收尾冲刺',
                kind='farm', duration=left,
                title=f"高价材料刷金：{rt['name']}",
                summary=f"持续 {left} 分钟，按当前实时 AH 价预计净产约 {_fmt_g(est_farm_gold)}（约 {_fmt_g(rt['estGph'])}/时）",
                why=rt['note'],
                gold_delta=est_farm_gold,
                steps=drop_steps,
                action=dict(label='查看市场行情', type='charTab', target='gold'),
                is_gold_work=True,
            )

    # ---- Dispatch Core Time Allocation Based on Selected Goal ----
    left_after_prep = rem_min()
    if goal == 'gold':
        schedule_gold_runs(left_after_prep)
    elif goal == 'gear':
        gear_share = left_after_prep if playstyle != 'solo' else round(left_after_prep * 0.55)
        schedule_gear_runs(gear_share)
        if rem_min() >= 15:
            # Use any remaining time to farm gold toward the next unaffordable AH BiS upgrade!
            schedule_gold_runs(rem_min())
    else:  # balanced
        if left_after_prep >= 50:
            gear_budget = round(left_after_prep * (0.58 if playstyle != 'solo' else 0.42))
            schedule_gear_runs(gear_budget)
            schedule_gold_runs(rem_min())
        else:
            # Short balanced session (<= 60m): prioritize fast gold crafts + quick quest/prep
            schedule_gold_runs(left_after_prep)

    # ---- Compute Session Summary & Verdict ----
    planned_min = cur_min
    net_gold_session = gold_earned - gold_spent
    cash_after = max(0, cash_start + net_gold_session)
    session_gph = round(gold_earned * 60.0 / max(1, gold_work_min)) if gold_work_min > 0 else 0

    verdict_bits = []
    if blocks:
        verdict_bits.append(f"本次 {hours:g} 小时按「{GOAL_LABELS[goal]}」排程共 {len(blocks)} 个阶段")
    if gold_earned > 0:
        verdict_bits.append(f"预计进账 {_fmt_g(gold_earned)}")
    if gold_spent > 0:
        verdict_bits.append(f"投入提升 {_fmt_g(gold_spent)}")
    if upgrades_planned > 0 or enchants_planned > 0:
        p_parts = []
        if enchants_planned > 0:
            p_parts.append(f'补 {enchants_planned} 处附魔')
        if upgrades_planned > 0:
            p_parts.append(f'推进 {upgrades_planned} 个提升槽位')
        verdict_bits.append('，'.join(p_parts))
    headline_verdict = '；'.join(verdict_bits) + '。' if verdict_bits else '已为你生成本次上线行动建议。'

    # ---- 3. Future Growth Roadmap & Multi-Horizon Forecast ----
    # A. Exact Weekly Passive CD Income (only count learned/usable CDs, deduplicated cleanly!)
    weekly_cd_gold = 0
    cd_breakdown = []
    for c in (g_recs.get('cdOps') or []):
        if c.get('needsLearn'):
            continue
        if c.get('profit', 0) > 0 and c.get('dur', 0) > 0:
            cyc_wk = 604800.0 / max(3600.0, float(c['dur']))
            if c['dur'] < 43200:
                cyc_wk = min(cyc_wk, days_per_week * 2.0)
            wk_val = round(c['profit'] * cyc_wk)
            weekly_cd_gold += wk_val
            cd_breakdown.append(dict(name=c['name'], profZh=c['profZh'], weeklyGold=wk_val, cyclesPerWeek=round(cyc_wk, 1)))

    # B. Realistic Repeatable Active Hourly Gold Rate
    active_gph_cands = []
    if farm_routes:
        active_gph_cands.append(farm_routes[0]['estGph'])
    known_gphs = [c['gph'] for c in (g_recs.get('profCraftKnown') or []) if c.get('gph', 0) > 0 and c['gph'] < 3000000]
    if known_gphs:
        active_gph_cands.append(min(1500000, round(sum(known_gphs[:3]) / len(known_gphs[:3]) * 0.55)))
    est_active_gph = max(active_gph_cands) if active_gph_cands else 250000

    goal_gold_ratio = {'gold': 0.85, 'balanced': 0.5, 'gear': 0.2}[goal]
    weekly_active_gold = round(est_active_gph * hours * days_per_week * goal_gold_ratio)
    weekly_total_gold = weekly_cd_gold + weekly_active_gold
    daily_avg_gold = max(10000, round(weekly_total_gold / 7.0))

    cur_bis = int(gr.get('bisMatched') or 0)
    tot_slots = max(1, int(gr.get('totalSlots') or 16))
    cur_ilvl = float(st.get('avgIlvl') or 55.0)
    target_ilvl = 68.0 if gr['stage'] == 'p1' else (61.5 if gr['stage'] == 'pre' else min(60.0, lvl + 4.0))

    gear_pace = {'gear': 1.0, 'balanced': 0.72, 'gold': 0.35}[goal]
    bis_wk1 = min(tot_slots, cur_bis + max(1, round(2.2 * gear_pace)))
    bis_wk2 = min(tot_slots, cur_bis + max(2, round(4.8 * gear_pace)))
    bis_mo1 = min(tot_slots, cur_bis + max(4, round(9.5 * gear_pace)))

    ilvl_gap_rem = max(0.0, target_ilvl - cur_ilvl)
    horizons_chart = [
        dict(label='今天结束后', days=0, estCash=cash_after, estNetWorth=max(net_start, net_start + net_gold_session),
             estBisSlots=min(tot_slots, cur_bis + (1 if upgrades_planned >= 2 else 0)),
             estIlvl=round(min(target_ilvl, cur_ilvl + (0.8 if upgrades_planned else 0.0)), 1)),
        dict(label='7 天后 (1周)', days=7, estCash=cash_after + weekly_total_gold,
             estNetWorth=net_start + net_gold_session + weekly_total_gold,
             estBisSlots=bis_wk1, estIlvl=round(cur_ilvl + ilvl_gap_rem * min(0.32, 0.25 * gear_pace + 0.05), 1)),
        dict(label='14 天后 (2周)', days=14, estCash=cash_after + weekly_total_gold * 2,
             estNetWorth=net_start + net_gold_session + weekly_total_gold * 2,
             estBisSlots=bis_wk2, estIlvl=round(cur_ilvl + ilvl_gap_rem * min(0.58, 0.48 * gear_pace + 0.08), 1)),
        dict(label='30 天后 (1月)', days=30, estCash=cash_after + round(weekly_total_gold * 4.28),
             estNetWorth=net_start + net_gold_session + round(weekly_total_gold * 4.28),
             estBisSlots=bis_mo1, estIlvl=round(cur_ilvl + ilvl_gap_rem * min(0.92, 0.8 * gear_pace + 0.1), 1)),
    ]

    # C. ETA to afford upcoming AH Gear Upgrades (include both affordable & big future goals!)
    afford_eta = []
    seen_eta: set[int] = set()
    eta_pool = list(buyable_now[:4]) + [b for b in buyable_now if not b.get('affordable')][:3]
    for b in eta_pool:
        iid = int(b['id'])
        if iid in seen_eta:
            continue
        price = int(b.get('ahPrice') or 0)
        if price <= 0:
            continue
        seen_eta.add(iid)
        bought_today = iid in planned_buy_ids
        gap = 0 if bought_today else max(0, price - cash_after)
        days_need = 0 if gap == 0 else ceil(gap / max(10000, daily_avg_gold))
        afford_eta.append(dict(
            slotLabel=b.get('slotLabel', ''),
            itemId=iid, name=b['name'], icon=b.get('icon', 0), quality=b.get('quality', 3),
            ahPrice=price, gapCopper=gap, daysNeeded=days_need,
            plannedToday=bought_today, deltaScore=b.get('deltaScore', 0),
        ))

    # D. 3-Stage Future Growth Roadmap Cards
    top_dng_names = [d['name'] for d in dungeon_targets[:3]]
    top_learn_names = [r['name'] for r in (g_recs.get('profCraftLearn') or [])[:2]]
    lvl_hints = g_recs.get('profLevelHints') or []

    st1_tasks = []
    if ready_cds:
        st1_tasks.append(f"固定收割专业冷却循环（每周稳定被动约 {_fmt_g(weekly_cd_gold)}）")
    if miss_ench:
        st1_tasks.append(f"检查 {len(miss_ench)} 处缺失附魔，按预算选择最佳或高性价比方案")
    if lvl < 60:
        st1_tasks.append(f"冲刺满级（当前 Lv.{lvl} → 目标 Lv.{min(60, lvl + 8)}），优先清双倍经验")
    elif buyable_now:
        st1_tasks.append(f"拿下高性价比 AH 现货提升（如 {buyable_now[0]['name']}）")
    if lvl_hints:
        st1_tasks.append(f"将「{lvl_hints[0]['name']}」冲满 300 级解锁顶级图纸")
    if top_dng_names:
        st1_tasks.append(f"重点刷取高命中率副本：{' / '.join(top_dng_names[:2])}")

    st2_tasks = []
    if top_dng_names:
        st2_tasks.append(f"每周固定清完核心团本/高密度副本（{'、'.join(top_dng_names)}）")
    if top_learn_names:
        st2_tasks.append(f"补学高回报图纸（{'、'.join(top_learn_names)}），把制造时薪拉高一个台阶")
    big_boe = next((x for x in afford_eta if x['daysNeeded'] > 0), None)
    if big_boe:
        st2_tasks.append(f"约 {big_boe['daysNeeded']} 天内攒够购入大件「{big_boe['name']}」（{_fmt_g(big_boe['ahPrice'])}）")
    st2_tasks.append(f"将目标阶段（{gr['stageName']}）核心槽位推进至 {bis_wk2}/{tot_slots} 以上")

    st3_tasks = [
        f"完成「{gr['stageName']}」毕业定型（目标 {bis_mo1}/{tot_slots} 毕业槽，均装等冲击 {horizons_chart[-1]['estIlvl']}）",
        f"建立稳定现金流飞轮（CD + 每周制造/刷金约 {_fmt_g(weekly_total_gold)}/周，30 天累计净增约 {_fmt_g(round(weekly_total_gold * 4.28))}）",
        "提前屯备下阶段团本合剂/药水与抗性附魔材料，平滑过渡后续阶段",
    ]

    roadmap_stages = [
        dict(
            horizon='短期 · 本周破冰（第 1–7 天）',
            tag='立竿见影',
            kpi=f"预计新增 {_fmt_g(weekly_total_gold)} · 毕业 {cur_bis}→{bis_wk1}/{tot_slots}",
            tasks=st1_tasks[:4],
        ),
        dict(
            horizon='中期 · 团本成型（第 2–4 周）',
            tag='战力跃迁',
            kpi=f"累计增金 {_fmt_g(weekly_total_gold * 2)} · 均装等 → {horizons_chart[2]['estIlvl']}",
            tasks=st2_tasks[:4],
        ),
        dict(
            horizon='长期 · 毕业飞轮（第 1–2 月）',
            tag='稳态收割',
            kpi=f"月度增金 {_fmt_g(round(weekly_total_gold * 4.28))} · 冲击 {bis_mo1}/{tot_slots} 毕业",
            tasks=st3_tasks,
        ),
    ]

    # E. Real Data-Driven Bottleneck Diagnosis
    bottlenecks = []
    if miss_ench:
        bottlenecks.append(dict(
            severity='high',
            title=f'{len(miss_ench)} 处装备缺失附魔',
            detail=f"涉及 {'、'.join(e['slotLabel'] for e in miss_ench[:5])}，可在当前穿戴装备中比较附魔效果与费用。",
            action=dict(label='查看附魔体检', type='charTab', target='upgrades'),
        ))
    # Shared-CD unlearned better transmute alert
    for c in (g_recs.get('cdOps') or []):
        if c.get('altHint'):
            bottlenecks.append(dict(
                severity='medium',
                title=f'冷却收益未拉满：{c["name"]}',
                detail=c['altHint'] + '，建议优先补学该转化图纸。',
                action=dict(label='去赚金推荐查看', type='charTab', target='gold'),
            ))
            break
    if lvl_hints:
        h = lvl_hints[0]
        bottlenecks.append(dict(
            severity='medium',
            title=f"主专业「{h['name']}」未满级（{h['rank']}/300）",
            detail=f"还差 {h['gap']} 点满级，满级后可解锁更多满级高利润图纸与长冷却收益。",
            action=dict(label='查看冲点路线', type='level', target=h['slug']),
        ))
    cs = p.get('cacheStatus') or {}
    un_cache = [lbl for k, lbl in (('bankAt', '银行'), ('mailAt', '邮箱'), ('ahAt', '拍卖行')) if not cs.get(k)]
    if not (cs.get('recipeProfs') or []):
        un_cache.append('专业制作窗口')
    if un_cache:
        bottlenecks.append(dict(
            severity='tip',
            title=f"尚未缓存：{'、'.join(un_cache)}",
            detail='在游戏里各打开一次对应窗口后再输 /gv 导出，即可精准统计全部仓库资产与已学/未学配方。',
            action=dict(label='查看导出说明', type='charTab', target='addon'),
        ))
    if gr.get('emptyCount', 0) > 0:
        bottlenecks.append(dict(
            severity='high',
            title=f"存在 {gr['emptyCount']} 个空装备槽",
            detail='请先补齐空槽位（哪怕是蓝绿过渡装），属性提升幅度极大。',
            action=dict(label='查看空槽推荐', type='charTab', target='upgrades'),
        ))

    def _fmt_cd_h(sec: int) -> str:
        h = max(1, round(sec / 3600))
        return f'{h // 24}天{h % 24}小时' if h >= 24 else f'{h}小时'

    cd_skipped_note = ''
    if on_cd_known:
        bits = '、'.join(f"{c['name']}（剩 {_fmt_cd_h(c['remSec'])}）" for c in on_cd_known[:4])
        cd_skipped_note = f'已自动跳过冷却中的专业技能：{bits}；冷却恢复后会自动重新纳入收菜步骤。'

    return dict(
        params=dict(
            hours=hours,
            totalMin=total_min,
            goal=goal,
            goalLabel=GOAL_LABELS[goal],
            playstyle=playstyle,
            playstyleLabel=PLAYSTYLE_LABELS[playstyle],
            useCash=use_cash,
            daysPerWeek=days_per_week,
            spec=gr['spec'],
            specName=gr['specName'],
            stage=gr['stage'],
            stageName=gr['stageName'],
        ),
        session=dict(
            verdict=headline_verdict,
            cdNotice=cd_skipped_note,
            totalMin=total_min,
            plannedMin=planned_min,
            cashStart=cash_start,
            cashAfter=cash_after,
            estGoldEarned=gold_earned,
            estGoldSpent=gold_spent,
            estNetGold=net_gold_session,
            estSessionGph=session_gph,
            upgradesPlanned=upgrades_planned,
            enchantsPlanned=enchants_planned,
            scoreGainPlanned=round(score_gain_planned, 1),
            blocks=blocks,
        ),
        roadmap=dict(
            weeklyCdGold=weekly_cd_gold,
            weeklyActiveGold=weekly_active_gold,
            weeklyTotalGold=weekly_total_gold,
            estActiveGph=est_active_gph,
            cdBreakdown=cd_breakdown,
            horizons=horizons_chart,
            affordabilityEta=afford_eta,
            stages=roadmap_stages,
            dungeonTargets=dungeon_targets[:6],
            questTargets=quest_targets[:4],
            farmRoutes=farm_routes[:4],
            bottlenecks=bottlenecks[:4],
        ),
    )
