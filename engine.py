"""Depth-based single-position & non-conflicting portfolio simulations.
No assumption about completed trades. Monetary values use copper."""
from collections import defaultdict
import heapq
from math import ceil, floor, sqrt
from statistics import median

from item_prices import no_vendor_ids, sell_price

DEFAULTS = dict(
    budget=100, fee=5, shock=15, reserve=0, batches=20, share=5,
    flipShare=2, minFlipRoi=15, deposit=15, relists=0,
    subcraft='same', craftGear=1,
    hourlyGold=30, opBaseSec=20, buySec=8, postSec=4,
)
LIMITS = dict(
    budget=(0.01, 1000000), fee=(0, 30), shock=(0, 90), reserve=(0, 100000),
    batches=(1, 500), share=(1, 25),
    flipShare=(0.2, 25), minFlipRoi=(0, 500), deposit=(0, 100), relists=(0, 10),
    craftGear=(0, 1),
    hourlyGold=(0, 10000), opBaseSec=(0, 600), buySec=(0, 120), postSec=(0, 120),
)
INT_KEYS = ('batches', 'reserve', 'relists', 'craftGear', 'opBaseSec')
SUBCRAFT_MODES = ('none', 'same', 'any')
MAX_SUB_DEPTH = 3
VENDOR_BAG_CAP = 48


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


def ah_lots(levels, quantity, offset=0, max_stack=1):
    """Estimated AH listings touched when buying `quantity` units after `offset`.
    Uses telescoping ceilings so ah_lots(L, a) + ah_lots(L, b, a) == ah_lots(L, a + b)."""
    if quantity <= 0:
        return 0
    ms = max(1, int(max_stack or 1))
    total_lots = 0
    rem = quantity
    off = offset
    for _, units, lots, _ in levels:
        if off >= units:
            off -= units
            continue
        take = min(rem, units - off)
        eff = max(int(lots or 1), ceil(units / ms))
        total_lots += (eff * (off + take) + units - 1) // units - (eff * off + units - 1) // units
        off = 0
        rem -= take
        if not rem:
            return total_lots
    return total_lots + ceil(rem / ms)


def craft_timing(recipe, catalog=None):
    return dict(castSec=recipe_cast_sec(recipe, catalog),
                castEstimated=not recipe or recipe.get('castSec') is None)


def recipe_cast_sec(recipe, catalog=None):
    """Per-run crafting cast duration in seconds based on Classic/Infinite WoW mechanics."""
    if not recipe:
        return 2.5
    explicit = recipe.get('castSec')
    if explicit is not None and explicit >= 0:
        return float(explicit)
    if recipe.get('convert'):
        return 1.5
    prof = recipe.get('prof', '')
    cd = recipe.get('cd') or 0
    if cd > 0:
        return 25.0 if prof == '炼金术' else 10.0
    oid = recipe.get('output')
    cls = (catalog.get(oid, {}).get('class_id', -1) if catalog and oid is not None else -1)
    sk = int(recipe.get('skill') or recipe.get('learnedAt') or 0)
    if prof == '烹饪':
        return 2.0
    if prof == '急救':
        return 1.5
    if prof in ('毒药', '采矿'):
        return 3.0
    if prof == '炼金术':
        return 10.0 if sk >= 300 else 3.0
    if cls in (1, 11):
        return 10.0 if sk >= 275 else 6.0
    if cls in (2, 4):
        return 12.0 if sk >= 250 else (8.0 if sk >= 150 else 5.0)
    if prof == '附魔':
        return 4.0
    if cls in (5, 7):
        return 2.5
    return 3.0


def time_cost_copper(sec, cfg):
    """Convert active operation seconds into copper opportunity cost at `hourlyGold`."""
    rate = cfg.get('hourlyGold', DEFAULTS['hourlyGold'])
    if sec <= 0 or rate <= 0:
        return 0
    return round(sec * rate * 10000 / 3600)


def _sell_time(slots, vendor, cfg):
    """Selling/posting time in seconds for `slots` bag stacks (including relists or bag trips)."""
    if slots <= 0:
        return 0.0
    post = float(cfg.get('postSec', DEFAULTS['postSec']))
    if vendor:
        op_base = float(cfg.get('opBaseSec', DEFAULTS['opBaseSec']))
        trips = max(0, ceil(slots / VENDOR_BAG_CAP) - 1)
        return slots * (post * 0.5) + trips * op_base
    relists = int(cfg.get('relists', 0) or 0)
    return slots * post * (1 + relists)


def _delta_sell_time(prev_slots, new_slots, vendor, cfg):
    return _sell_time(new_slots, vendor, cfg) - _sell_time(prev_slots, vendor, cfg)


def _pack_time(base_t, buy_t, craft_t, sell_t):
    b = round(base_t, 1)
    bu = round(buy_t, 1)
    cr = round(craft_t, 1)
    se = round(sell_t, 1)
    return round(b + bu + cr + se, 1), dict(base=b, buy=bu, craft=cr, sell=se)


def _craft_prep_time(recipe, runs, mats, raw_mats, subcrafts, book, catalog, rec_map, cfg):
    """Setup, material purchase, and crafting cast time shared across vendor/AH exits."""
    op_base = float(cfg.get('opBaseSec', DEFAULTS['opBaseSec']))
    buy_sec = float(cfg.get('buySec', DEFAULTS['buySec']))
    base_t = op_base
    buy_t = 0.0
    craft_t = runs * recipe_cast_sec(recipe, catalog)
    if subcrafts:
        base_t += len(subcrafts) * (0.15 * op_base)
        profs = {recipe['prof']}
        for s in subcrafts:
            srec = rec_map.get(s['spell']) if rec_map else None
            s.update(craft_timing(srec, catalog))
            craft_t += s['runs'] * s['castSec']
            profs.add(s['prof'])
        base_t += max(0, len(profs) - 1) * op_base
    used_mats = raw_mats if subcrafts else (mats or ())
    book = book or {}
    catalog = catalog or {}
    for m in used_mats:
        mi = m['id']
        info = book.get(mi) or {}
        ms = max(1, int(info.get('maxStack') or catalog.get(mi, {}).get('max_stack') or 1))
        aq = m.get('ah', 0)
        nq = m.get('npc', 0)
        if aq > 0:
            lots = ah_lots(info.get('levels', ()), aq, 0, ms)
            buy_t += buy_sec + max(0, lots - 1) * (0.25 * buy_sec)
        if nq > 0:
            buy_t += 0.5 * buy_sec + ceil(nq / ms) * (0.0625 * buy_sec)
    return base_t, buy_t, craft_t


def estimate_time(kind, item, qty, cfg, vendor=False, book=None, catalog=None,
                  mats=None, raw_mats=None, subcrafts=None, recipe=None, rec_map=None, offset=0):
    """Estimate total active execution seconds and 4-part breakdown (base/buy/craft/sell)."""
    slots = ceil(qty / max(1, int(item.get('maxStack', 1) or 1)))
    sell_t = _sell_time(slots, vendor, cfg)
    if kind == 'craft' and recipe is not None:
        runs = max(1, ceil(qty / max(1, int(recipe.get('yieldMin', 1) or 1))))
        base_t, buy_t, craft_t = _craft_prep_time(recipe, runs, mats, raw_mats, subcrafts, book, catalog, rec_map, cfg)
        return _pack_time(base_t, buy_t, craft_t, sell_t)
    op_base = float(cfg.get('opBaseSec', DEFAULTS['opBaseSec']))
    buy_sec = float(cfg.get('buySec', DEFAULTS['buySec']))
    ms = max(1, int(item.get('maxStack', 1) or 1))
    lots = ah_lots(item.get('levels', ()), qty, offset, ms)
    buy_t = buy_sec + max(0, lots - 1) * (0.25 * buy_sec)
    return _pack_time(op_base, buy_t, 0.0, sell_t)


def buy(levels, quantity, offer=None, offset=0):
    """Compare whole NPC packs with depth-priced AH units, including leftover costs."""
    if quantity <= 0:
        return (0, 0, 0, 0)
    if not offer:
        cost = ah_cost(levels, quantity, offset)
        return None if cost is None else (cost, quantity, cost, 0)
    pack, price = offer
    if pack == 1:
        best = (quantity * price, 0, 0, quantity)
        taken = paid = 0
        rem = quantity
        off = offset
        for _, units, _, total in levels:
            if off >= units:
                off -= units
                continue
            if total >= price * units:
                break
            avail = units - off
            take = rem if rem < avail else avail
            paid += (total * (off + take) + units - 1) // units - (total * off + units - 1) // units
            taken += take
            rem -= take
            # Trim trailing fractional units whose marginal cost equals NPC price (exact tie-break).
            trim = 0
            if total % units:
                t = take
                while t > 0 and ((total * (off + t) + units - 1) // units
                                 - (total * (off + t - 1) + units - 1) // units) >= price:
                    t -= 1
                trim = take - t
            off = 0
            cand = (paid + rem * price, taken - trim, paid - trim * price, rem + trim)
            if cand < best:
                best = cand
            if not rem:
                break
        return best
    packs = ceil(quantity / pack)
    best = (packs * price, 0, 0, packs * pack)
    if not levels:
        return best
    li = 0
    n_lvls = len(levels)
    off = offset
    while li < n_lvls and off >= levels[li][1]:
        off -= levels[li][1]
        li += 1
    if li >= n_lvls:
        return best
    paid = taken = 0
    need = quantity - (packs - 1) * pack
    for bundles in range(packs - 1, -1, -1):
        # Once the next AH tier costs >= NPC unit price, no full `pack` chunk can beat NPC.
        if need == pack and levels[li][3] * pack >= price * levels[li][1]:
            break
        rem = need
        while rem and li < n_lvls:
            _, units, _, total = levels[li]
            avail = units - off
            take = rem if rem < avail else avail
            paid += (total * (off + take) + units - 1) // units - (total * off + units - 1) // units
            rem -= take
            if take == avail:
                li += 1
                off = 0
            else:
                off += take
        if rem:
            break
        taken += need
        cand = (paid + bundles * price, taken, paid, bundles * pack)
        if cand < best:
            best = cand
        if li >= n_lvls:
            break
        need = pack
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


_UNSET = object()


def _hist_vol(history):
    if len(history) < 3:
        return None
    ps = [p for _, p in history if p > 0]
    if len(ps) < 3:
        return None
    med = median(ps)
    return round((max(ps) - min(ps)) / med, 3) if med > 0 else None


def _ref_median(item):
    """Robust lower-end anchor from prior weighted medians (resistant to 1c typos
    and to consecutive same-day reset snapshots)."""
    ms = sorted(m for m in (item.get('histMeds') or ()) if m > 0)
    if not ms:
        return None
    return ms[0] if len(ms) <= 3 else ms[len(ms) // 4]


def _quality_mult(p, item):
    if p['vendor']:
        mult = 1.15
        if p['perSlot'] < 100:
            # Penalize tedious <1s/bag-slot vendor clicking.
            mult *= max(0.05, p['perSlot'] / 100)
        return mult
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
    if p.get('thinBook') and grade not in ('S', 'A') and lots < 30:
        mult *= 0.60
    if p.get('spike'):
        mult *= 0.25
    if p.get('extremeSpread'):
        mult *= 0.25
    if p.get('lowLots'):
        mult *= 0.45
    return mult


def _score(p, item, cfg=None):
    """Transparent risk-, capital-, and time-efficiency-adjusted score.
    When hourlyGold > 0, ranks by economic (time-cost-deducted) stressed profit
    scaled by both capital and active execution time; when hourlyGold == 0,
    falls back to pure capital efficiency."""
    use_time = (cfg.get('hourlyGold', DEFAULTS['hourlyGold']) if cfg is not None else DEFAULTS['hourlyGold']) > 0
    if use_time:
        ep = p.get('econProfit', p['profit'])
        es = p.get('econStress', p['stress'])
        base = es if es > 0 else ep
        t_factor = max(float(p.get('timeSec', 0.0)), 20.0) / 60.0
        eff = base / sqrt((p['cost'] + 10000) * t_factor)
    else:
        base = p['stress'] if p['stress'] > 0 else p['profit']
        eff = base / sqrt(p['cost'] + 10000)
    if base <= 0:
        return round(eff, 2)
    return round(eff * _quality_mult(p, item), 2)


def _calc_gph(profit, time_sec, cd=0):
    """Hourly gold rate constrained by cooldown period when cd > 0.
    Returns (gph, active_gph) where active_gph is set only for cooldown recipes."""
    active_gph = round(profit * 3600 / time_sec) if time_sec > 0 else None
    if cd and cd > 0:
        eff_sec = max(float(time_sec or 0.0), float(cd))
        gph = round(profit * 3600 / eff_sec) if eff_sec > 0 else None
        return gph, active_gph
    return active_gph, None


def position(kind, item, qty, cost, target, cfg, vendor=False, vol=_UNSET,
             time_sec=None, time_detail=None, **extra):
    sell = sell_price(item['id'], item.get('sell'))
    net, stressed = proceeds(target, qty, cfg, vendor, sell)
    after_fee = (1 - cfg['fee'] / 100) if not vendor else 1
    relists = cfg.get('relists', 0) if not vendor else 0
    deposit1 = 0 if vendor else deposit_cost(sell, qty, cfg)
    extra_fee = 0 if vendor else (cfg['reserve'] * qty + deposit1 * relists)
    be = ceil((cost + extra_fee) / (qty * after_fee) - 1e-9)
    profit = net - cost
    stress = stressed - cost
    if time_sec is None or time_detail is None:
        time_sec, time_detail = estimate_time(kind, item, qty, cfg, vendor)
    t_cost = time_cost_copper(time_sec, cfg)
    econ_profit = profit - t_cost
    econ_stress = stress - t_cost
    econ_be = ceil((cost + extra_fee + t_cost) / (qty * after_fee) - 1e-9)
    gph, active_gph = _calc_gph(profit, time_sec, extra.get('cd') or 0)
    hist = item.get('history', [])
    if vol is _UNSET:
        vol = _hist_vol(hist)
    slots = ceil(qty / max(1, item.get('maxStack', 1)))
    per_slot = round(profit / slots)
    dep_warn = bool(not vendor and deposit1 > 0 and profit > 0 and profit <= deposit1)
    spike = None
    extreme = False
    thin = False
    if not vendor:
        ref_m = _ref_median(item)
        if ref_m and target > ref_m * 3:
            spike = round(target / ref_m, 1)
        if kind == 'craft' and not extra.get('cd') and qty > 0 and target > (cost / qty) * 10:
            extreme = True
        if len(item.get('levels', ())) == 1:
            thin = True
    if vendor:
        risk = '核价' if item.get('sellSource') == 'wowdb' else '回收'
    else:
        risk = (
            '高' if (stressed <= cost or item.get('lots', 0) < 20 or target > item.get('low', 0) * 1.5
                     or extra.get('isGear') or extra.get('sellIntermediate') or dep_warn
                     or spike or extreme or (vol is not None and vol > 0.4)) else
            '中' if (len(hist) < 3 or item.get('lots', 0) < 60 or thin or (vol is not None and vol > 0.2)) else
            '较低'
        )
    if not vendor and sell > 0:
        extra.setdefault('floor', sell * qty - cost)
        extra.setdefault('floorSource', item.get('sellSource', '未知'))
    p = dict(
        kind=kind, id=item['id'], qty=qty, cost=cost, target=target, profit=profit,
        stress=stress, roi=round(profit * 100 / cost, 2), risk=risk, be=be,
        vendor=vendor, fees=target * qty - net, slots=slots, perSlot=per_slot,
        deposit1=deposit1, depositWarn=dep_warn,
        timeSec=time_sec, timeDetail=time_detail, timeCost=t_cost,
        econProfit=econ_profit, econStress=econ_stress, econBe=econ_be,
        **({'gph': gph} if gph is not None else {}),
        **({'activeGph': active_gph} if active_gph is not None else {}),
        **extra,
    )
    if vol is not None:
        p['histVol'] = vol
    if spike is not None:
        p['spike'] = spike
    if extreme:
        p['extremeSpread'] = True
    if thin:
        p['thinBook'] = True
    p['score'] = _score(p, item, cfg)
    return p


def homogeneous(r):
    return (r['cls'] not in (2, 4, 12, -1) and len(r['variants']) <= 1 and r['low'] >= 1
            and not r['name'].startswith('物品 #'))


RANDOM_SUFFIX_GEAR = frozenset({
    3474,   # 铜质宝石手套
    8210, 8211, 8212, 8213, 8214, 8215,  # 蛮皮系列
    10504,  # 绿色透镜
    280306, 280307, 280308,  # 无固定属性随机词缀腰带
})


def fixed_gear(r, catalog):
    """Fixed-stat weapons/armor with no observed random-suffix divergence.
    When an AH replicate scan omits item links (`variants == []`), known non-random
    catalog items remain eligible and are flagged `partialCache` by craft_plan."""
    if r['cls'] not in (2, 4) or r['low'] < 1 or r['name'].startswith('物品 #'):
        return False
    if r['id'] in RANDOM_SUFFIX_GEAR or r.get('randomSuffix'):
        return False
    variants = r.get('variants') or []
    ref_name = catalog.get(r['id'], {}).get('name')
    if len(variants) == 0:
        return bool(ref_name)
    if len(variants) != 1:
        return False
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
    target = sell_price(r['id'], r['sell'])
    if not target:
        return None
    init_offset = offset
    rate = float(cfg.get('hourlyGold', DEFAULTS['hourlyGold']))
    rate_cps = rate * 10000 / 3600
    buy_sec = float(cfg.get('buySec', DEFAULTS['buySec']))
    post_sec = float(cfg.get('postSec', DEFAULTS['postSec']))
    ms = max(1, int(r.get('maxStack', 1) or 1))
    bag_units = VENDOR_BAG_CAP * ms
    cost = qty = 0
    max_u = 0
    best = None

    def _eval(q, c, mu):
        if q and target * q > c:
            ts, td = estimate_time('vendor', r, q, cfg, True, offset=init_offset)
            return position('vendor', r, q, c, target, cfg, True, maxUnit=mu, time_sec=ts, time_detail=td)
        return None

    for unit, units, lots, total in r['levels']:
        if unit >= target:
            break
        if offset >= units:
            offset -= units
            continue
        if rate > 0 and best is not None:
            eff_lots = max(int(lots or 1), ceil(units / ms))
            dt_u = (eff_lots / units) * (0.25 * buy_sec) + (1.0 / ms) * (0.5 * post_sec)
            if (target - unit) <= dt_u * rate_cps:
                break
        avail = units - offset
        rem = budget - cost
        base_paid = (total * offset + units - 1) // units
        # Exact upper bound on `n` units fitting within `rem` copper.
        n = min(avail, ((rem + base_paid) * units) // total - offset)
        while n > 0 and (total * (offset + n) + units - 1) // units - base_paid > rem:
            n -= 1
        if not n:
            break
        if rate > 0:
            # Also check stopping right before a 48-slot vendor bag-trip boundary inside this level.
            cap_q = ((qty // bag_units) + 1) * bag_units
            while qty < cap_q < qty + n:
                sub_n = cap_q - qty
                sub_c = cost + (total * (offset + sub_n) + units - 1) // units - base_paid
                cand = _eval(cap_q, sub_c, unit)
                if cand and (not best or rank(cand) > rank(best)):
                    best = cand
                cap_q += bag_units
        cost += (total * (offset + n) + units - 1) // units - base_paid
        qty += n
        max_u = unit
        offset = 0
        if rate > 0:
            cand = _eval(qty, cost, max_u)
            if cand and (not best or rank(cand) > rank(best)):
                best = cand
        if n < avail:
            break
    if rate > 0:
        return best
    return _eval(qty, cost, max_u)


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
    sell = sell_price(r['id'], r['sell'])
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
        if sell and proceeds(ask, qty, cfg, False, sell)[0] <= sell * qty:
            continue
        extra = dict(nextPrice=nxt_unit, maxUnit=unit, **_wl_extra(r['id'], qty, watchlist))
        if craft_cap is not None and ask == craft_cap:
            extra['craftCap'] = craft_cap
        ts, td = estimate_time('flip', r, qty, cfg, False, offset=0)
        candidate = position('flip', r, qty, cost, ask, cfg, time_sec=ts, time_detail=td, **extra)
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
             used, npc_left, raw_ah, raw_npc, sub_steps, visiting, depth=0,
             catalog=None, cfg=None):
    """Acquire `need` units of `iid` using shared (used, npc_left) inventory without
    double-counting AH depth. Mutates dicts in place on success; returns (cash_cost, extra_craft_sec) or None."""
    avail_left = npc_left.get(iid, 0)
    if avail_left >= need:
        npc_left[iid] = avail_left - need
        return (0, 0.0)
    short = need - avail_left
    info = book.get(iid, {})
    if info.get('cls') in (2, 4) and len(info.get('variants', ())) > 1 and not by_out.get(iid):
        return None
    purchase = None
    if not (info.get('cls') in (2, 4) and len(info.get('variants', ())) > 1):
        purchase = buy(info.get('levels', ()), short, offers.get(iid), used.get(iid, 0))
    best_cash = purchase[0] if purchase is not None else None
    best_eff = best_cash
    best_sec = 0.0
    best_state = None
    use_time = bool(cfg and cfg.get('hourlyGold', DEFAULTS['hourlyGold']) > 0)
    op_base = float(cfg.get('opBaseSec', DEFAULTS['opBaseSec'])) if cfg else 0.0
    # Try subcrafting strictly when enabled, within depth limit, and lower bound can beat buy.
    if mode != 'none' and depth < MAX_SUB_DEPTH and iid not in visiting:
        bound = craft_bounds.get(iid) if craft_bounds is not None else 0
        if bound is not None and (best_eff is None or bound * short < best_eff):
            for rec in by_out.get(iid, ()):
                if mode == 'same' and rec['prof'] != prof:
                    continue
                if any(mi in visiting for mi, _ in rec['mats']):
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
                sub_sec = 0.0
                ok = True
                nxt_vis = visiting | {iid}
                for mi, mn in rec['mats']:
                    mc = _acquire(mi, mn * sub_runs, book, offers, by_out, craft_bounds,
                                  mode, prof, u2, l2, a2, n2, s2, nxt_vis, depth + 1,
                                  catalog=catalog, cfg=cfg)
                    if mc is None:
                        ok = False
                        break
                    sub_cost += mc[0]
                    sub_sec += mc[1]
                if not ok:
                    continue
                own_sec = sub_runs * recipe_cast_sec(rec, catalog) + 0.15 * op_base + (op_base if rec['prof'] != prof else 0.0)
                cand_sec = sub_sec + own_sec
                cand_eff = sub_cost + (time_cost_copper(cand_sec, cfg) if use_time else 0)
                if best_eff is None or cand_eff < best_eff or (cand_eff == best_eff and sub_cost < best_cash):
                    leftover = sub_runs * rec['yieldMin'] - short
                    if leftover:
                        l2[iid] = l2.get(iid, 0) + leftover
                    s2.append((rec['spell'], iid, rec['prof'], sub_runs, sub_runs * rec['yieldMin'], sub_cost))
                    best_cash = sub_cost
                    best_eff = cand_eff
                    best_sec = cand_sec
                    best_state = (u2, l2, a2, n2, s2)
    if best_cash is None:
        return None
    if best_state is not None:
        u2, l2, a2, n2, s2 = best_state
        used.clear(); used.update(u2)
        npc_left.clear(); npc_left.update(l2)
        raw_ah.clear(); raw_ah.update(a2)
        raw_npc.clear(); raw_npc.update(n2)
        sub_steps[:] = s2
        return (best_cash, best_sec)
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
    return (subtotal, 0.0)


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
        mu = ah_max_unit(info.get('levels', ()), ah_q, (init_used or {}).get(mi, 0)) if ah_q else 0
        mats.append(dict(id=mi, name=name, need=need, ah=ah_q, paid=paid, npc=npc_q, cost=sub,
                         **({'maxUnit': mu} if ah_q else {})))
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
        sub_res = _acquire(mi, need, book, offers, by_out, craft_bounds, mode, recipe['prof'],
                           used, npc_left, raw_ah, raw_npc, sub_steps, visiting, 0,
                           catalog=catalog, cfg=cfg)
        if sub_res is None:
            return None
        sub = sub_res[0]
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
                direct_ask = min(_undercut(info['low']), resale_cap(info))
                if direct_ask > 0:
                    direct_net = proceeds(direct_ask, need, cfg, False, sell_price(mi, info.get('sell')))[0]
                    if direct_net > opp_i:
                        opp_i = direct_net
            opp_total += opp_i
        else:
            d_ah = raw_ah.get(mi, 0) - prev_ah
            d_npc = raw_npc.get(mi, 0) - prev_npc
            d_paid = ah_cost(info.get('levels', ()), d_ah, prev_used_i) if d_ah else 0
            mu = ah_max_unit(info.get('levels', ()), d_ah, prev_used_i) if d_ah else 0
            mats.append(dict(id=mi, name=name, need=need, ah=d_ah, paid=d_paid, npc=d_npc, cost=sub,
                             **({'maxUnit': mu} if d_ah else {})))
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
            mu = ah_max_unit(book.get(iid, {}).get('levels', ()), aq, (init_used or {}).get(iid, 0)) if aq else 0
            raw_list.append(dict(id=iid, name=nm, need=aq + nq, ah=aq, paid=ap, npc=nq, cost=ap + np,
                                 **({'maxUnit': mu} if aq else {})))
    return total_cost, opp_total, direct_cost, mats, sub_list, raw_list, used, npc_left, raw_ah, raw_npc


def craft_economics(
    mats,
    output_id,
    yield_min,
    book,
    catalog,
    offers,
    *,
    prof='',
    spell=0,
    by_out=None,
    subcraft='same',
    fee=None,
):
    """Compute exact 1-run crafting material cost (AH/NPC + optional subcraft) and net profit.
    Shared by tooltips, encyclopedia item/spell details, and recipe views."""
    book = book or {}
    catalog = catalog or {}
    offers = offers or {}
    yield_n = max(1, int(yield_min or 1))
    fee_val = float(DEFAULTS['fee'] if fee is None else fee)
    mode = subcraft if (subcraft in SUBCRAFT_MODES and by_out) else 'none'
    oid = int(output_id or 0)
    clean_mats = [(int(mi), int(mn)) for mi, mn in (mats or ()) if int(mi) > 0 and int(mn) > 0]

    total_cost = None
    direct_cost = None
    sub_list = []
    mats_out = []
    known_cost = 0
    missing_mats = []

    if clean_mats:
        rec_stub = dict(spell=int(spell or 0), output=oid, mats=clean_mats, prof=str(prof or ''), yieldMin=yield_n, cd=0)
        elig_sub = (
            mode != 'none'
            and any(
                (mode == 'any' or sr['prof'] == rec_stub['prof'])
                and not any(rm == oid for rm, _ in sr['mats'])
                for mi, _ in clean_mats
                for sr in (by_out.get(mi, ()) if by_out else ())
            )
        )
        eff_mode = mode if elig_sub else 'none'
        eval_cfg = dict(DEFAULTS, fee=fee_val, subcraft=eff_mode, hourlyGold=0)
        costed = _cost_recipe(rec_stub, 1, book, catalog, offers, by_out or {}, None, eff_mode, eval_cfg)
        if costed is not None:
            total_cost, _, direct_cost, raw_m, sub_list, _, _, _, _, _ = costed
            known_cost = total_cost
            for m in raw_m:
                need = max(1, int(m['need']))
                mc = int(m['cost'])
                src = 'subcraft' if m.get('crafted') else ('npc' if m.get('ah', 0) == 0 else ('ah' if m.get('npc', 0) == 0 else 'mix'))
                mats_out.append(dict(
                    id=m['id'], name=m['name'], qty=need, cost=mc, unitCost=round(mc / need),
                    ah=m.get('ah', 0), npc=m.get('npc', 0), crafted=bool(m.get('crafted')),
                    via=m.get('via', ''), source=src, missing=False,
                ))
        else:
            # Partial per-reagent pricing when one or more reagents are unavailable on AH & NPC.
            for mi, mn in clean_mats:
                info = book.get(mi) or {}
                nm = info.get('name') or catalog.get(mi, {}).get('name', f'物品 #{mi}')
                pu = buy(info.get('levels', ()), mn, offers.get(mi))
                if pu is not None:
                    sub, ah_q, _, npc_q = pu
                    known_cost += sub
                    src = 'npc' if ah_q == 0 else ('ah' if npc_q == 0 else 'mix')
                    mats_out.append(dict(
                        id=mi, name=nm, qty=mn, cost=sub, unitCost=round(sub / mn),
                        ah=ah_q, npc=npc_q, crafted=False, via='', source=src, missing=False,
                    ))
                else:
                    missing_mats.append(dict(id=mi, name=nm, qty=mn))
                    mats_out.append(dict(
                        id=mi, name=nm, qty=mn, cost=None, unitCost=None,
                        ah=0, npc=0, crafted=False, via='', source='missing', missing=True,
                    ))

    sub_save = (direct_cost - total_cost) if (total_cost is not None and sub_list and direct_cost is not None and direct_cost > total_cost) else 0
    out_book = book.get(oid) if oid > 0 else None
    out_cat = catalog.get(oid, {}) if oid > 0 else {}
    bonding = int(out_cat.get('bonding') or 0)
    is_bop = bonding in (1, 4)
    ah_low = round(out_book['low']) if (out_book and out_book.get('levels') and not is_bop) else None
    ah_units = int(out_book.get('units') or 0) if out_book else 0
    ah_lots = int(out_book.get('lots') or 0) if out_book else 0
    sell_unit = sell_price(oid, (out_book or {}).get('sell'), out_cat.get('sell_price_copper')) if oid > 0 else 0

    keep = max(0.0, (100.0 - fee_val) / 100.0)
    ah_net = floor(ah_low * yield_n * keep + 1e-7) if ah_low else None
    vendor_rev = sell_unit * yield_n if sell_unit > 0 else 0

    ah_profit = (ah_net - total_cost) if (total_cost is not None and ah_net is not None) else None
    ah_roi = round(ah_profit * 100.0 / total_cost, 1) if (ah_profit is not None and total_cost and total_cost > 0) else None
    vendor_profit = (vendor_rev - total_cost) if (total_cost is not None and vendor_rev > 0) else None

    if oid <= 0:
        exit_kind, exit_label, revenue, profit, roi = 'service', '附魔/服务', None, None, None
    elif is_bop:
        if total_cost is not None and vendor_rev > total_cost:
            exit_kind, exit_label, revenue, profit = 'vendor', '卖店', vendor_rev, vendor_profit
            roi = round(profit * 100.0 / total_cost, 1) if total_cost > 0 else None
        else:
            exit_kind, exit_label, revenue, profit, roi = 'bop', '拾取绑定自用', None, None, None
    elif ah_net is not None and (vendor_rev == 0 or ah_net >= vendor_rev):
        exit_kind, exit_label, revenue, profit, roi = 'ah', 'AH税后', ah_net, ah_profit, ah_roi
    elif vendor_rev > 0:
        exit_kind, exit_label, revenue, profit = 'vendor', '卖店', vendor_rev, vendor_profit
        roi = round(profit * 100.0 / total_cost, 1) if (profit is not None and total_cost and total_cost > 0) else None
    else:
        exit_kind, exit_label, revenue, profit, roi = 'none', '暂无报价', None, None, None

    return dict(
        cost=total_cost,
        unitCost=round(total_cost / yield_n) if total_cost is not None else None,
        directCost=direct_cost if (sub_save > 0) else total_cost,
        subcraftSave=sub_save,
        subcrafts=sub_list,
        mats=mats_out,
        knownCost=known_cost,
        missingMats=missing_mats,
        costComplete=(total_cost is not None),
        yieldMin=yield_n,
        feePct=fee_val,
        isBop=is_bop,
        ahLow=ah_low,
        ahUnits=ah_units,
        ahLots=ah_lots,
        ahNet=ah_net,
        vendorRev=vendor_rev,
        ahProfit=ah_profit,
        ahRoi=ah_roi,
        vendorProfit=vendor_profit,
        exit=exit_kind,
        exitLabel=exit_label,
        revenue=revenue,
        profit=profit,
        unitProfit=round(profit / yield_n) if profit is not None else None,
        roi=roi,
    )


def _synth_item(iid, catalog):
    ref = catalog.get(iid, {})
    return dict(
        id=iid, name=ref.get('name', f'物品 #{iid}'), category='', sub='',
        quality=int(ref.get('quality', 1) or 1), icon=0,
        sell=sell_price(iid, ref.get('sell_price_copper')),
        noVendorValue=iid in no_vendor_ids(),
        sellSource='物品属性' if iid in no_vendor_ids() else ('wowdb' if ref else '未知'),
        cls=int(ref.get('class_id', -1) if ref.get('class_id') is not None else -1),
        maxStack=max(1, int(ref.get('max_stack') or 1)),
        lots=0, units=0, low=0, q1=0, median=0, q3=0,
        levels=[], variants=[], history=[], prior=None,
    )


def craft_plan(recipe, book, catalog, offers, cfg, budget,
               by_out=None, craft_bounds=None, watchlist=None, rec_map=None):
    oid = recipe['output']
    out = book.get(oid)
    on_ah = bool(out and out.get('levels'))
    if not out:
        out = _synth_item(oid, catalog)
    size = recipe['yieldMin']
    sell = sell_price(oid, out['sell'])
    bonding = catalog.get(oid, {}).get('bonding', 0)
    is_gear = out['cls'] in (2, 4)
    allow_gear = bool(cfg.get('craftGear', 0)) and is_gear and fixed_gear(out, catalog)
    min_lots = 1 if allow_gear else 8
    can_post = (on_ah and out['cls'] != 12 and bonding not in (1, 4)
                and out['lots'] >= min_lots and oid not in offers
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
    elig_subs = [
        r for mi, _ in recipe['mats'] for r in by_out.get(mi, ())
        if mode != 'none' and (mode == 'any' or r['prof'] == recipe['prof'])
        and not any(rm == oid for rm, _ in r['mats'])
    ]
    can_sub = bool(elig_subs)
    has_sub_lump = any(r['yieldMin'] > 1 for r in elig_subs)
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
            dep_lb = sell * size * cfg.get('deposit', DEFAULTS['deposit']) / 100 * cfg.get('relists', 0) if sell > 0 else 0
            ah_net_ub = ask * size * (100 - cfg['fee']) / 100 - cfg['reserve'] * size - dep_lb
            ah_viable = ah_net_ub > lb - 1e-9
    if not vendor_viable:
        if ah_viable:
            max_runs = min(max_runs, max(1, limit // size))
        else:
            # Keep a single run for on-AH losing-recipe inspection; skip off-AH losses entirely.
            if not on_ah:
                return None
            max_runs = 1
    out_vol = _hist_vol(out.get('history', ()))
    out_ms = max(1, int(out.get('maxStack', 1) or 1))
    cast_sec = recipe_cast_sec(recipe, catalog)
    cast_t_copper = cast_sec * max(0.0, float(cfg.get('hourlyGold', DEFAULTS['hourlyGold']))) * 10000 / 3600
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
        base_t, buy_t, craft_t = _craft_prep_time(recipe, count, mats, raw_list, sub_list, book, catalog, rec_map, cfg)
        slots = ceil(qty / out_ms)
        for target, vendor in ((sell, True), (ask, False)):
            if target <= 0 or (not vendor and qty > limit):
                continue
            extra = dict(spell=recipe['spell'], mats=mats, prof=recipe['prof'],
                         skill=recipe['skill'], cd=cd, cdGroup=cd_group,
                         runs=count, yieldMin=size, castSec=cast_sec, castEstimated=recipe.get('castSec') is None)
            if recipe.get('convert'):
                extra['convert'] = recipe['convert']
            if not vendor:
                extra.update(_wl_extra(oid, qty, watchlist))
                if is_gear:
                    extra['isGear'] = True
                    if partial_cache:
                        extra['partialCache'] = True
                    if out['lots'] < 8:
                        extra['lowLots'] = True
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
            t_sec, t_det = _pack_time(base_t, buy_t, craft_t, _sell_time(slots, vendor, cfg))
            plan = position('craft', out, qty, cost, target, cfg, vendor, vol=out_vol,
                            time_sec=t_sec, time_detail=t_det, **extra)
            if cd and cd > 0:
                plan['cdDaily'] = round(plan['profit'] * 86400 / cd)
            if not best or rank(plan) > rank(best):
                best = plan
        # Marginal cost is non-decreasing when no whole-pack NPC bundle or subcraft leftover exists;
        # once neither exit beats its own per-run crafting time cost, stop scaling.
        if count >= 2 and not has_pack and not sub_list and not has_sub_lump:
            v_grow = vendor_viable and v_prof is not None and prev_v is not None and (v_prof - prev_v) > cast_t_copper
            a_grow = a_prof is not None and prev_a is not None and (a_prof - prev_a) > cast_t_copper
            if not v_grow and not a_grow:
                break
        elif count >= 20 and vendor_viable and a_prof is None and v_prof is not None and prev_v is not None and v_prof < prev_v and v_prof <= 0:
            break
        prev_v, prev_a = v_prof, a_prof
    if not on_ah and (not best or best['profit'] <= 0):
        return None
    return best


def _tier(p):
    econ_p = p.get('econProfit', p['profit'])
    econ_s = p.get('econStress', p['stress'])
    if p['profit'] <= 0 or econ_p <= 0:
        return 0
    unverified = bool(p.get('vendor') and p.get('risk') == '核价')
    good = (econ_s > 0 and not p.get('sellIntermediate') and p.get('cdBest', True) is not False
            and not p.get('spike') and not p.get('extremeSpread') and not p.get('lowLots'))
    if not unverified and good:
        return 3
    if unverified:
        return 2
    return 1


def rank(p):
    # Priority: verified stress-positive > unverified wowdb vendor > verified thin/suboptimal > losing;
    # within tier, rank by risk-, capital-, and time-efficiency-adjusted score.
    ep = p.get('econProfit', p['profit'])
    es = p.get('econStress', p['stress'])
    return (_tier(p), p.get('score', es if es > 0 else ep), ep, p['profit'], p['roi'])


def analyze(book, catalog, recipes, offers, cfg, watchlist=None):
    budget = round(cfg['budget'] * 10000)
    plans = []
    # Lower-bound non-cooldown craft cost across ALL professions caps flip ceilings.
    all_craft_u = craft_unit_costs(recipes, book, offers, prof=None)
    for iid, r in book.items():
        # All classes and variants share the same itemID-level vendor restrictions.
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
    rec_map = {r['spell']: r for r in recipes}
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
                          by_out=by_out, craft_bounds=bounds, watchlist=watchlist, rec_map=rec_map)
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
                p['score'] = _score(p, book.get(p['id']) or _synth_item(p['id'], catalog), cfg)
    return sorted(plans, key=rank, reverse=True)


def portfolio(plans, book, recipes, offers, cfg, catalog=None, prof='', include_gear=True):
    """Build a non-conflicting, single-budget execution plan sharing AH depth,
    NPC bundle leftovers, cooldown groups, and deduplicated shopping/setup time."""
    catalog = catalog or {}
    budget = round(cfg['budget'] * 10000)
    rem = budget
    friction = min(5000, max(100, budget // 200))
    min_prof = min(2000, max(100, budget // 1000)) if budget >= 1000 else 1
    op_base = float(cfg.get('opBaseSec', DEFAULTS['opBaseSec']))
    buy_sec = float(cfg.get('buySec', DEFAULTS['buySec']))
    rec_by_spell = {r['spell']: r for r in recipes}
    mode = cfg.get('subcraft', 'none')
    by_out = _index_subcrafts(recipes) if mode != 'none' else {}
    all_bounds = craft_unit_costs(recipes, book, offers, prof=None) if mode != 'none' else {}
    bounds_cache = {None: all_bounds}
    sub_meta = {}

    used_ah = {}
    npc_left = {}
    used_cd = set()
    used_out = defaultdict(int)
    used_flip = set()
    shop_ah = defaultdict(int)
    shop_npc = defaultdict(int)
    ver_item = defaultdict(int)
    ver_npc = defaultdict(int)
    ver_left = defaultdict(int)
    ver_out = defaultdict(int)
    ver_cd = defaultdict(int)
    gen = 0

    cands = [
        p for p in plans
        if _tier(p) >= 3
        and (not p['vendor'] or p['id'] not in no_vendor_ids())
        and (not prof or p['kind'] != 'craft' or p['prof'] == prof)
        and (include_gear or not p.get('isGear'))
    ]
    craft_state = {}

    def _cd_key(p):
        if p.get('cdGroup'):
            return (p['prof'], p['cdGroup'])
        if p.get('cd') or p.get('cd') is None:
            return ('spell', p['spell'])
        return None

    def _sub_flags(rec):
        sp = rec['spell']
        cached = sub_meta.get(sp)
        if cached is not None:
            return cached
        oid = rec['output']
        has_pack = any(offers.get(mi, (1, 0))[0] > 1 for mi, _ in rec['mats'])
        elig = [
            r for mi, _ in rec['mats'] for r in by_out.get(mi, ())
            if mode != 'none' and (mode == 'any' or r['prof'] == rec['prof'])
            and not any(rm == oid for rm, _ in r['mats'])
        ]
        val = (bool(elig), has_pack, any(r['yieldMin'] > 1 for r in elig))
        sub_meta[sp] = val
        return val

    def _delta_buy_time(r_ah, r_npc):
        bt = 0.0
        for iid, aq in r_ah.items():
            if aq <= 0:
                continue
            info = book.get(iid) or {}
            ms = max(1, int(info.get('maxStack') or catalog.get(iid, {}).get('max_stack') or 1))
            prev = used_ah.get(iid, 0)
            lots = ah_lots(info.get('levels', ()), aq, prev, ms)
            if prev == 0:
                bt += buy_sec + max(0, lots - 1) * (0.25 * buy_sec)
            else:
                bt += lots * (0.25 * buy_sec)
        for iid, nq in r_npc.items():
            if nq <= 0:
                continue
            info = book.get(iid) or {}
            ms = max(1, int(info.get('maxStack') or catalog.get(iid, {}).get('max_stack') or 1))
            prev_n = shop_npc.get(iid, 0)
            prev_st = ceil(prev_n / ms) if prev_n else 0
            new_st = ceil((prev_n + nq) / ms)
            if prev_n == 0:
                bt += 0.5 * buy_sec + new_st * (0.0625 * buy_sec)
            else:
                bt += (new_st - prev_st) * (0.0625 * buy_sec)
        return bt

    def _craft_step_time(st, rec, step, prev_qty, new_qty, sub_list, r_ah, r_npc, vendor, out):
        dt_base = 0.0 if st else op_base
        dt_craft = step * recipe_cast_sec(rec, catalog)
        if sub_list:
            known_subs = st['subs'] if st else ()
            known_profs = st['profs'] if st else {rec['prof']}
            new_subs = set()
            new_profs = set()
            for s in sub_list:
                srec = rec_by_spell.get(s['spell'])
                dt_craft += s['runs'] * (recipe_cast_sec(srec, catalog) if srec else 2.5)
                sk = (s['spell'], s['id'], s['name'], s['prof'])
                if sk not in known_subs:
                    new_subs.add(sk)
                if s['prof'] not in known_profs:
                    new_profs.add(s['prof'])
            dt_base += len(new_subs) * (0.15 * op_base) + len(new_profs) * op_base
        dt_buy = _delta_buy_time(r_ah, r_npc)
        ms = max(1, int(out.get('maxStack', 1) or 1))
        prev_slots = ceil(prev_qty / ms) if prev_qty else 0
        new_slots = ceil(new_qty / ms)
        dt_sell = _delta_sell_time(prev_slots, new_slots, vendor, cfg)
        return dt_base, dt_buy, dt_craft, dt_sell

    def _extract_raw(mats_c, u2, l2, r_ah, r_npc):
        if u2 is not None:
            return u2, l2, r_ah, r_npc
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
        return u2, l2, r_ah, r_npc

    def eval_craft(p):
        sp = p['spell']
        cd_key = _cd_key(p)
        st = craft_state.get(sp)
        if (not st and cd_key and cd_key in used_cd) or p['id'] in used_flip:
            return None
        rec = rec_by_spell.get(sp)
        if not rec:
            return None
        out = book.get(p['id']) or _synth_item(p['id'], catalog)
        sell = sell_price(p['id'], out['sell'])
        cur_runs = st['runs'] if st else 0
        if not p['vendor']:
            share_cap = max(rec['yieldMin'], floor(out['units'] * cfg['share'] / 100))
            max_add = min(p['runs'] - cur_runs, (share_cap - used_out[p['id']]) // rec['yieldMin'])
        else:
            max_add = p['runs'] - cur_runs
        if max_add <= 0:
            return None
        can_sub, has_pack, has_sub_lump = _sub_flags(rec)
        mode_i = mode if can_sub else 'none'
        if mode_i == 'same':
            pr = rec['prof']
            if pr not in bounds_cache:
                bounds_cache[pr] = craft_unit_costs(recipes, book, offers, prof=pr)
            bounds = bounds_cache[pr]
        else:
            bounds = all_bounds
        prev_qty = st['qty'] if st else 0
        prev_net, prev_str = (st['net'], st['net_str']) if st else (0, 0)
        if not st and max_add > 1:
            steps = list(range(1, min(max_add, 6 if has_pack else 2) + 1))
            s = steps[-1] * 2
            while s < max_add:
                steps.append(s)
                s *= 2
            if steps[-1] != max_add:
                steps.append(max_add)
        elif has_pack and max_add > 1:
            steps = list(range(1, min(max_add, 8) + 1))
        elif has_sub_lump and max_add > 1:
            steps = [1, 2]
        else:
            steps = [1]

        def _build_craft_cand(step, costed):
            dc, opp, _, mats_c, sub_list, _, u2, l2, r_ah, r_npc = costed
            dq = step * rec['yieldMin']
            new_qty = prev_qty + dq
            net, net_str = proceeds(p['target'], new_qty, cfg, p['vendor'], sell)
            dnet = net - prev_net
            dp = dnet - dc
            ds = (net_str - prev_str) - dc
            if dp <= 0 or ds <= 0 or dnet < opp:
                return None
            u2, l2, r_ah, r_npc = _extract_raw(mats_c, u2, l2, r_ah, r_npc)
            dt_parts = _craft_step_time(st, rec, step, prev_qty, new_qty, sub_list, r_ah, r_npc, p['vendor'], out)
            d_tcost = time_cost_copper(sum(dt_parts), cfg)
            d_econ = dp - d_tcost
            d_econ_s = ds - d_tcost
            if d_econ <= 0 or d_econ_s <= 0:
                return None
            if not st and d_econ < min_prof:
                return None
            du = frozenset(r_ah) | {k for k in u2 if u2.get(k, 0) != used_ah.get(k, 0)}
            dl = {k: l2.get(k, 0) - npc_left.get(k, 0)
                  for k in set(l2) | set(npc_left) if l2.get(k, 0) != npc_left.get(k, 0)}
            touched = {mc['id'] for mc in mats_c} | set(r_ah) | set(r_npc) | {s['id'] for s in sub_list}
            left_deps = frozenset(dl) | (touched & npc_left.keys())
            npc_deps = frozenset(r_npc)
            mult = _quality_mult({**p, 'qty': new_qty}, out)
            dens = (d_econ_s * mult) / (dc + d_tcost + (0 if st else friction))
            return (dens, 'craft', p, step, dq, dc, net, net_str, sub_list,
                    r_ah, r_npc, du, dl, left_deps, cd_key, out, dt_parts, npc_deps)

        best = None
        for step in steps:
            costed = _cost_recipe(rec, step, book, catalog, offers, by_out, bounds, mode_i, cfg,
                                  init_used=used_ah, init_left=npc_left)
            if costed is None or costed[0] <= 0 or costed[0] > rem:
                break
            cand = _build_craft_cand(step, costed)
            if cand and (not best or cand[0] > best[0]):
                best = cand
        # If a multi-run initial jump landed past peak economic stressed profit (negative marginal run),
        # shrink back to the exact marginal peak before committing.
        if best and not st and best[3] > 2 and not has_pack and not has_sub_lump:
            def _ds_at(k):
                ck = _cost_recipe(rec, k, book, catalog, offers, by_out, bounds, mode_i, cfg,
                                  init_used=used_ah, init_left=npc_left)
                if ck is None or ck[0] <= 0 or ck[0] > rem:
                    return None
                dc_, opp_, _, mats_c_, sub_list_, _, u2_, l2_, r_ah_, r_npc_ = ck
                _, _, r_ah_, r_npc_ = _extract_raw(mats_c_, u2_, l2_, r_ah_, r_npc_)
                nq_ = prev_qty + k * rec['yieldMin']
                nk, sk = proceeds(p['target'], nq_, cfg, p['vendor'], sell)
                dt_c = time_cost_copper(sum(_craft_step_time(st, rec, k, prev_qty, nq_, sub_list_, r_ah_, r_npc_, p['vendor'], out)), cfg)
                return (sk - prev_str) - dc_ - dt_c, (nk - prev_net) - dc_ - dt_c, nk - prev_net >= opp_
            cur_s = best[3]
            prev_info = _ds_at(cur_s - 1)
            cur_dt_c = time_cost_copper(sum(best[16]), cfg)
            cur_ds = (best[7] - prev_str) - best[5] - cur_dt_c
            if prev_info is not None and (prev_info[0] >= cur_ds):
                lo_s, hi_s = 1, cur_s - 1
                while lo_s < hi_s:
                    mid_s = (lo_s + hi_s + 1) // 2
                    a = _ds_at(mid_s - 1)
                    b = _ds_at(mid_s)
                    if a is not None and b is not None and b[0] > a[0] and b[1] > a[1] and b[2]:
                        lo_s = mid_s
                    else:
                        hi_s = mid_s - 1
                costed = _cost_recipe(rec, lo_s, book, catalog, offers, by_out, bounds, mode_i, cfg,
                                      init_used=used_ah, init_left=npc_left)
                if costed is not None and 0 < costed[0] <= rem:
                    shrunk = _build_craft_cand(lo_s, costed)
                    if shrunk:
                        best = shrunk
        return best

    def eval_idx(idx):
        p = cands[idx]
        kind = p['kind']
        if kind == 'craft':
            return eval_craft(p)
        if kind == 'vendor':
            r = book.get(p['id'])
            if not r:
                return None
            v = vendor_trade(r, rem, cfg, offset=used_ah.get(p['id'], 0))
            if not v or v['perSlot'] < 100:
                return None
            dt_buy = _delta_buy_time({p['id']: v['qty']}, {})
            dt_sell = _sell_time(v['slots'], True, cfg)
            vt_sec, vt_det = _pack_time(op_base, dt_buy, 0.0, dt_sell)
            vt_cost = time_cost_copper(vt_sec, cfg)
            v_econ = v['profit'] - vt_cost
            v_econ_s = v['stress'] - vt_cost
            if v_econ <= 0 or v_econ_s <= 0 or v_econ < min_prof:
                return None
            dens = (v_econ_s * _quality_mult(v, r)) / (v['cost'] + vt_cost + friction)
            return (dens, 'vendor', p, v, r, vt_sec, vt_det, vt_cost)
        if used_ah.get(p['id'], 0) > 0 or p['id'] in used_out or p['cost'] > rem:
            return None
        r = book.get(p['id'])
        if not r:
            return None
        f_econ = p.get('econProfit', p['profit'])
        f_econ_s = p.get('econStress', p['stress'])
        f_tcost = p.get('timeCost', 0)
        if f_econ <= 0 or f_econ_s <= 0 or f_econ < min_prof:
            return None
        dens = (f_econ_s * _quality_mult(p, r)) / (p['cost'] + f_tcost + friction)
        return (dens, 'flip', p, r)

    def is_fresh(q, qgen):
        kind = q[1]
        if kind == 'craft':
            p, dc, du, left_deps, cd_key, npc_deps = q[2], q[5], q[11], q[13], q[14], q[17]
            if dc > rem or p['id'] in used_flip:
                return False
            if cd_key and ver_cd[cd_key] > qgen:
                return False
            if not p['vendor'] and ver_out[p['id']] > qgen:
                return False
            return (all(ver_item[k] <= qgen for k in du)
                    and all(ver_left[k] <= qgen for k in left_deps)
                    and all(ver_npc[k] <= qgen for k in npc_deps))
        if kind == 'vendor':
            p, v = q[2], q[3]
            return v['cost'] <= rem and ver_item[p['id']] <= qgen
        p = q[2]
        return p['cost'] <= rem and ver_item[p['id']] <= qgen and ver_out[p['id']] <= qgen

    heap = []
    for idx in range(len(cands)):
        q = eval_idx(idx)
        if q is not None:
            heapq.heappush(heap, (-q[0], idx, gen, q))

    order = []
    other_actions = []
    while heap and rem > 0:
        _, idx, qgen, q = heapq.heappop(heap)
        if qgen != gen and not is_fresh(q, qgen):
            nq = eval_idx(idx)
            if nq is not None:
                heapq.heappush(heap, (-nq[0], idx, gen, nq))
            continue
        gen += 1
        kind = q[1]
        if kind == 'craft':
            (_, _, p, step, dq, dc, net, net_str, sub_list,
             r_ah, r_npc, _, dl, _, cd_key, out, dt_parts, _) = q
            for iid, aq in r_ah.items():
                used_ah[iid] = used_ah.get(iid, 0) + aq
                shop_ah[iid] += aq
                ver_item[iid] = gen
            for iid, nq_ in r_npc.items():
                shop_npc[iid] += nq_
                ver_npc[iid] = gen
            for iid, dval in dl.items():
                nv = npc_left.get(iid, 0) + dval
                if nv:
                    npc_left[iid] = nv
                else:
                    npc_left.pop(iid, None)
                ver_left[iid] = gen
            if cd_key:
                used_cd.add(cd_key)
                ver_cd[cd_key] = gen
            if not p['vendor']:
                used_out[p['id']] += dq
                ver_out[p['id']] = gen
            rem -= dc
            sp = p['spell']
            st = craft_state.get(sp)
            if not st:
                st = dict(p=p, name=out['name'], runs=0, qty=0, cost=0, net=0, net_str=0,
                          maxStack=max(1, int(out.get('maxStack', 1) or 1)),
                          t_base=0.0, t_buy=0.0, t_craft=0.0, t_sell=0.0,
                          profs={p['prof']}, subs=defaultdict(lambda: [0, 0, 0]))
                craft_state[sp] = st
                order.append(('craft', sp))
            st['runs'] += step
            st['qty'] += dq
            st['cost'] += dc
            st['net'] = net
            st['net_str'] = net_str
            st['t_base'] += dt_parts[0]
            st['t_buy'] += dt_parts[1]
            st['t_craft'] += dt_parts[2]
            st['t_sell'] += dt_parts[3]
            for s in sub_list:
                acc = st['subs'][(s['spell'], s['id'], s['name'], s['prof'])]
                acc[0] += s['runs']
                acc[1] += s['qty']
                acc[2] += s['cost']
                st['profs'].add(s['prof'])
            nq = eval_idx(idx)
            if nq is not None:
                heapq.heappush(heap, (-nq[0], idx, gen, nq))
        elif kind == 'vendor':
            _, _, p, v, r, vt_sec, vt_det, vt_cost = q
            used_ah[p['id']] = used_ah.get(p['id'], 0) + v['qty']
            shop_ah[p['id']] += v['qty']
            ver_item[p['id']] = gen
            rem -= v['cost']
            gph = round(v['profit'] * 3600 / vt_sec) if vt_sec > 0 else None
            other_actions.append(dict(
                kind='vendor', id=p['id'], name=r['name'], qty=v['qty'], slots=v['slots'],
                vendor=True, cost=v['cost'], target=v['target'],
                profit=v['profit'], stress=v['stress'], roi=v['roi'],
                timeSec=vt_sec, timeDetail=vt_det, timeCost=vt_cost,
                econProfit=v['profit'] - vt_cost, econStress=v['stress'] - vt_cost,
                **({'gph': gph} if gph is not None else {}),
            ))
            order.append(('other', len(other_actions) - 1))
        else:
            _, _, p, r = q
            used_ah[p['id']] = p['qty']
            used_flip.add(p['id'])
            used_out[p['id']] += p['qty']
            shop_ah[p['id']] += p['qty']
            ver_item[p['id']] = gen
            ver_out[p['id']] = gen
            rem -= p['cost']
            ft_sec = p.get('timeSec', 0.0)
            ft_det = p.get('timeDetail', dict(base=0.0, buy=0.0, craft=0.0, sell=0.0))
            ft_cost = p.get('timeCost', 0)
            gph = round(p['profit'] * 3600 / ft_sec) if ft_sec > 0 else None
            other_actions.append(dict(
                kind='flip', id=p['id'], name=r['name'], qty=p['qty'], slots=p.get('slots', 1),
                vendor=False, cost=p['cost'], target=p['target'],
                profit=p['profit'], stress=p['stress'], roi=p['roi'],
                grade=p.get('grade'),
                timeSec=ft_sec, timeDetail=ft_det, timeCost=ft_cost,
                econProfit=p['profit'] - ft_cost, econStress=p['stress'] - ft_cost,
                **({'gph': gph} if gph is not None else {}),
            ))
            order.append(('other', len(other_actions) - 1))

    actions = []
    for kind, ref in order:
        if kind == 'other':
            actions.append(other_actions[ref])
            continue
        st = craft_state[ref]
        p = st['p']
        prof_c = st['net'] - st['cost']
        stress_c = st['net_str'] - st['cost']
        t_sec, t_det = _pack_time(st['t_base'], st['t_buy'], st['t_craft'], st['t_sell'])
        t_cost = time_cost_copper(t_sec, cfg)
        gph, active_gph = _calc_gph(prof_c, t_sec, p.get('cd') or 0)
        sub_list = [
            dict(spell=sp, id=iid, name=nm, prof=pr, runs=rn, qty=q, cost=c,
                 **craft_timing(rec_by_spell.get(sp), catalog))
            for (sp, iid, nm, pr), (rn, q, c) in st['subs'].items()
        ]
        actions.append(dict(
            kind='craft', id=p['id'], spell=p['spell'], name=st['name'],
            **craft_timing(rec_by_spell.get(p['spell']), catalog),
            prof=p['prof'], skill=p['skill'], runs=st['runs'], qty=st['qty'],
            slots=ceil(st['qty'] / st['maxStack']),
            vendor=p['vendor'], cost=st['cost'], target=p['target'],
            profit=prof_c, stress=stress_c, roi=round(prof_c * 100 / st['cost'], 2),
            cd=p['cd'], cdGroup=p.get('cdGroup', ''), isGear=bool(p.get('isGear')),
            grade=p.get('grade'), subcrafts=sub_list,
            timeSec=t_sec, timeDetail=t_det, timeCost=t_cost,
            econProfit=prof_c - t_cost, econStress=stress_c - t_cost,
            **({'gph': gph} if gph is not None else {}),
            **({'activeGph': active_gph} if active_gph is not None else {}),
            **({'convert': p['convert']} if p.get('convert') else {}),
        ))
    skipped = len(cands) - len(actions)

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
    total_tdet = {k: round(sum(a['timeDetail'][k] for a in actions), 1) for k in ('base', 'buy', 'craft', 'sell')}
    total_tsec = round(sum(total_tdet.values()), 1)
    total_tcost = sum(a['timeCost'] for a in actions)
    total_gph = round(total_profit * 3600 / total_tsec) if total_tsec > 0 else None
    return dict(
        budget=budget, cost=total_cost, remaining=budget - total_cost,
        profit=total_profit, stress=total_stress,
        roi=round(total_profit * 100 / total_cost, 2) if total_cost else 0,
        timeSec=total_tsec, timeDetail=total_tdet, timeCost=total_tcost,
        econProfit=total_profit - total_tcost, econStress=total_stress - total_tcost,
        **({'gph': total_gph} if total_gph is not None else {}),
        actions=actions, shopping=shopping, skippedConflicts=skipped,
    )
