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

    def post(self, origin=None, header='1', body=b'', endpoint='/api/sync-db'):
        request = Request(self.url + endpoint, data=body,
                          headers={'Origin': origin or self.url, 'X-Goldvein-Sync': header})
        with self.client.open(request, timeout=5) as response:
            return json.load(response)

    def test_raid_update_is_guarded_and_coalesced(self):
        endpoint = '/api/update-raid-prices'
        event = threading.Event()
        with patch.object(server.update_raid_prices, 'update', side_effect=lambda _: event.wait(4)) as fetch, \
                patch.object(self.old.raid_prices, 'refresh') as refresh:
            for opts, code in [({'origin': 'https://example.org'}, 403), ({'header': ''}, 403),
                               ({'body': b'custom URL'}, 400)]:
                with self.assertRaises(HTTPError) as ctx:
                    self.post(endpoint=endpoint, **opts)
                self.assertEqual(ctx.exception.code, code)
                ctx.exception.close()
            fetch.assert_not_called()
            try:
                self.assertTrue(self.post(endpoint=endpoint)['running'])
                self.assertTrue(self.post(endpoint=endpoint)['running'])
            finally:
                event.set()
            self.assertTrue(self.httpd.raid_lock.acquire(timeout=4))
            self.httpd.raid_lock.release()
            fetch.assert_called_once()
            refresh.assert_called_once()

    def test_tips_sync_after_manual_price_update(self):
        self.httpd.sync_tips = True
        with patch.object(server.update_raid_prices, 'update'), \
                patch.object(self.old.raid_prices, 'refresh'), \
                patch.object(self.old, 'encyclopedia', return_value='encyclopedia'), \
                patch.object(self.old, 'halls', return_value='halls'), \
                patch.object(server.sync_tips, 'install') as install:
            self.assertTrue(self.post(endpoint='/api/update-raid-prices')['tips'])
            self.assertTrue(self.httpd.raid_lock.acquire(timeout=4))
            self.httpd.raid_lock.release()
            install.assert_called_once_with(self.old.raid_prices.quotes, self.old.raid_prices.sources,
                                            'encyclopedia', 'halls')

    def test_start_with_existing_read_only_service(self):
        with patch('sys.argv', ['server.py', '--port', str(self.httpd.server_port), '--sync-tips']), \
                patch.object(self.old, 'route', return_value={'scans': []}), \
                patch.object(server.sync_tips, 'sync_once') as sync:
            server.main()
            sync.assert_called_once_with()

    def test_dual_mode_ah_local_and_online(self):
        self.httpd.sync_tips = True
        with market.closing(market.connect()) as db, db:
            local_meta = dict(key='5/PvE//Horde', ruleset='PvE', faction='Horde', observedAt='1700000100', source='replicate')
            web_meta = dict(key='qd/PvE//Horde', ruleset='PvE', faction='Horde', ahMarket='normal-horde', observedAt='1700000200', source='千岛')
            db.execute('INSERT INTO scans VALUES(?,?,?,?)', (local_meta['key'], 1700000100, json.dumps(local_meta), b''))
            db.execute('INSERT INTO scans VALUES(?,?,?,?)', (web_meta['key'], 1700000200, json.dumps(web_meta), b''))
        with patch.object(self.old.monitor, 'poll', return_value=[]) as local, \
                patch.object(server.ah_prices, 'update', return_value=(1, [])) as fetch, \
                patch.object(self.httpd, 'write_tips') as install:
            self.old.refresh(True)
            state = self.old.route('/api/state', {})
            self.assertEqual([s['key'] for s in state['scans']], ['qd/PvE//Horde', '5/PvE//Horde'])
            self.post(endpoint='/api/update-ah-prices')
            self.assertTrue(self.httpd.ah_lock.acquire(timeout=4))
            self.httpd.ah_lock.release()
            self.assertFalse(self.httpd.ah_error)
            local.assert_called_once()
            fetch.assert_called_once()
            install.assert_called_once()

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
