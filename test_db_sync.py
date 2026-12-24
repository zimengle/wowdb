"""Exercise web-triggered static rebuilds without touching the installed database."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler, Request

import build_db
import market
import server


class DatabaseSyncTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / 'wow_full_database.db'
        self.db.write_text('1.60.1.71542')
        self.set_version('1.60.1.71619')
        for obj, name, value in (
            (server, 'ROOT', self.root), (server, 'DB', self.db),
            (market, 'HISTORY', self.root / 'history.db'),
            (server.importer, 'INBOX', self.root / 'Inbox'),
            (market, 'game_catalog', lambda path: ({}, {}, dict(version=path.read_text()))),
            (market, 'recipes_and_vendors', lambda *_: ([], {})),
            (market, 'watchlist', lambda: ({}, {})),
        ):
            ctx = patch.object(obj, name, value)
            ctx.start()
            self.addCleanup(ctx.stop)

        self.httpd = server.LocalServer(('127.0.0.1', 0), server.Handler)
        self.httpd.terminal = server.Terminal(refresh=False, db_path=self.db)
        self.old = self.httpd.terminal
        self.url = f'http://127.0.0.1:{self.httpd.server_port}'
        self.client = build_opener(ProxyHandler({}))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        current = self.httpd.terminal
        current.stop.set()
        if current.worker.is_alive():
            current.worker.join()

    def set_version(self, version):
        (self.root / '.build.info').write_text(
            'Product!STRING:0|Version!STRING:0|Active!DEC:1\nwow|12.0.0.12345|1\n'
            f'wowf|{version}|1\n', encoding='utf-8')

    def post(self, origin=None, header='1', body=b''):
        request = Request(self.url + '/api/sync-db', data=body,
                          headers={'Origin': origin or self.url, 'X-Goldvein-Sync': header})
        with self.client.open(request, timeout=5) as response:
            return json.load(response)

    def test_request_checks_and_duplicate_click(self):
        with patch.object(build_db, 'build') as build:
            for opts, code in [({'origin': 'https://example.org'}, 403), ({'header': ''}, 403),
                               ({'body': b'custom path'}, 400)]:
                with self.assertRaises(HTTPError) as ctx:
                    self.post(**opts)
                self.assertEqual(ctx.exception.code, code)
            with self.httpd.db_lock, self.assertRaises(HTTPError) as ctx:
                self.post()
            self.assertEqual(ctx.exception.code, 409)
            build.assert_not_called()

    def test_switch_and_keep_market(self):
        market.save_prefs({'stars': [2589]})
        def extract(repo, root, target):
            self.assertNotEqual(target, self.db)
            target.write_text(build_db.installed_version(root))
        with patch.object(build_db, 'build', extract):
            result = self.post()
        fresh = self.httpd.terminal
        self.assertTrue(self.old.stop.is_set())
        self.assertTrue(fresh.worker.is_alive())
        self.assertIs(fresh.monitor, self.old.monitor)
        state = fresh.route('/api/state', {})
        self.assertEqual(self.db.read_text(), '1.60.1.71619')
        self.assertEqual(state['origin']['version'], state['clientVersion'])
        self.assertEqual(state['dbRevision'], result['dbRevision'])
        self.assertEqual(market.get_prefs()['items'], {'stars': [2589]})

    def test_preserve_original_on_failure_or_client_update(self):
        def changed(repo, root, target):
            target.write_text(build_db.installed_version(root))
            self.set_version('1.60.1.72000')
        for effect in (ValueError('缺少物品表'), changed):
            with patch.object(build_db, 'build', side_effect=effect), patch.object(server.traceback, 'print_exc'):
                with self.assertRaises(HTTPError) as ctx:
                    self.post()
                self.assertEqual(ctx.exception.code, 500)
                self.assertIn('保留原静态库', json.load(ctx.exception)['error'])
                self.assertIs(self.httpd.terminal, self.old)
                self.assertFalse(self.old.stop.is_set())
                self.assertEqual(self.db.read_text(), '1.60.1.71542')
