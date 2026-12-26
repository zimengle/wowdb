"""Unit tests for the Action Bar & Keybind Engine + GVKEY1 / WTF / /run exporters."""
from __future__ import annotations

import json
from pathlib import Path
import unittest

import halls
import keybinds


class TestKeybinds(unittest.TestCase):
    def test_all_9_classes_28_specs_complete(self):
        meta = keybinds.get_meta()
        self.assertEqual(len(meta['classes']), 9)
        total_specs = sum(len(c['specs']) for c in meta['classes'])
        self.assertEqual(total_specs, 28)

        for c in meta['classes']:
            for sp in c['specs']:
                self.assertTrue(sp['hasLayout'], f"Missing layout for {c['id']}/{sp['id']}")
                for preset in ('ergo', 'mouse', 'classic'):
                    d = keybinds.build_spec_layout(c['id'], sp['id'], preset)
                    self.assertEqual(len(d['bars']), 3)
                    keys_seen = set()
                    for b in d['bars']:
                        self.assertEqual(len(b['slots']), 12)
                        for sl in b['slots']:
                            self.assertGreater(sl['icon'], 0, f"Missing icon: {c['id']}/{sp['id']}/{sl['name']}")
                            if sl['kind'] == 'spell':
                                self.assertGreater(sl['spellId'], 0, f"Missing spellId: {c['id']}/{sp['id']}/{sl['name']}")
                            if sl['key']:
                                self.assertNotIn(sl['key'], keys_seen, f"Duplicate key {sl['key']} in {c['id']}/{sp['id']}/{preset}")
                                keys_seen.add(sl['key'])

    def test_fury_fixed_bars_and_exports(self):
        for preset, execute, interrupt, gap_close in (
            ('mouse', 'E', 'BUTTON4', 'BUTTON5'),
            ('ergo', 'E', 'R', 'F'),
            ('classic', 'V', 'R', 'F'),
        ):
            with self.subTest(preset=preset):
                d = keybinds.build_spec_layout('WARRIOR', 'Fury', preset)
                payload = keybinds.decode_gvkey1(d['gvkey1'])
                bindings = dict(payload['b'])
                slots = {s['name']: s for bar in d['bars'] for s in bar['slots']}
                actions = {(a[0], a[1]): a for a in payload['a']}
                expected = {'嗜血': '1', '旋风斩': '2', '英勇打击': '3', '顺劈斩': '4',
                            '斩杀': execute, '拳击': interrupt, '拦截': gap_close, '狂暴姿态': 'Z'}
                for name, key in expected.items():
                    sl = slots[name]
                    self.assertEqual(sl['bar'], 2)
                    self.assertEqual(sl['actionSlot'], 60 + sl['slot'])
                    cmd = f"MULTIACTIONBAR1BUTTON{sl['slot']}"
                    self.assertEqual(bindings[cmd], key)
                    self.assertEqual(actions[2, sl['slot']][3], name)
                    self.assertIn(f'bind {key} {cmd}', d['wtfText'].splitlines())
                    self.assertTrue(any('local p="MULTIACTIONBAR1BUTTON"' in line
                                        and f'[{sl["slot"]}]="{key}"' in line for line in d['runScripts']))
                for name in ('战斗姿态', '防御姿态', '压制'):
                    self.assertEqual(slots[name]['bar'], 3)
                for pos in ((3, 6), (3, 10), (3, 11)):
                    self.assertNotIn(pos, actions)  # Keep manually placed items.
                keys = set(bindings.values())
                self.assertTrue(keys.isdisjoint({'W', 'A', 'S', 'D', 'SPACE'}))
                if preset == 'classic':
                    self.assertTrue(keys.isdisjoint({'Q', 'E'}))
                for name, stance in [('压制', '战斗姿态'), ('旋风斩', '狂暴姿态'),
                                     ('拳击', '狂暴姿态'), ('拦截', '战斗姿态')]:
                    sl = slots[name]
                    macro_id = actions[sl['bar'], sl['slot']][4]
                    body = payload['m'][macro_id - 1][1]
                    self.assertIn(stance, body)
                    self.assertIn(name, body)
                    self.assertLessEqual(len(body.encode()), 255)

    def test_fury_custom_keys_override_only_the_selected_layout(self):
        base = keybinds.build_spec_layout('WARRIOR', 'Fury', 'mouse')
        slots = [s for bar in base['bars'] for s in bar['slots']]
        kick = next(s for s in slots if s['name'] == '拳击')
        kick['key'] = 'M3'
        custom = keybinds.build_spec_layout('WARRIOR', 'Fury', 'mouse', custom_slots=slots)
        self.assertIn([kick['cmd'], 'BUTTON3'], keybinds.decode_gvkey1(custom['gvkey1'])['b'])
        fresh = keybinds.build_spec_layout('WARRIOR', 'Fury', 'mouse')
        self.assertIn([kick['cmd'], 'BUTTON4'], keybinds.decode_gvkey1(fresh['gvkey1'])['b'])
        arms = keybinds.build_spec_layout('WARRIOR', 'Arms', 'mouse')
        self.assertIn('bind BUTTON4 ACTIONBUTTON10', arms['wtfText'])

    def test_gvkey1_roundtrip_and_checksum(self):
        d = keybinds.build_spec_layout('WARRIOR', 'Arms', 'ergo')
        code = d['gvkey1']
        self.assertTrue(code.startswith('GVKEY1.'))
        dec = keybinds.decode_gvkey1(code)
        self.assertEqual(dec['v'], 1)
        self.assertEqual(dec['c'], 'WARRIOR')
        self.assertEqual(dec['s'], 'Arms')
        self.assertEqual(len(dec['b']), 36)
        self.assertGreater(len(dec['a']), 20)
        self.assertGreater(len(dec['m']), 0)

        # Tampered checksum must fail
        tampered = code[:-1] + ('0' if code[-1] != '0' else '1')
        with self.assertRaises(ValueError):
            keybinds.decode_gvkey1(tampered)

    def test_custom_rebind_and_export(self):
        base = keybinds.build_spec_layout('MAGE', 'Frost', 'ergo')
        slots = [s for b in base['bars'] for s in b['slots']]
        # Rebind slot (1, 1) to MOUSEWHEELUP and swap (1, 1) with (1, 2)
        slots[0]['key'] = 'MWU'
        custom = keybinds.build_spec_layout('MAGE', 'Frost', 'ergo', custom_slots=slots)
        self.assertEqual(custom['bars'][0]['slots'][0]['key'], 'MOUSEWHEELUP')
        self.assertEqual(custom['bars'][0]['slots'][0]['keyShort'], '滚↑')
        self.assertIn('bind MOUSEWHEELUP ACTIONBUTTON1', custom['wtfText'])
        dec = keybinds.decode_gvkey1(custom['gvkey1'])
        self.assertIn(['ACTIONBUTTON1', 'MOUSEWHEELUP'], dec['b'])

    def test_run_scripts_fit_wow_chat_limit(self):
        for c in halls.CLASS_DEFS:
            for sp in halls.SPEC_DEFS[c['id']]:
                for pr in ('ergo', 'mouse', 'classic'):
                    d = keybinds.build_spec_layout(c['id'], sp['id'], pr)
                    self.assertGreaterEqual(len(d['runScripts']), 3)
                    for line in d['runScripts']:
                        self.assertTrue(line.startswith('/run '))
                        self.assertLessEqual(len(line), 255, f'Line too long ({len(line)}): {line}')
                        self.assertIn('SaveBindings(2)', line)

    def test_wtf_format(self):
        d = keybinds.build_spec_layout('PRIEST', 'Discipline', 'mouse')
        lines = [ln for ln in d['wtfText'].splitlines() if ln.strip()]
        self.assertEqual(len(lines), 36)
        self.assertTrue(all(ln.startswith('bind ') for ln in lines))
        self.assertIn('bind BUTTON4 ACTIONBUTTON10', lines)
        self.assertIn('bind BUTTON5 ACTIONBUTTON11', lines)

    def test_lua_addon_contains_gvk_commands(self):
        lua_src = (Path(__file__).resolve().parent / 'addon' / 'GoldveinSync' / 'GoldveinSync.lua').read_text('utf-8')
        self.assertIn('SLASH_GOLDVEINKEY1 = "/gvk"', lua_src)
        self.assertIn('decodeGVKEY1', lua_src)
        self.assertIn('restoreLastBackup', lua_src)
        self.assertIn('applyGVKEY1', lua_src)

    def test_http_endpoints_end_to_end(self):
        import threading
        from urllib.request import Request, urlopen
        import server

        srv = server.LocalServer(('127.0.0.1', 0), server.Handler)
        srv.terminal = server.Terminal(refresh=False)
        port = srv.server_port
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f'http://127.0.0.1:{port}'
            with urlopen(f'{base}/keybinds.js', timeout=5) as r:
                self.assertEqual(r.status, 200)
                self.assertIn(b'renderKeybindsHall', r.read())
            with urlopen(f'{base}/api/keybinds/meta', timeout=5) as r:
                meta = json.loads(r.read().decode('utf-8'))
                self.assertEqual(len(meta['classes']), 9)
            with urlopen(f'{base}/api/keybinds/spec?cls=DRUID&spec=Guardian&preset=mouse', timeout=5) as r:
                spec_data = json.loads(r.read().decode('utf-8'))
                self.assertEqual(spec_data['spec'], 'Guardian')
                self.assertTrue(spec_data['gvkey1'].startswith('GVKEY1.'))
            slots = [s for b in spec_data['bars'] for s in b['slots']]
            slots[0]['key'] = 'SHIFT-E'
            req = Request(
                f'{base}/api/keybinds/export',
                data=json.dumps(dict(cls='DRUID', spec='Guardian', preset='mouse', slots=slots)).encode('utf-8'),
                headers={
                    'Content-Type': 'application/json',
                    'Origin': base,
                    'X-Goldvein-Prefs': '1',
                },
                method='POST',
            )
            with urlopen(req, timeout=5) as r:
                exp = json.loads(r.read().decode('utf-8'))
                self.assertEqual(exp['bars'][0]['slots'][0]['key'], 'SHIFT-E')
                self.assertIn('bind SHIFT-E ACTIONBUTTON1', exp['wtfText'])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == '__main__':
    unittest.main()
