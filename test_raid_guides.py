import unittest

import encyclopedia as enc
import halls
import raid_guides


class RaidGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hall = halls.Halls()
        cls.raids = raid_guides.catalog(cls.hall)['raids']
        cls.bosses = {boss['id']: boss for raid in cls.raids for boss in raid['bosses']}

    def test_distinct_encounters_and_full_spec_coverage(self):
        self.assertEqual(set(r['id'] for r in self.raids), set(r['id'] for r in enc.EXTRA_RAIDS))
        self.assertEqual([len(r['bosses']) for r in self.raids], [13, 9, 1])
        self.assertEqual(len(self.bosses), 23)
        classes = self.hall.gear_meta()['classes']
        expected = {(c['id'], s['id']) for c in classes for s in c['specs']}
        self.assertEqual(len(expected), 28)
        for boss in self.bosses.values():
            with self.subTest(boss=boss['name']):
                self.assertEqual(len(set(boss['calls'])), 3)
                self.assertEqual(set(boss['roles']), {'tank', 'heal', 'melee', 'ranged'})
                self.assertEqual({(c, s) for c, specs in boss['jobs'].items() for s in specs}, expected)
                for c, s in expected:
                    job = boss['jobs'][c][s]
                    self.assertTrue(boss['roles'][job['role']])
                    self.assertTrue(job['task'])
                    self.assertNotIn('{', job['task'])
                    if job['build']:
                        self.assertEqual(len(job['build']['pts']), 3)
                        self.assertTrue(job['build']['gif2'])

    def test_assignments_and_mechanic_exceptions(self):
        jobs = self.bosses[3344]['jobs']
        for c, s, role in [('WARRIOR', 'Protection', 'tank'), ('PRIEST', 'Discipline', 'heal'),
                           ('DRUID', 'Feral', 'melee'), ('DRUID', 'Guardian', 'tank'),
                           ('HUNTER', 'Survival', 'ranged'), ('PRIEST', 'Shadow', 'ranged')]:
            self.assertEqual(jobs[c][s]['role'], role)
        self.assertIn('外圈', self.bosses[3344]['utility']['PRIEST'])
        self.assertIn('免疫火焰', self.bosses[1084]['jobs']['MAGE']['Fire']['task'])
        self.assertTrue(self.bosses[3488]['optional'])
        self.assertTrue(self.bosses[3488]['provisional'])
        self.assertIn('复活', self.bosses[3488]['overview'])
        self.assertIn('集合', self.bosses[3490]['roles']['heal'])
        self.assertIn('sonya-darkhallow', self.bosses[3490]['reference'])
        self.assertEqual(len(raid_guides._jobs(raid_guides.DEEPS[-1], {})['DRUID']), 4)
        self.assertIsNone(raid_guides._jobs(raid_guides.DEEPS[-1], {})['DRUID']['Guardian']['build'])

    @unittest.skipUnless((enc.ADDONS / 'DungeonsForever/Core/Data/Data_DungeonGuide.lua').is_file(),
                         'Local raid data unavailable')
    def test_loot_and_mechanics_align_by_name(self):
        db = enc.Encyclopedia()
        for raid in self.raids:
            detail = db.detail('dungeon', raid['id'])
            names = [b['name'] for b in detail['bosses'] if b['name'] not in enc.RAID_LOOT_GROUPS]
            self.assertEqual(detail['dungeon']['bossCount'], len(names))
            self.assertEqual([b['name'] for b in raid['bosses']], names)
            for boss in raid['bosses']:
                self.assertTrue(boss['overview'], boss['name'])
                self.assertTrue(boss['skills'], boss['name'])
        self.assertEqual(len(self.bosses[1084]['phases']), 3)
