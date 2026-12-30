"""Run offline, with disposable runtime payloads and no writes to the game directory."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import server


def tool(name):
    spec = spec_from_file_location(name, Path(__file__).parent / 'packaging' / (name + '.py'))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release, deploy = tool('release'), tool('deploy')


class ReleaseTests(unittest.TestCase):
    def test_portable_archives(self):
        rows = [s.split() for s in (release.TOOLS / 'runtimes.txt').read_text().splitlines()]
        with TemporaryDirectory() as tmp, patch.object(release, 'runtime', return_value=b'test'):
            for os_name, (_, ext) in release.PLATFORMS.items():
                path = Path(tmp) / (os_name + '.zip')
                release.package(os_name, rows, path)
                with ZipFile(path) as archive:
                    names = set(archive.namelist())
                    self.assertIn('Goldvein/app/sync_tips.py', names)
                    self.assertIn('Goldvein/app/voice_chat.py', names)
                    voice_files = {s for s in names if '/voice/' in s or '/WeTypeChat/' in s}
                    if os_name == 'Windows':
                        self.assertEqual(voice_files, {'Goldvein/app/' + s for s in (
                            'voice/Voice.cs', 'voice/Voice.ico', 'addon/WeTypeChat/WeTypeChat.lua',
                            'addon/WeTypeChat/WeTypeChat.toc', 'addon/WeTypeChat/Bindings.xml')})
                        self.assertEqual(archive.read('Goldvein/app/voice/Voice.ico'),
                                         (release.ROOT / 'voice/Voice.ico').read_bytes())
                    else:
                        self.assertEqual(voice_files, {'Goldvein/app/addon/WeTypeChat/' + s for s in (
                            'WeTypeChat.lua', 'WeTypeChat.toc', 'Bindings.xml')})
                    self.assertIn('Goldvein/app/trainer_services.json', names)
                    self.assertEqual({s.split('/')[-1] for s in names if '/GoldveinTips/' in s},
                                     {'GoldveinTips.lua', 'GoldveinTips.toc'})
                    self.assertEqual(sum(name.endswith('.tar.gz') for name in names), 2)
                    self.assertFalse(any('/data/' in name or '/WTF/' in name or 'SavedVariables/' in name
                                         or name.endswith(('.log', '.sqlite', '.db', '.bak')) for name in names))
                    for page, mime in server.ASSETS.values():
                        self.assertIn('Goldvein/app/web/' + page, names)
                    for name in ('Start', 'Install-Addons'):
                        member = f'Goldvein/{name}.{ext}'
                        if ext == 'command':
                            self.assertTrue(archive.getinfo(member).external_attr >> 16 & 0o111)
                            self.assertNotIn(b'\r', archive.read(member))
                        else:
                            self.assertIn(b'\r\n', archive.read(member))

    def test_wowf_detection_and_addons(self):
        with TemporaryDirectory() as tmp, patch.object(deploy, 'APP', release.ROOT):
            root = Path(tmp).resolve() / '测试 WoW'
            client = root / '_forever_'
            (root / 'Data' / 'data').mkdir(parents=True)
            client.mkdir()
            info = root / '.build.info'
            info.write_text('Product|Version\nwow|1\n')
            self.assertIsNone(deploy.valid_root(root))
            info.write_text('Product|Version\nwowf|1.60.1.12345\n')
            self.assertEqual(deploy.valid_root(client), root)
            deploy.install_addons(root)
            dest = client / 'Interface' / 'AddOns'
            for addon, files in deploy.ADDONS.items():
                self.assertEqual({f.name for f in (dest / addon).iterdir()}, set(files))
            custom = dest / 'ForeverAH' / 'ForeverAH.lua'
            custom.write_bytes(b'custom')
            deploy.install_addons(root)
            self.assertEqual(custom.read_bytes(), b'custom')
            self.assertFalse((client / 'WTF').exists())

    def test_corrupt_runtime_rejected(self):
        with TemporaryDirectory() as tmp, patch.object(release, 'CACHE', Path(tmp)):
            digest = '0' * 64
            (Path(tmp) / (digest + '.tar.gz')).write_bytes(b'broken')
            with self.assertRaises(ValueError):
                release.runtime(('test', digest, 'unused'))
