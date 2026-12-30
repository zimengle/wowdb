"""Exercise local management without touching the game, tray or Windows startup."""
from http.client import HTTPConnection
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import server
import voice_chat as voice


class VoiceFiles(unittest.TestCase):
    def test_mac_shortcut_only_uses_current_ptt(self):
        def entry(key, value):
            return bytes([len(key)]) + key + bytes([len(value)]) + value

        with tempfile.TemporaryDirectory() as folder, patch.object(Path, 'home', return_value=Path(folder)):
            path = Path(folder) / 'Library/Application Support/WeType/mmkv/wetype.settings'
            path.parent.mkdir(parents=True)
            self.assertIsNone(voice._mac_ptt())
            data = b'\xff\xff\xff\x07' + entry(b'voicePTTHotKey', b'\x01')
            data += entry(b'voiceToggleShortcut_keyCodes', b'\x06[58,1]')
            for value, result in [(b'\x06[55,1]', 'command-s'), (b'\x06[58,1]', 'option-s'),
                                  (b'\x06[61,1]', 'right-option-s'), (b'', None)]:
                data += entry(b'voicePTTShortcut_keyCodes', value)
                path.write_bytes(len(data).to_bytes(4, 'little') + data + entry(b'voicePTTHotKey', b'\x00'))
                self.assertEqual(voice._mac_ptt(), result)
            path.write_bytes(len(data).to_bytes(4, 'little') + data[:-1])
            self.assertIsNone(voice._mac_ptt())

    def test_install_addon_preserves_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'AddOns/WeTypeChat'
            self.assertTrue(voice._install_addon(target))
            self.assertFalse(voice._install_addon(target))
            lua = target / 'WeTypeChat.lua'
            lua.write_bytes(b'custom')
            with self.assertRaises(ValueError):
                voice._install_addon(target)
            self.assertEqual(lua.read_bytes(), b'custom')

    @patch.object(voice.sys, 'platform', 'darwin')
    @patch.object(voice, '_mac_wetype', return_value=True)
    def test_mac_direct_input(self, wetype):
        with tempfile.TemporaryDirectory() as folder, patch.object(voice, 'CLIENT', Path(folder)):
            status = voice.status()
            self.assertEqual(status['platform'], 'macOS')
            self.assertTrue(status['wetype'] and status['supported'])
            self.assertFalse(status['game'] or status['addon'])
            with self.assertRaises(ValueError):
                voice.control('install')
            binary = voice.CLIENT / 'World of Warcraft.app/Contents/MacOS/World of Warcraft'
            binary.parent.mkdir(parents=True)
            binary.touch()
            with patch.object(voice, '_build') as build:
                self.assertTrue(voice.control('install')['newlyAdded'])
                self.assertTrue(voice.status()['addon'])
                self.assertFalse(voice.control('install')['newlyAdded'])
                for action in ('start', 'pause', 'login-on', 'send'):
                    with self.assertRaises(ValueError):
                        voice.control(action)
                build.assert_not_called()
            wetype.return_value = False
            self.assertFalse(voice.status()['wetype'])

    def test_upgrade_only_known_files(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / 'Interface/AddOns/WeTypeChat'
            dest.mkdir(parents=True)
            old = {f: (f + '\n').encode() for f in voice.FILES}
            for f, content in old.items():
                (dest / f).write_bytes(content.replace(b'\n', b'\r\n'))
            with patch.dict(voice.PREVIOUS, {'3.4': {f: sha256(b).hexdigest() for f, b in old.items()}}):
                extra = dest / 'custom.lua'
                extra.touch()
                with self.assertRaises(ValueError):
                    voice._install_addon(dest)
                extra.unlink()
                self.assertTrue(voice._previous_version(dest))
                self.assertTrue(voice._install_addon(dest))
                self.assertTrue(voice._addon_ok(dest))
                backups = list(dest.parent.parent.glob('WeTypeChat-3.4-*/WeTypeChat'))
                self.assertEqual(len(backups), 1)
                self.assertTrue(voice._previous_version(backups[0]))

    def test_install_and_modified_binary(self):
        with tempfile.TemporaryDirectory() as folder:
            client = Path(folder) / '_forever_'
            client.mkdir()
            (client / 'Wow.exe').touch()
            home = Path(folder) / 'tray'
            exe = home / 'WoWWeType.exe'
            with patch.multiple(voice, CLIENT=client, HOME=home, EXE=exe), \
                    patch.object(voice, '_pause', return_value=None), \
                    patch.object(voice, '_build', side_effect=lambda path: path.write_bytes(b'test')):
                self.assertTrue(voice._install())
                self.assertTrue(voice._managed())
                self.assertFalse(voice._install())
                exe.write_bytes(b'unmanaged')
                self.assertFalse(voice._managed())
                with self.assertRaises(ValueError):
                    voice._install()
                self.assertEqual(exe.read_bytes(), b'unmanaged')


class VoiceAPI(unittest.TestCase):
    def setUp(self):
        srv = server.LocalServer(('127.0.0.1', 0), server.Handler)
        srv.allow_tailscale = True
        self.port = srv.server_port
        self.headers = {'X-Goldvein-Voice': '1', 'Origin': f'http://127.0.0.1:{self.port}'}
        thread = threading.Thread(target=srv.serve_forever, args=(.02,), daemon=True)
        thread.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

    def request(self, action, headers, body=None):
        conn = HTTPConnection('127.0.0.1', self.port, timeout=4)
        try:
            conn.request('GET' if action == 'status' else 'POST', '/api/voice/' + action,
                         headers=headers, body=body)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def test_local_controls(self):
        with patch.object(voice, 'status', return_value={'running': True}):
            code, payload = self.request('status', self.headers)
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(payload), {'running': True})
        with patch.object(voice, 'control', return_value={'paused': True}) as control:
            self.assertEqual(self.request('pause', self.headers)[0], 200)
            control.assert_called_once_with('pause')
        self.assertEqual(self.request('send', self.headers)[0], 400)

    def test_reject_proxy_and_cross_origin(self):
        with patch.object(voice, 'control') as control, patch.object(voice, 'status') as status:
            self.assertEqual(self.request('status', {})[0], 403)
            for extra in ({'Forwarded': 'for=127.0.0.1'}, {'X-Forwarded-For': '100.64.1.1'},
                          {'Host': f'100.64.1.1:{self.port}'}, {'Sec-Fetch-Site': 'cross-site'}):
                self.assertEqual(self.request('status', dict(self.headers, **extra))[0], 403)
            for extra in ({'Origin': 'https://example.org'}, {'X-Goldvein-Voice': '0'},
                          {'X-Forwarded-Host': 'app.ts.net'}):
                self.assertEqual(self.request('install', dict(self.headers, **extra))[0], 403)
            self.assertEqual(self.request('install', self.headers, b'extra')[0], 400)
            control.assert_not_called()
            status.assert_not_called()
