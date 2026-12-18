"""Depth-based single-position & non-conflicting portfolio simulations.
No assumption about completed trades. Monetary values use copper."""
from collections import defaultdict
from math import ceil, floor, sqrt
from statistics import median

DEFAULTS = dict(
    budget=100, fee=5, shock=15, reserve=0, batches=20, share=5,
    flipShare=2, minFlipRoi=15, deposit=15, relists=0,
    subcraft='same', craftGear=1,
)
LIMITS = dict(
    budget=(0.01, 1000000), fee=(0, 30), shock=(0, 90), reserve=(0, 100000),
    batches=(1, 500), share=(1, 25),
    flipShare=(0.2, 25), minFlipRoi=(0, 500), deposit=(0, 100), relists=(0, 10),
    craftGear=(0, 1),
)
INT_KEYS = ('batches', 'reserve', 'relists', 'craftGear')
SUBCRAFT_MODES = ('none', 'same', 'any')
MAX_SUB_DEPTH = 3


def settings(params):
    cfg = {}
    for k, (low, high) in LIMITS.items():
        x = float(params.get(k, DEFAULTS[k]))
        if not low <= x <= high:
            raise ValueError('参数超出范围')
        cfg[k] = int(x) if k in INT_KEYS else x
    mode = str(params.get('subcraft', DEFAULTS['subcraft']))
    if mode not in SUBCRAFT_MODES:
        raise ValueError('参数超出范围')
    cfg['subcraft'] = mode
    return cfg


def ah_cost(levels, quantity, offset=0):
    """Exact depth-based AH cost for `quantity` units after skipping `offset` units."""
    if quantity <= 0:
        return 0
    cost = 0
    for _, units, _, total in levels:
        if offset >= units:
            offset -= units
            continue
        take = min(quantity, units - offset)
        # Telescoping ceiling ensures ah_cost(L, a) + ah_cost(L, b, a) == ah_cost(L, a + b).
        cost += (total * (offset + take) + units - 1) // units - (total * offset + units - 1) // units
        offset = 0
        quantity -= take
        if not quantity:
            return cost
    return None


def ah_max_unit(levels, quantity, offset=0):
    """Highest unit price level touched when purchasing `quantity` units after `offset`."""
    if quantity <= 0:
        return 0
    last = 0
    for unit, units, _, _ in levels:
        if offset >= units:
            offset -= units
            continue
        last = unit
        take = min(quantity, units - offset)
        offset = 0
        quantity -= take
        if not quantity:
            return last
    return last


def buy(levels, quantity, offer=None, offset=0):
    """Compare whole NPC packs with depth-priced AH units, including leftover costs."""
    if quantity <= 0:
        return (0, 0, 0, 0)
    if not offer:
        cost = ah_cost(levels, quantity, offset)
        return None if cost is None else (cost, quantity, cost, 0)
    pack, price = offer
    packs = ceil(quantity / pack)
    best = (packs * price, 0, 0, packs * pack)
    for bundles in range(packs - 1, -1, -1):
        n = quantity - bundles * pack
        paid = ah_cost(levels, n, offset)
        if paid is None:
            break
        best = min(best, (paid + bundles * price, n, paid, bundles * pack))
    return best


def deposit_cost(sell, units, cfg):
    pct = cfg.get('deposit', DEFAULTS['deposit'])
    if sell <= 0 or units <= 0 or pct <= 0:
        return 0
    return ceil(sell * units * pct / 100 - 1e-9)


def proceeds(target, units, cfg, vendor, sell=0):
    if vendor:
        return target * units, target * units
    keep = (100 - cfg['fee']) / 100
    relists = cfg.get('relists', 0)
    reserve = cfg['reserve'] * units + (deposit_cost(sell, units, cfg) * relists if relists else 0)
    return (floor(target * units * keep + 1e-7) - reserve,
            floor(floor(target * (100 - cfg['shock']) / 100) * units * keep + 1e-7) - reserve)


def _hist_vol(history):
    if len(history) < 3:
        return None
    ps = [p for _, p in history if p > 0]
    if len(ps) < 3:
        return None
    med = median(ps)
    return round((max(ps) - min(ps)) / med, 3) if med > 0 else None


def _score(p, item):
    """Transparent risk- and capital-efficiency-adjusted score.
    Uses base / sqrt(cost + 1g) so tiny-cost dust cannot dominate, while
    rewarding both absolute profit and ROI; scales linearly-priced batches smoothly
    and stops automatically when marginal ROI falls below ~0.5x average ROI."""
    base = p['stress'] if p['stress'] > 0 else p['profit']
    eff = base / sqrt(p['cost'] + 10000)
    if base <= 0:
        return round(eff, 2)
    mult = 1.0
    if p['vendor']:
        mult = 1.15
        if p['perSlot'] < 100:
            # Penalize tedious <1s/bag-slot vendor clicking.
            mult *= max(0.05, p['perSlot'] / 100)
    else:
        grade = p.get('grade')
        lots = item.get('lots', 0)
        if grade == 'S':
            mult = 1.10
        elif grade == 'A':
            mult = 1.00
        elif lots >= 60:
            mult = 0.85
        elif lots >= 20:
            mult = 0.70
        else:
            mult = 0.50
        daily = p.get('dailySold')
        if daily and p['qty'] > daily * 0.5:
            mult *= max(0.4, (daily * 0.5) / p['qty'])
        if p.get('isGear'):
            mult *= 0.65
        if p['kind'] == 'flip':
            mult *= 0.70
            if item.get('maxStack', 1) <= 1 and grade not in ('S', 'A'):
                mult *= 0.80
        if p.get('depositWarn'):
            mult *= 0.50
        if p.get('sellIntermediate'):
            mult *= 0.25
        if p.get('cdBest') is False:
            mult *= 0.50
    return round(eff * mult, 2)


def position(kind, item, qty, cost, target, cfg, vendor=False, **extra):
    sell = item.get('sell', 0)
    net, stressed = proceeds(target, qty, cfg, vendor, sell)
    after_fee = (1 - cfg['fee'] / 100) if not vendor else 1
    relists = cfg.get('relists', 0) if not vendor else 0
    deposit1 = 0 if vendor else deposit_cost(sell, qty, cfg)
    extra_fee = 0 if vendor else (cfg['reserve'] * qty + deposit1 * relists)
    be = ceil((cost + extra_fee) / (qty * after_fee) - 1e-9)
    profit = net - cost
    hist = item.get('history', [])
    vol = _hist_vol(hist)
    slots = ceil(qty / max(1, item.get('maxStack', 1)))
    per_slot = round(profit / slots)
    dep_warn = bool(not vendor and deposit1 > 0 and profit > 0 and profit <= deposit1)
    if vendor:
        risk = '核价' if item.get('sellSource') == 'wowdb' else '回收'
    else:
        risk = (
            '高' if (stressed <= cost or item.get('lots', 0) < 20 or target > item.get('low', 0) * 1.5
                     or extra.get('isGear') or extra.get('sellIntermediate') or dep_warn
                     or (vol is not None and vol > 0.4)) else
            '中' if (len(hist) < 3 or item.get('lots', 0) < 60 or (vol is not None and vol > 0.2)) else
            '较低'
        )
    if not vendor and sell > 0:
        extra.setdefault('floor', sell * qty - cost)
        extra.setdefault('floorSource', item.get('sellSource', '未知'))
    p = dict(
        kind=kind, id=item['id'], qty=qty, cost=cost, target=target, profit=profit,
        stress=stressed - cost, roi=round(profit * 100 / cost, 2), risk=risk, be=be,
        vendor=vendor, fees=target * qty - net, slots=slots, perSlot=per_slot,
        deposit1=deposit1, depositWarn=dep_warn, **extra,
    )
    if vol is not None:
        p['histVol'] = vol
    p['score'] = _score(p, item)
    return p


def homogeneous(r):
    return (r['cls'] not in (2, 4, 12, -1) and len(r['variants']) <= 1 and r['low'] >= 1
            and not r['name'].startswith('物品 #'))


def fixed_gear(r, catalog):
    """Single-variant weapons/armor with no observed random-suffix divergence."""
    if r['cls'] not in (2, 4) or r['low'] < 1 or r['name'].startswith('物品 #'):
        return False
    variants = r.get('variants') or []
    if len(variants) != 1:
        return False
    ref_name = catalog.get(r['id'], {}).get('name')
    if ref_name:
        return variants[0][0] == ref_name
    return variants[0][0] == r['name'] and variants[0][1] >= min(2, r.get('units', 0))


def resale_cap(item):
    # The historical reference is optional. Never borrow prices from later snapshots.
    history = item['history']
    return floor(median(p for _, p in history)) if len(history) >= 3 else float('inf')


def _undercut(price):
    """Strictly lower integer copper price than `price` (100 -> 99, 100.5 -> 100)."""
    return ceil(price - 1e-9) - 1


def _wl_extra(iid, qty, watchlist):
    if not watchlist or iid not in watchlist:
        return {}
    daily, grade = watchlist[iid]
    out = dict(dailySold=daily, grade=grade)
    if daily > 0:
        out['days'] = round(qty / daily, 3)
    return out


def vendor_trade(r, budget, cfg, offset=0):
    target = r['sell']
    cost = qty = 0
    for unit, units, _, total in r['levels']:
        if unit >= target:
            break
        if offset >= units:
            offset -= units
            continue
        avail = units - offset
        rem = budget - cost
        base_paid = (total * offset + units - 1) // units
        # Exact upper bound on `n` units fitting within `rem` copper.
        n = min(avail, ((rem + base_paid) * units) // total - offset)
        while n > 0 and (total * (offset + n) + units - 1) // units - base_paid > rem:
            n -= 1
        if not n:
            break
        cost += (total * (offset + n) + units - 1) // units - base_paid
        qty += n
        offset = 0
        if n < avail:
            break
    if qty and target * qty > cost:
        return position('vendor', r, qty, cost, target, cfg, True)
    return None


def craft_unit_costs(recipes, book, offers, prof=None):
    """Lower-bound 1-unit non-cooldown craft cost per item via fixed-point iteration.
    Used both to cap flip ceilings (infinite-supply replacement cost) and to prune
    unprofitable subcraft branches."""
    mat_low = {}
    for iid, r in book.items():
        if r.get('levels'):
            mat_low[iid] = r['levels'][0][0]
    for iid, (pack, price) in offers.items():
        u = price / pack
        if iid not in mat_low or u < mat_low[iid]:
            mat_low[iid] = u
    active = [rec for rec in recipes if rec.get('cd') == 0 and (prof is None or rec['prof'] == prof)]
    # Verify 1-run material availability before allowing a recipe to lower a bound.
    craft_u = {}
    for _ in range(MAX_SUB_DEPTH + 1):
        changed = False
        for rec in active:
            total = 0.0
            for mi, mn in rec['mats']:
                u = mat_low.get(mi)
                if u is None:
                    total = -1.0
                    break
                # On first pass, require enough AH units when no NPC offer & not yet craftable.
                if mi not in offers and mi not in craft_u and book.get(mi, {}).get('units', 0) < mn:
                    total = -1.0
                    break
                total += u * mn
            if total <= 0:
                continue
            cu = total / rec['yieldMin']
            oid = rec['output']
            if oid not in craft_u or cu < craft_u[oid] - 1e-9:
                craft_u[oid] = cu
                if oid not in mat_low or cu < mat_low[oid] - 1e-9:
                    mat_low[oid] = cu
                    changed = True
        if not changed:
            break
    return craft_u


def flip_trade(r, budget, cfg, craft_caps=None, watchlist=None):
    if r['lots'] < 10 or r['units'] < 20:
        return None
    flip_share = cfg.get('flipShare', cfg['share'])
    min_roi = cfg.get('minFlipRoi', 0)
    keep = (100 - cfg['fee']) / 100
    limit = max(1, floor(r['units'] * flip_share / 100))
    ceiling = min(floor(r['q1']), resale_cap(r))
    craft_cap = None
    if craft_caps and r['id'] in craft_caps and keep > 0:
        cc = floor(craft_caps[r['id']] / keep)
        if cc < ceiling:
            ceiling = cc
            craft_cap = cc
    cost = qty = 0
    best = None
    levels = r['levels']
    for idx, (unit, n, _, total) in enumerate(levels[:-1]):
        cost += total
        qty += n
        if qty > limit or cost > budget or unit >= ceiling:
            break
        nxt_unit, nxt_units, _, _ = levels[idx + 1]
        ask = min(_undercut(nxt_unit), ceiling)
        if ask <= unit:
            continue
        # Require a solid resting wall at `nextPrice` at least as large as `qty`.
        if nxt_units < qty:
            continue
        # Never recommend flipping on AH when dumping straight to NPC yields at least as much.
        if r['sell'] and floor(ask * qty * keep + 1e-7) <= r['sell'] * qty:
            continue
        extra = dict(nextPrice=nxt_unit, **_wl_extra(r['id'], qty, watchlist))
        if craft_cap is not None and ask == craft_cap:
            extra['craftCap'] = craft_cap
        candidate = position('flip', r, qty, cost, ask, cfg, **extra)
        if candidate['profit'] <= 0 or candidate['roi'] < min_roi:
            continue
        if not best or rank(candidate) > rank(best):
            best = candidate
    return best


def _index_subcrafts(recipes):
    by_out = defaultdict(list)
    for rec in recipes:
        if rec.get('cd') == 0:
            by_out[rec['output']].append(rec)
    return by_out


def _acquire(iid, need, book, offers, by_out, craft_bounds, mode, prof,
             used, npc_left, raw_ah, raw_npc, sub_steps, visiting, depth=0):
    """Acquire `need` units of `iid` using shared (used, npc_left) inventory without
    double-counting AH depth. Mutates dicts in place on success; returns added cost or None."""
    avail_left = npc_left.get(iid, 0)
    if avail_left >= need:
        npc_left[iid] = avail_left - need
        return 0
    short = need - avail_left
    info = book.get(iid, {})
    if info.get('cls') in (2, 4) and len(info.get('variants', ())) > 1 and not by_out.get(iid):
        return None
    purchase = None
    if not (info.get('cls') in (2, 4) and len(info.get('variants', ())) > 1):
        purchase = buy(info.get('levels', ()), short, offers.get(iid), used.get(iid, 0))
    best_cost = purchase[0] if purchase is not None else None
    best_state = None
    # Try subcrafting strictly when enabled, within depth limit, and lower bound can beat buy.
    if mode != 'none' and depth < MAX_SUB_DEPTH and iid not in visiting:
        bound = craft_bounds.get(iid) if craft_bounds is not None else 0
        if bound is not None and (best_cost is None or bound * short < best_cost):
            for rec in by_out.get(iid, ()):
                if mode == 'same' and rec['prof'] != prof:
                    continue
                sub_runs = ceil(short / rec['yieldMin'])
                u2 = used.copy()
                l2 = npc_left.copy()
                if avail_left:
                    l2[iid] = 0
                a2 = raw_ah.copy()
                n2 = raw_npc.copy()
                s2 = list(sub_steps)
                sub_cost = 0
                ok = True
                nxt_vis = visiting | {iid}
                for mi, mn in rec['mats']:
                    mc = _acquire(mi, mn * sub_runs, book, offers, by_out, craft_bounds,
                                  mode, prof, u2, l2, a2, n2, s2, nxt_vis, depth + 1)
                    if mc is None:
                        ok = False
                        break
                    sub_cost += mc
                if ok and (best_cost is None or sub_cost < best_cost):
                    leftover = sub_runs * rec['yieldMin'] - short
                    if leftover:
                        l2[iid] = l2.get(iid, 0) + leftover
                    s2.append((rec['spell'], iid, rec['prof'], sub_runs, sub_runs * rec['yieldMin'], sub_cost))
                    best_cost = sub_cost
                    best_state = (u2, l2, a2, n2, s2)
    if best_cost is None:
        return None
    if best_state is not None:
        u2, l2, a2, n2, s2 = best_state
        used.clear(); used.update(u2)
        npc_left.clear(); npc_left.update(l2)
        raw_ah.clear(); raw_ah.update(a2)
        raw_npc.clear(); raw_npc.update(n2)
        sub_steps[:] = s2
        return best_cost
    # Commit direct AH/NPC purchase.
    if avail_left:
        npc_left[iid] = 0
    subtotal, ah_q, paid, npc_q = purchase
    if ah_q:
        used[iid] = used.get(iid, 0) + ah_q
        raw_ah[iid] = raw_ah.get(iid, 0) + ah_q
    if npc_q:
        raw_npc[iid] = raw_npc.get(iid, 0) + npc_q
        leftover = npc_q + ah_q - short
        if leftover:
            npc_left[iid] = npc_left.get(iid, 0) + leftover
    return subtotal


def _cost_recipe_direct(recipe, count, book, catalog, offers, init_used=None):
    """Fast path when no reagent has an eligible subcraft."""
    total_cost = 0
    mats = []
    for mi, mn in recipe['mats']:
        info = book.get(mi, {})
        if info.get('cls') in (2, 4) and len(info.get('variants', ())) > 1:
            return None
        need = mn * count
        pu = buy(info.get('levels', ()), need, offers.get(mi), (init_used or {}).get(mi, 0))
        if pu is None:
            return None
        sub, ah_q, paid, npc_q = pu
        total_cost += sub
        name = info.get('name') or catalog.get(mi, {}).get('name', f'物品 #{mi}')
        mats.append(dict(id=mi, name=name, need=need, ah=ah_q, paid=paid, npc=npc_q, cost=sub))
    return total_cost, total_cost, total_cost, mats, [], []


def _cost_recipe(recipe, count, book, catalog, offers, by_out, craft_bounds, mode, cfg,
                 init_used=None, init_left=None):
    """Cost `count` runs of `recipe`. Returns tuple or None if unfulfillable."""
    if mode == 'none' and not init_left:
        fast = _cost_recipe_direct(recipe, count, book, catalog, offers, init_used)
        if fast is None:
            return None
        tc, ot, dc, mats, sl, rl = fast
        return tc, ot, dc, mats, sl, rl, None, None, None, None
    used = dict(init_used) if init_used else {}
    npc_left = dict(init_left) if init_left else {}
    raw_ah, raw_npc, sub_steps = {}, {}, []
    mats = []
    total_cost = 0
    opp_total = 0
    keep = (100 - cfg['fee']) / 100
    visiting = {recipe['output']}
    for mi, mn in recipe['mats']:
        info = book.get(mi, {})
        if info.get('cls') in (2, 4) and len(info.get('variants', ())) > 1 and mode == 'none':
            return None
        need = mn * count
        prev_ah = raw_ah.get(mi, 0)
        prev_npc = raw_npc.get(mi, 0)
        prev_steps = len(sub_steps)
        prev_used_i = used.get(mi, 0)
        sub = _acquire(mi, need, book, offers, by_out, craft_bounds, mode, recipe['prof'],
                       used, npc_left, raw_ah, raw_npc, sub_steps, visiting, 0)
        if sub is None:
            return None
        total_cost += sub
        name = info.get('name') or catalog.get(mi, {}).get('name', f'物品 #{mi}')
        crafted = len(sub_steps) > prev_steps
        if crafted:
            top_step = sub_steps[-1]
            mats.append(dict(id=mi, name=name, need=need, ah=0, paid=0, npc=0, cost=sub,
                             crafted=True, via=top_step[2], spell=top_step[0]))
            # Opportunity cost: net proceeds from directly selling this liquid intermediate on AH.
            opp_i = sub
            if info and info.get('levels') and homogeneous(info) and info['lots'] >= 8 and mi not in offers:
                direct_ask = _undercut(info['low'])
                if direct_ask > 0:
                    direct_net = floor(direct_ask * need * keep + 1e-7) - cfg['reserve'] * need
                    if direct_net > opp_i:
                        opp_i = direct_net
            opp_total += opp_i
        else:
            d_ah = raw_ah.get(mi, 0) - prev_ah
            d_npc = raw_npc.get(mi, 0) - prev_npc
            d_paid = ah_cost(info.get('levels', ()), d_ah, prev_used_i) if d_ah else 0
            mats.append(dict(id=mi, name=name, need=need, ah=d_ah, paid=d_paid, npc=d_npc, cost=sub))
            opp_total += sub
    # Compute direct AH/NPC comparison cost when subcrafts were used (from initial depth).
    direct_cost = total_cost
    if sub_steps:
        dc = 0
        for mi, mn in recipe['mats']:
            info = book.get(mi, {})
            if info.get('cls') in (2, 4) and len(info.get('variants', ())) > 1:
                dc = None
                break
            pu = buy(info.get('levels', ()), mn * count, offers.get(mi), (init_used or {}).get(mi, 0))
            if pu is None:
                dc = None
                break
            dc += pu[0]
        direct_cost = dc
    # Aggregate raw shopping list & subcraft steps when subcrafts occurred.
    raw_list = []
    sub_list = []
    if sub_steps:
        merged_sub = defaultdict(lambda: [0, 0, 0])  # spell,id,prof -> runs, qty, cost
        for sp, iid, pr, rn, q, c in sub_steps:
            acc = merged_sub[(sp, iid, pr)]
            acc[0] += rn; acc[1] += q; acc[2] += c
        for (sp, iid, pr), (rn, q, c) in merged_sub.items():
            nm = book.get(iid, {}).get('name') or catalog.get(iid, {}).get('name', f'物品 #{iid}')
            sub_list.append(dict(spell=sp, id=iid, name=nm, prof=pr, runs=rn, qty=q, cost=c))
        for iid in sorted(set(raw_ah) | set(raw_npc)):
            aq = raw_ah.get(iid, 0)
            nq = raw_npc.get(iid, 0)
            ap = ah_cost(book.get(iid, {}).get('levels', ()), aq, (init_used or {}).get(iid, 0)) if aq else 0
            offer = offers.get(iid)
            np = (nq // offer[0]) * offer[1] if nq and offer else 0
            nm = book.get(iid, {}).get('name') or catalog.get(iid, {}).get('name', f'物品 #{iid}')
            raw_list.append(dict(id=iid, name=nm, need=aq + nq, ah=aq, paid=ap, npc=nq, cost=ap + np))
    return total_cost, opp_total, direct_cost, mats, sub_list, raw_list, used, npc_left, raw_ah, raw_npc


def _synth_item(iid, catalog):
    ref = catalog.get(iid, {})
    return dict(
        id=iid, name=ref.get('name', f'物品 #{iid}'), category='', sub='',
        quality=int(ref.get('quality', 1) or 1), icon=0,
        sell=int(ref.get('sell_price_copper', 0) or 0),
        sellSource='wowdb' if ref else '未知',
        cls=int(ref.get('class_id', -1) if ref.get('class_id') is not None else -1),
        maxStack=max(1, int(ref.get('max_stack') or 1)),
        lots=0, units=0, low=0, q1=0, median=0, q3=0,
        levels=[], variants=[], history=[], prior=None,
    )


def craft_plan(recipe, book, catalog, offers, cfg, budget,
               by_out=None, craft_bounds=None, watchlist=None):
    oid = recipe['output']
    out = book.get(oid)
    on_ah = bool(out and out.get('levels'))
    if not out:
        out = _synth_item(oid, catalog)
    size = recipe['yieldMin']
    sell = out['sell']
    bonding = catalog.get(oid, {}).get('bonding', 0)
    is_gear = out['cls'] in (2, 4)
    allow_gear = bool(cfg.get('craftGear', 0)) and is_gear and fixed_gear(out, catalog)
    can_post = (on_ah and out['cls'] != 12 and bonding not in (1, 4)
                and out['lots'] >= 8 and oid not in offers
                and (homogeneous(out) or allow_gear))
    ask = min(_undercut(out['low']), resale_cap(out)) if can_post else 0
    if not sell and ask <= 0:
        return None
    limit = max(size, floor(out['units'] * cfg['share'] / 100)) if can_post else 0
    max_runs = 1 if recipe['cd'] or recipe['cd'] is None else cfg['batches']
    mode = cfg.get('subcraft', 'none') if by_out else 'none'
    if by_out is None:
        by_out = {}
    if not sell:
        max_runs = min(max_runs, max(1, limit // size))
    partial_cache = bool(is_gear and sum(v[1] for v in out.get('variants', ())) < out.get('units', 0))
    cd = recipe['cd']
    cd_group = recipe.get('cdGroup', '')
    has_pack = any(offers.get(mi, (1, 0))[0] > 1 for mi, _ in recipe['mats'])
    can_sub = mode != 'none' and any(
        by_out.get(mi) and (mode == 'any' or any(r['prof'] == recipe['prof'] for r in by_out[mi]))
        for mi, _ in recipe['mats']
    )
    eff_mode = mode if can_sub else 'none'
    # Exact per-run lower bound (allows fractional packs/subcrafts at top of book):
    # if vendor payout per run cannot beat this bound, no count >= 1 can profit via vendor.
    vendor_viable = False
    ah_viable = False
    lb = 0.0
    ok_lb = True
    if eff_mode != 'none' and craft_bounds is None:
        vendor_viable = sell > 0
        ah_viable = ask > 0
    else:
        for mi, mn in recipe['mats']:
            u = float('inf')
            if mi in book and book[mi].get('levels'):
                u = min(u, book[mi]['levels'][0][0])
            if mi in offers:
                pk, pr = offers[mi]
                u = min(u, pr / pk)
            if eff_mode != 'none' and mi in craft_bounds:
                u = min(u, craft_bounds[mi])
            if u == float('inf'):
                ok_lb = False
                break
            lb += u * mn
        if not ok_lb:
            return None
        if sell > 0:
            vendor_viable = sell * size > lb - 1e-9
        if ask > 0:
            # Upper bound on per-run AH net (ignores floor rounding down and fractional deposit).
            ah_net_ub = ask * size * (100 - cfg['fee']) / 100 - cfg['reserve'] * size
            ah_viable = ah_net_ub > lb - 1e-9
    if not vendor_viable:
        if ah_viable:
            max_runs = min(max_runs, max(1, limit // size))
        else:
            # Keep a single run for on-AH losing-recipe inspection; skip off-AH losses entirely.
            if not on_ah:
                return None
            max_runs = 1
    best = None
    prev_v = prev_a = None
    for count in range(1, max_runs + 1):
        qty = count * size
        if not sell and (ask <= 0 or qty > limit):
            break
        costed = _cost_recipe(recipe, count, book, catalog, offers, by_out, craft_bounds, eff_mode, cfg)
        if costed is None:
            break
        cost, opp_total, direct_cost, mats, sub_list, raw_list, _, _, _, _ = costed
        if cost > budget or not cost:
            break
        v_prof = sell * qty - cost if sell > 0 else None
        a_prof = (proceeds(ask, qty, cfg, False, sell)[0] - cost) if (ask > 0 and qty <= limit) else None
        for target, vendor in ((sell, True), (ask, False)):
            if target <= 0 or (not vendor and qty > limit):
                continue
            extra = dict(spell=recipe['spell'], mats=mats, prof=recipe['prof'],
                         skill=recipe['skill'], cd=cd, cdGroup=cd_group,
                         runs=count, yieldMin=size)
            if not vendor:
                extra.update(_wl_extra(oid, qty, watchlist))
                if is_gear:
                    extra['isGear'] = True
                    if partial_cache:
                        extra['partialCache'] = True
                if v_prof is not None and v_prof > 0:
                    extra['altVendor'] = v_prof
            if sub_list:
                extra['subcrafts'] = sub_list
                extra['rawMats'] = raw_list
                if direct_cost is not None and direct_cost > cost:
                    extra['save'] = direct_cost - cost
                if opp_total > cost:
                    net_est = sell * qty if vendor else (a_prof + cost)
                    val_add = net_est - opp_total
                    extra['valueAdd'] = val_add
                    if net_est > cost and val_add < 0:
                        extra['sellIntermediate'] = True
            plan = position('craft', out, qty, cost, target, cfg, vendor, **extra)
            if cd and cd > 0:
                plan['cdDaily'] = round(plan['profit'] * 86400 / cd)
            if not best or rank(plan) > rank(best):
                best = plan
        # Marginal cost is non-decreasing when no whole-pack NPC bundle or subcraft leftover exists;
        # once neither exit gains incremental profit vs the prior run, stop scaling.
        if count >= 2 and not has_pack and not sub_list:
            v_grow = vendor_viable and v_prof is not None and prev_v is not None and v_prof > prev_v
            a_grow = a_prof is not None and prev_a is not None and a_prof > prev_a
            if not v_grow and not a_grow:
                break
        elif count >= 20 and vendor_viable and a_prof is None and v_prof is not None and prev_v is not None and v_prof < prev_v and v_prof <= 0:
            break
        prev_v, prev_a = v_prof, a_prof
    if not on_ah and (not best or best['profit'] <= 0):
        return None
    return best


def _tier(p):
    if p['profit'] <= 0:
        return 0
    unverified = bool(p.get('vendor') and p.get('risk') == '核价')
    good = (p['stress'] > 0 and not p.get('sellIntermediate') and p.get('cdBest', True) is not False)
    if not unverified and good:
        return 3
    if unverified:
        return 2
    return 1


def rank(p):
    # Priority: verified stress-positive > unverified wowdb vendor > verified thin/suboptimal > losing;
    # within tier, rank by risk- and capital-efficiency-adjusted score.
    return (_tier(p), p.get('score', p['stress'] if p['stress'] > 0 else p['profit']), p['profit'], p['roi'])


def analyze(book, catalog, recipes, offers, cfg, watchlist=None):
    budget = round(cfg['budget'] * 10000)
    plans = []
    # Lower-bound non-cooldown craft cost across ALL professions caps flip ceilings.
    all_craft_u = craft_unit_costs(recipes, book, offers, prof=None)
    for iid, r in book.items():
        # Vendor arbitrage works for all item classes & variants (sellPrice is per itemID).
        if r.get('low', 0) > 0 and r['sell'] > r['low']:
            v = vendor_trade(r, budget, cfg)
            if v:
                plans.append(v)
        if homogeneous(r) and iid not in offers:
            flip = flip_trade(r, budget, cfg, craft_caps=all_craft_u, watchlist=watchlist)
            if flip:
                plans.append(flip)
    mode = cfg.get('subcraft', 'none')
    by_out = _index_subcrafts(recipes) if mode != 'none' else {}
    bounds_cache = {None: all_craft_u}
    for recipe in recipes:
        oid = recipe['output']
        item = book.get(oid)
        if not item and not catalog.get(oid, {}).get('sell_price_copper'):
            continue
        if mode == 'same':
            pr = recipe['prof']
            if pr not in bounds_cache:
                bounds_cache[pr] = craft_unit_costs(recipes, book, offers, prof=pr)
            bounds = bounds_cache[pr]
        else:
            bounds = all_craft_u
        plan = craft_plan(recipe, book, catalog, offers, cfg, budget,
                          by_out=by_out, craft_bounds=bounds, watchlist=watchlist)
        if plan:
            plans.append(plan)
    # Mark best recipe within each shared cooldown group.
    cd_groups = defaultdict(list)
    for p in plans:
        if p['kind'] == 'craft' and p.get('cdGroup') and p['profit'] > 0:
            cd_groups[(p['prof'], p['cdGroup'])].append(p)
    for group in cd_groups.values():
        if len(group) <= 1:
            continue
        winner = max(group, key=rank)
        w_name = book.get(winner['id'], {}).get('name') or catalog.get(winner['id'], {}).get('name', f"物品 #{winner['id']}")
        for p in group:
            p['cdBest'] = (p is winner)
            if p is not winner:
                p['cdBestName'] = w_name
                p['score'] = _score(p, book.get(p['id']) or _synth_item(p['id'], catalog))
    return sorted(plans, key=rank, reverse=True)


def portfolio(plans, book, recipes, offers, cfg, catalog=None, prof='', include_gear=True):
    """Build a non-conflicting, single-budget execution plan sharing AH depth,
    NPC bundle leftovers, and cooldown groups."""
    catalog = catalog or {}
    budget = round(cfg['budget'] * 10000)
    rem = budget
    rec_by_spell = {r['spell']: r for r in recipes}
    mode = cfg.get('subcraft', 'none')
    by_out = _index_subcrafts(recipes) if mode != 'none' else {}
    all_bounds = craft_unit_costs(recipes, book, offers, prof=None) if mode != 'none' else {}
    bounds_cache = {None: all_bounds}

    used_ah = {}
    npc_left = {}
    used_cd = set()
    used_out = defaultdict(int)
    used_flip = set()
    shop_ah = defaultdict(int)
    shop_npc = defaultdict(int)
    actions = []
    skipped = 0

    for p in plans:
        if rem <= 0:
            break
        if _tier(p) < 3:
            continue
        if prof and p['kind'] == 'craft' and p['prof'] != prof:
            continue
        if not include_gear and p.get('isGear'):
            continue
        kind = p['kind']
        if kind == 'craft':
            cd_key = ((p['prof'], p['cdGroup']) if p.get('cdGroup')
                      else (('spell', p['spell']) if p.get('cd') or p.get('cd') is None else None))
            if cd_key and cd_key in used_cd:
                skipped += 1
                continue
            if p['id'] in used_flip:
                skipped += 1
                continue
            rec = rec_by_spell.get(p['spell'])
            if not rec:
                continue
            out = book.get(p['id']) or _synth_item(p['id'], catalog)
            if not p['vendor']:
                share_cap = max(rec['yieldMin'], floor(out['units'] * cfg['share'] / 100))
                max_add = (share_cap - used_out[p['id']]) // rec['yieldMin']
                if max_add <= 0:
                    skipped += 1
                    continue
                hi = min(p['runs'], max_add)
            else:
                hi = p['runs']
            if mode == 'same':
                pr = rec['prof']
                if pr not in bounds_cache:
                    bounds_cache[pr] = craft_unit_costs(recipes, book, offers, prof=pr)
                bounds = bounds_cache[pr]
            else:
                bounds = all_bounds
            # Binary-search the largest `runs <= hi` with cost <= rem (monotone),
            # then step down to the highest run that stays profitable under stress.
            lo, r_hi, fit_hi = 1, hi, 0
            while lo <= r_hi:
                mid = (lo + r_hi) // 2
                costed = _cost_recipe(rec, mid, book, catalog, offers, by_out, bounds, mode, cfg,
                                      init_used=used_ah, init_left=npc_left)
                if costed is not None and 0 < costed[0] <= rem:
                    fit_hi = mid
                    lo = mid + 1
                else:
                    r_hi = mid - 1
            chosen = None
            for mid in range(fit_hi, 0, -1):
                costed = _cost_recipe(rec, mid, book, catalog, offers, by_out, bounds, mode, cfg,
                                      init_used=used_ah, init_left=npc_left)
                if costed is None or costed[0] > rem or costed[0] <= 0:
                    continue
                cost, _, _, mats_c, sub_list, _, u2, l2, r_ah, r_npc = costed
                qty = mid * rec['yieldMin']
                net, stressed = proceeds(p['target'], qty, cfg, p['vendor'], out['sell'])
                if stressed > cost and net > cost:
                    if u2 is None:
                        # Fast path returned no mutated state; materialize from mats_c.
                        u2 = dict(used_ah)
                        l2 = dict(npc_left)
                        r_ah, r_npc = {}, {}
                        for mc in mats_c:
                            if mc['ah']:
                                u2[mc['id']] = u2.get(mc['id'], 0) + mc['ah']
                                r_ah[mc['id']] = r_ah.get(mc['id'], 0) + mc['ah']
                            if mc['npc']:
                                r_npc[mc['id']] = r_npc.get(mc['id'], 0) + mc['npc']
                                left = mc['ah'] + mc['npc'] - mc['need']
                                if left:
                                    l2[mc['id']] = l2.get(mc['id'], 0) + left
                    chosen = (mid, qty, cost, net - cost, stressed - cost, sub_list, u2, l2, r_ah, r_npc)
                    break
            if not chosen:
                skipped += 1
                continue
            mid, qty, cost, prof_c, stress_c, sub_list, u2, l2, r_ah, r_npc = chosen
            used_ah, npc_left = u2, l2
            for iid, q in r_ah.items():
                shop_ah[iid] += q
            for iid, q in r_npc.items():
                shop_npc[iid] += q
            if cd_key:
                used_cd.add(cd_key)
            if not p['vendor']:
                used_out[p['id']] += qty
            rem -= cost
            actions.append(dict(
                kind='craft', id=p['id'], spell=p['spell'], name=out['name'],
                prof=p['prof'], skill=p['skill'], runs=mid, qty=qty,
                vendor=p['vendor'], cost=cost, target=p['target'],
                profit=prof_c, stress=stress_c, roi=round(prof_c * 100 / cost, 2),
                cd=p['cd'], cdGroup=p.get('cdGroup', ''), isGear=bool(p.get('isGear')),
                grade=p.get('grade'), subcrafts=sub_list,
            ))
        elif kind == 'vendor':
            r = book.get(p['id'])
            if not r:
                continue
            v = vendor_trade(r, rem, cfg, offset=used_ah.get(p['id'], 0))
            if not v or v['perSlot'] < 100:
                if v:
                    skipped += 1
                continue
            used_ah[p['id']] = used_ah.get(p['id'], 0) + v['qty']
            shop_ah[p['id']] += v['qty']
            rem -= v['cost']
            actions.append(dict(
                kind='vendor', id=p['id'], name=r['name'], qty=v['qty'], slots=v['slots'],
                vendor=True, cost=v['cost'], target=v['target'],
                profit=v['profit'], stress=v['stress'], roi=v['roi'],
            ))
        elif kind == 'flip':
            if used_ah.get(p['id'], 0) > 0 or p['id'] in used_out or p['cost'] > rem:
                skipped += 1
                continue
            r = book.get(p['id'])
            if not r:
                continue
            used_ah[p['id']] = p['qty']
            used_flip.add(p['id'])
            used_out[p['id']] += p['qty']
            shop_ah[p['id']] += p['qty']
            rem -= p['cost']
            actions.append(dict(
                kind='flip', id=p['id'], name=r['name'], qty=p['qty'],
                vendor=False, cost=p['cost'], target=p['target'],
                profit=p['profit'], stress=p['stress'], roi=p['roi'],
                grade=p.get('grade'),
            ))

    shopping = []
    for iid in sorted(set(shop_ah) | set(shop_npc), key=lambda i: (-(shop_ah.get(i, 0) > 0), i)):
        aq = shop_ah.get(iid, 0)
        nq = shop_npc.get(iid, 0)
        lvls = book.get(iid, {}).get('levels', ())
        ap = ah_cost(lvls, aq) if aq else 0
        offer = offers.get(iid)
        np = (nq // offer[0]) * offer[1] if nq and offer else 0
        nm = book.get(iid, {}).get('name') or catalog.get(iid, {}).get('name', f'物品 #{iid}')
        shopping.append(dict(
            id=iid, name=nm, ah=aq, paid=ap, npc=nq, npcPaid=np,
            total=ap + np, maxUnit=ah_max_unit(lvls, aq) if aq else 0,
        ))
    total_cost = sum(a['cost'] for a in actions)
    total_profit = sum(a['profit'] for a in actions)
    total_stress = sum(a['stress'] for a in actions)
    return dict(
        budget=budget, cost=total_cost, remaining=budget - total_cost,
        profit=total_profit, stress=total_stress,
        roi=round(total_profit * 100 / total_cost, 2) if total_cost else 0,
        actions=actions, shopping=shopping, skippedConflicts=skipped,
    )
