"""Compare compatible GearInsight enchants for a character's equipped items."""
from __future__ import annotations

import re

import engine


# The client uses the same enchant ID for several ranks/slots with identical
# effects. Spell IDs identify the actual application and its recipe.
_STATS = {
    '力量': 'str', '敏捷': 'agi', '耐力': 'sta', '智力': 'int', '精神': 'spi',
    '生命值': 'hp', '防御': 'def', '护甲': 'armor', '攻击强度': 'ap',
    '治疗法术': 'heal', '伤害法术': 'spdmg', '法术强度': 'sp',
    '治疗和法术伤害': 'sp', '急速': 'haste', '攻击速度': 'haste',
    '神圣伤害': 'sd_holy', '自然伤害': 'sd_nature', '奥术伤害': 'sd_arcane',
    '格档': 'block', '格挡': 'block', '爆击': 'crit',
}


def _points(effect, weights):
    """Only score static effects supported by the existing spec gear weights."""
    total = 0.0
    for part in re.split('[，,]', effect):
        match = re.search(r'\+(\d+)', part)
        if not match:
            continue
        label = re.sub(r'\+\d+%?', '', part).strip()
        amount = int(match[1])
        if label == '所有属性':
            total += amount * sum(weights.get(k, 0) for k in ('str', 'agi', 'sta', 'int', 'spi'))
        elif label in _STATS:
            total += amount * weights.get(_STATS[label], 0)
    return round(total, 3)


def _fits(slot, item, ed, level, recipe):
    if level < ed.get('minLevel', 0):
        return False
    inv, sub = item.get('invType'), item.get('subId')
    if slot == 'ranged':
        # Scopes fit bows, guns and crossbows, never a wand, thrown weapon or relic.
        return inv in (15, 26) and sub in (2, 3, 18)
    if slot not in ('main', 'off'):
        return True
    target = recipe.get('enchantSlot') or ''
    name = ed['name']
    if target == 'shield' or '盾' in name:
        return inv == 14
    if target == 'offhand' or '附魔副手' in name:
        return inv == 23
    if ed['spellId'] == 7218:  # Iron Counterweight
        return inv == 17 and sub in (1, 6, 8)
    if target == 'weapon_2h' or '双手' in name or '2H Weapon' in name:
        return slot == 'main' and inv == 17
    return inv in ((13, 17, 21) if slot == 'main' else (13, 22))


def quest_quote(ed, book, vendors):
    """Include the turn-in fee and tradable materials, leaving bound items unpriced."""
    mats = []
    cash = ed.get('questFee', 0)
    for mat in ed['questMats']:
        mid = mat['id']
        quote = None if mat['bound'] else engine.buy(book.get(mid, {}).get('levels', ()),
                                                    mat['qty'], vendors.get(mid))
        cost = quote[0] if quote and quote[0] > 0 else None
        mats.append(dict(**mat, cost=cost))
        if not mat['bound'] and cash is not None:
            cash = cash + cost if cost else None
    return dict(cost=None, costSource='quest', questCash=cash, materials=mats)


def _quote(ed, cat, book, vendors):
    """Lowest complete one-use cost, with no assumption that missing materials are free."""
    iid = ed['itemId']
    offers = []
    if ed.get('questMats'):
        return quest_quote(ed, book, vendors)
    if not ed.get('bound'):
        direct = engine.buy(book.get(iid, {}).get('levels', ()), 1)
        if direct and direct[0] > 0:
            offers.append((direct[0], 'ah'))
    if ed.get('vendorPrice'):
        offers.append((ed['vendorPrice'], 'vendor'))
    recipes = []
    if cat:
        if ed.get('scrollId'):
            recipes = [cat.recipes_by_spell.get(ed['spellId'], {})]
        else:
            recipes = cat.recipes_by_output.get(iid, ())
    materials = []
    for recipe in recipes:
        mats = []
        for mid, qty in recipe.get('mats', ()):
            price = engine.buy(book.get(mid, {}).get('levels', ()), qty, vendors.get(mid))
            mats.append(dict(id=mid, name=cat.item_name(mid, book), qty=qty,
                             cost=price[0] if price and price[0] > 0 else None))
        if not mats:
            continue
        if not materials:
            materials = mats
        if all(m['cost'] is not None for m in mats):
            total = sum(m['cost'] for m in mats)
            if not offers or total < min(offers)[0]:
                materials = mats
                offers.append((total, 'materials'))
    cost, source = min(offers) if offers else (None, 'quest' if ed.get('questId') else 'unknown')
    return dict(cost=cost, costSource=source, materials=materials if source in ('materials', 'unknown') else [])


def recommend(data, cls, spec, level, slot, item, cat, book, vendors):
    """Use the selected spec pool, independent of the gear-upgrade stage filter."""
    pools = data.get('enchantsBySpec', {}).get(cls['id'], {})
    active = pools.get(spec['id'], {})
    guide = data.get('classEnchants', {}).get(cls['slug'] + '.' + spec['df'], {}).get(slot)
    weights = data.get('specWeights', {}).get(cls['id'], {}).get(spec['sg'], {})
    choices = []

    def add(rows, fallback=False):
        for sid, count, pct in rows:
            ed = data['enchantsDict'].get(str(sid))
            if not ed or any(x['spellId'] == sid for x in choices):
                continue
            recipe = cat.recipes_by_spell.get(sid, {}) if cat else {}
            if not _fits(slot, item, ed, level, recipe):
                continue
            option = dict(**ed, count=count if not fallback else 0, pct=pct if not fallback else 0,
                          points=_points(ed['effect'], weights), fallback=fallback, classPick=sid == guide,
                          **_quote(ed, cat, book, vendors))
            # The same effect can come from different scrolls, e.g. +9 Agility.
            same = next((x for x in choices if x['enchantId'] == ed['enchantId']), None)
            if same is None:
                choices.append(option)
            else:
                option.update(pct=same['pct'], count=same['count'], classPick=same['classPick'] or sid == guide)
                if option['cost'] and (not same['cost'] or option['cost'] < same['cost']):
                    same.update(option)
                else:
                    same['classPick'] = option['classPick']

    add(active.get(slot, ()))
    if not choices and slot == 'off' and item.get('invType') in (13, 22):
        add(active.get('main', ()), fallback=True)
    if not choices and slot in ('shoulder', 'off', 'ranged'):
        # Some specs lack enough observed shoulders, or normally use a different
        # weapon setup. Do not present another spec's usage as this spec's own.
        for pool in pools.values():
            add(pool.get(slot, ()), fallback=True)
    if guide:
        add([(guide, 0, 0)])
    if not choices:
        return None

    # Movement, resistances and weapon procs have no stat-equivalence weight.
    # Preserve the spec's curated first choice in that case.
    best = choices[0]
    if best['points']:
        best = max(choices, key=lambda x: (x['points'], x['classPick']))
    elif slot == 'shoulder':
        best = next((x for x in choices if '所有抗性' in x['effect']), best)
    priced = [x for x in choices if x['cost']]
    metric = 'points' if best['points'] else 'pct'
    cash_key = 'cost'
    if not priced and all(x.get('questId') for x in choices):
        # For head arcanums compare only the fee and purchasable ingredients.
        cash_key = 'questCash'
        priced = [x for x in choices if x.get('questCash')]
    comparable = [x for x in priced if x[metric] > 0]
    if not comparable and priced:
        # Class-level fallback rows have neither spec usage nor stat weights.
        value = min(priced, key=lambda x: x[cash_key])
        metric = 'price'
    else:
        value = max(comparable, key=lambda x: (x[metric] / x[cash_key], x[metric]), default=None)
    return dict(recEnchant=best, valueEnchant=value, valueMetric=metric, pricedCount=len(comparable or priced),
                altEnchants=[x for x in choices if x is not best])
