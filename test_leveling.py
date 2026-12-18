"""python -m unittest -v test_leveling (no writes to production files)."""
import json
import unittest

import leveling
import market
import server


class LevelingTests(unittest.TestCase):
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
        term = server.Terminal()
        scans = market.scans()
        if not scans:
            self.skipTest('no scans')
        s0 = scans[0]
        base = {'key': s0['key'], 'ts': str(s0['observedAt'])}
        ov = term.route('/api/leveling-overview', base)
        self.assertTrue(ov['available'])
        self.assertEqual(len(ov['items']), 13)
        json.dumps(ov, ensure_ascii=False, allow_nan=False)
        for slug, _, cat_kind, _, _ in leveling.PROF_META:
            res = term.route('/api/leveling', {**base, 'slug': slug, 'faction': 'A'})
            self.assertTrue(res['available'])
            json.dumps(res, ensure_ascii=False, allow_nan=False)
            if cat_kind != 'gather':
                t = res['totals']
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
        # Static guide comparison works and Horde faction works
        alch_g = term.route('/api/leveling', {**base, 'slug': 'alchemy', 'routeMode': 'guide', 'faction': 'H'})
        self.assertGreater(len(alch_g['steps']), 0)


if __name__ == '__main__':
    unittest.main()
