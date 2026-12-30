"""python -m unittest -v test_leveling (no writes to production files)."""
import json
import unittest
from unittest.mock import patch

import leveling
import market
import server


class LevelingTests(unittest.TestCase):
    def test_stage_times_split_one_batch_and_include_tools(self):
        with patch.object(leveling.Catalog, '_load'):
            cat = leveling.Catalog()
        cat.recipes_by_spell[10] = dict(learnedAt=1, yellow=75, green=76, grey=77)
        steps = [
            dict(kind='craft', spell=10, start=73, end=77, crafts=7, castSec=5.125, craftSec=35.875),
            dict(kind='rod', start=77, end=77, crafts=1, castSec=10, craftSec=10),
            dict(kind='gap', start=77, end=153),
        ]
        stages = leveling._stage_times(steps, 73, 153, cat, 0, [])
        self.assertEqual([(s['start'], s['end'], s['crafts'], s['craftSec'], s['gapPoints'])
                          for s in stages], [(73, 75, 2, 10.25, 0), (75, 150, 6, 35.625, 73),
                                             (150, 153, 0, 0, 3)])

    def test_budget_replans_before_shortening_and_prices_exact_prefix(self):
        with patch.object(leveling.Catalog, '_load'):
            cat = leveling.Catalog()
        cat.available = True
        for sid, mat in [(1, 101), (2, 102)]:
            rec = dict(spell=sid, name=str(sid), kind='item', output=200 + sid, yieldMin=1,
                       castSec=5.125 if sid == 2 else 3,
                       learnedAt=1, yellow=20, green=30, grey=40, cd=0, mats=[(mat, 1)],
                       tools=['skinning_knife'], rodReq=0, station='', spec=0, enchantSlot='', isNew=False)
            cat.recipes_by_prof['leatherworking'].append(rec)
            cat.recipes_by_spell[sid] = rec
            cat.learning[sid] = dict(routes=[dict(kind='autoGrant')])
        # First recipe resells for more than its cost but requires much more capital.
        cat.item_sell = lambda iid, book: 120 if iid == 201 else 5
        offers = {101: (1, 100), 102: (3, 60), 7005: (1, 10)}

        def plan(limit, **opts):
            return leveling.plan_profession(cat, {}, offers, {}, 'leatherworking',
                                             dict(target=11, maxGross=limit, **opts))

        base = plan(0)
        self.assertEqual(base['totals']['gross'], 1010)
        self.assertLess(base['totals']['net'], 0)
        self.assertEqual(plan(1010), base | dict(maxGross=1010))
        fit = plan(250)
        self.assertEqual(fit['steps'][0]['spell'], 2)
        self.assertEqual(fit['target'], 11)
        self.assertEqual(fit['totals']['gross'], 250)
        self.assertEqual(fit['totals']['recovery'], 50)
        part = plan(249)
        self.assertEqual((part['target'], part['requestedTarget']), (10, 11))
        self.assertEqual(part['totals']['gross'], 190)
        self.assertEqual(part['shopping'][0]['buy'], 9)
        self.assertEqual(part['outputs'][0]['produced'], 9)
        self.assertEqual(part['totals']['craftSec'], 9 * 5.125)
        self.assertEqual(part['stageTimes'][0]['craftSec'], 9 * 5.125)
        self.assertEqual(part['steps'][0]['castSec'], 5.125)
        self.assertEqual(plan(69)['stageTimes'], [])
        self.assertEqual(plan(69)['steps'], [])
        self.assertEqual(plan(69)['totals']['gross'], 0)
        cat.guides['leatherworking'] = dict(steps=[{'kind': 'craft', 'spellID': 1, 'from': 1, 'to': 11}])
        guide = plan(250, routeMode='guide')
        self.assertEqual(guide['target'], 3)
        self.assertEqual(guide['steps'][0]['spell'], 1)
        self.assertEqual(guide['totals']['craftSec'], 6)
        self.assertIsNone(guide['compare'])

    def test_lua_parser(self):
        val, _ = leveling.parse_lua('{ a = 1, [2] = "hi\\n!", list = { 10, 20, -3.5 }, empty = _E, ok = true }')
        self.assertEqual(val, {'a': 1, 2: 'hi\n!', 'list': [10, 20, -3.5], 'empty': {}, 'ok': True})

    def test_skill_up_prob_and_quantile(self):
        rec = dict(learnedAt=1, yellow=10, green=20, grey=30)
        self.assertEqual(leveling.skill_up_prob(rec, 1), 1.0)
        self.assertEqual(leveling.skill_up_prob(rec, 10), 1.0)
        self.assertAlmostEqual(leveling.skill_up_prob(rec, 20), 0.5)
        self.assertEqual(leveling.skill_up_prob(rec, 30), 0.0)
        self.assertAlmostEqual(leveling.skill_up_prob(rec, 20, overtime=5), 0.6)
        # Orange segment 1..10 -> exact 9 crafts
        self.assertEqual(leveling.segment_crafts(rec, 1, 10), (9.0, 9, 9, 9))
        # Single green point at p=0.5 -> P(X <= 4) = 1 - 0.5^4 = 0.9375 >= 0.90, so safe90 == 4
        mean, exp_c, p50, safe90 = leveling.segment_crafts(rec, 20, 21)
        self.assertAlmostEqual(mean, 2.0)
        self.assertEqual((exp_c, safe90), (2, 4))
        self.assertGreaterEqual(p50, 1)

    @unittest.skipUnless(market.DB.exists() and market.PROF.is_dir() and market.HISTORY.exists(), 'needs local data')
    def test_all_professions_and_routes(self):
        term = server.Terminal(refresh=False)
        scans = market.scans()
        if not scans:
            self.skipTest('no scans')
        # A web-only snapshot has no detailed purchase depth for many recipes.
        s0 = next((s for s in scans if s['key'].startswith('5/')), scans[0])
        base = {'key': s0['key'], 'ts': str(s0['observedAt'])}
        ov = term.route('/api/leveling-overview', base)
        self.assertTrue(ov['available'])
        self.assertEqual(len(ov['items']), 13)
        limited = dict(base, maxGross='500000')
        cards = term.route('/api/leveling-overview', limited)['items']
        for card in cards:
            if card['category'] == 'gather':
                continue
            self.assertLessEqual(card['gross'], 500000)
            detail = term.route('/api/leveling', dict(limited, slug=card['slug']))
            self.assertEqual(detail['maxGross'], 500000)
            self.assertEqual(detail['target'], card['target'])
            self.assertEqual(detail['totals']['gross'], card['gross'])
            self.assertEqual(detail['totals']['craftSec'], card['craftSec'])
        json.dumps(ov, ensure_ascii=False, allow_nan=False)
        for slug, _, cat_kind, _, _ in leveling.PROF_META:
            res = term.route('/api/leveling', {**base, 'slug': slug, 'faction': 'A'})
            self.assertTrue(res['available'])
            json.dumps(res, ensure_ascii=False, allow_nan=False)
            if cat_kind != 'gather':
                t = res['totals']
                self.assertAlmostEqual(t['craftSec'], sum(s['craftSec'] for s in res['stageTimes']))
                self.assertEqual(t['crafts'], sum(s['crafts'] for s in res['stageTimes']))
                self.assertEqual(t['gapPoints'], sum(s['gapPoints'] for s in res['stageTimes']))
                self.assertAlmostEqual(t['craftSec'], sum(s.get('craftSec', 0) for s in res['steps']))
                for step in res['steps']:
                    if step['kind'] == 'gap':
                        continue
                    for recipe in [step, *step['alts']]:
                        self.assertAlmostEqual(recipe['craftSec'], recipe['castSec'] * recipe['crafts'])
                self.assertEqual(t['gross'], t['materials'] + t['learn'] + t['tools'] + t['books'])
                self.assertEqual(t['net'], t['gross'] - t['recovery'])
                self.assertEqual(sum(x['cost'] for x in res['shopping']), t['materials'])
                self.assertEqual(sum(x['cost'] for x in res['tools']), t['tools'])
                # Ensure no item has negative leftover after reuse
                for o in res['outputs']:
                    self.assertGreaterEqual(o['leftover'], 0)
        # Enchanting 1->300 must include runed copper rod upgrade
        ench = term.route('/api/leveling', {**base, 'slug': 'enchanting', 'faction': 'A'})
        rod_spells = [st['spell'] for st in ench['steps'] if st['kind'] == 'rod']
        self.assertIn(7421, rod_spells)
        for sid in (7421, 3915, 2657):
            rec = term.level_catalog().recipes_by_spell[sid]
            sp = term.route('/api/db/detail', dict(type='spell', id=str(sid)))['spell']
            self.assertEqual(sp['castSec'], leveling.engine.recipe_cast_sec(rec, term.items))
            if rec['castSec'] is not None:
                self.assertFalse(sp['castEstimated'])
                self.assertEqual(sp['castSec'], term._recipes_by_spell[sid]['castSec'])
        # Static guide comparison works and Horde faction works
        alch_g = term.route('/api/leveling', {**base, 'slug': 'alchemy', 'routeMode': 'guide', 'faction': 'H'})
        self.assertGreater(len(alch_g['steps']), 0)


if __name__ == '__main__':
    unittest.main()
