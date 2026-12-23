"""Offline tests for the quest map and NPC viewer."""
import sqlite3
import struct
import unittest
from contextlib import closing
from unittest.mock import patch

import atlas
import creatures
import encyclopedia
import wow3d


class MapTests(unittest.TestCase):
    def test_sparse_objectives_and_dense_dun_morogh(self):
        self.assertEqual(encyclopedia._slots({3: [[1931]]}, 3), [None, None, [[1931]]])
        points = [[n, 12.34] for n in range(48)]
        self.assertEqual(encyclopedia._spawns([points + points])[1], list(map(tuple, points)))

    def test_entrance_is_not_a_spawn(self):
        with closing(sqlite3.connect(':memory:')) as con:
            con.execute('CREATE TABLE areas (id INTEGER PRIMARY KEY, name TEXT)')
            con.executemany('INSERT INTO areas VALUES (?,?)', [(12, '野外'), (300, '副本')])
            with patch.object(atlas, 'entrances', return_value={300: (300, {12: [[10, 20]]})}):
                groups = atlas.locations(con, {'300': [[-1, -1]], '12': [[0, 0], [101, 10], [30, 45]]}, 12)
            self.assertEqual(groups[0], dict(zoneId=12, zone='野外', coords=[[30, 45]]))
            self.assertEqual(groups[1], dict(zoneId=12, zone='野外', coords=[[10, 20]], entrance='副本'))

    def test_overlay_clips_padding_and_preserves_transparent_pixels(self):
        canvas = bytearray([0, 0, 0, 255] * 3)
        overlay = (3, 1, bytes([255, 0, 0, 128, 255, 255, 255, 0, 255, 255, 255, 255]))
        atlas._blit(canvas, overlay, 0, 0, 2, 1, True)
        self.assertEqual(canvas, bytes([128, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0, 255]))

    @unittest.skipUnless(encyclopedia.ENCYC_DB.is_file(), 'requires a local encyclopedia')
    def test_quest_pins_and_multiple_zones(self):
        enc = encyclopedia.Encyclopedia()
        groups = enc.detail('quest', '176')['locations']
        self.assertEqual({g['role'] for g in groups}, {'start', 'objective', 'end'})
        self.assertTrue(any(g['role'] == 'objective' and g['id'] == 448 and g['zoneId'] == 12 for g in groups))
        scout = enc.detail('quest', '62')['locations']
        self.assertTrue(any(g['role'] == 'objective' and g['coords'] for g in scout))
        guard = enc.detail('npc', '68')['spawns']
        self.assertEqual(guard[0]['zoneId'], 1519)
        self.assertGreater(len(guard[0]['coords']), 12)
        self.assertIn(12, [g['zoneId'] for g in guard])


class ModelTests(unittest.TestCase):
    def test_cache_bounds_and_display_id(self):
        row = bytearray(66)
        row[4] = 5
        row[15:20] = b'Wolf\x00'
        struct.pack_into('<IfIff', row, 46, 1, 1., 654, 1., 1.)
        data = b'BOMW' + bytes(20) + struct.pack('<II', 123, len(row)) + row
        self.assertEqual(creatures.read_creature_cache(data), {123: [654]})
        self.assertEqual(creatures.read_creature_cache(data[:-1]), {})
        self.assertEqual(creatures.read_creature_cache(b'bad'), {})

    def test_real_creature_mesh_and_external_skeleton(self):
        engine = wow3d.Wow3DEngine()
        if not engine.available:
            self.skipTest('requires local game assets')
        for npc in (448, 197, 1568):
            with self.subTest(npc=npc):
                m = engine.npc_scene(npc)
                self.assertTrue(m['available'])
                self.assertGreater(m['bounds'][1] - m['bounds'][0], .1)
                self.assertTrue(any(s['tfid'] for s in m['subs']))
                if npc == 1568:
                    self.assertTrue({2902, 3002} <= {s['id'] for s in m['subs']})
                self.assertLess(max(max(s['idx']) for s in m['subs']), len(m['pos']) // 3)
        self.assertFalse(engine.npc_scene(0)['available'])
