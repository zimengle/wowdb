"""Unit & HTTP integration tests for GoldveinSync addon, GVCHAR1 codec, and character analyzer."""
import io
import json
from pathlib import Path
import re
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile

import assistant
import character
import enchants
import engine
import halls
import market
import server


class CharacterCodecTests(unittest.TestCase):
    def test_gvchar1_roundtrip_and_checksum(self):
        payload = {
            'v': 1, 'name': '测试战士', 'realm': '无限服', 'fac': 'Horde',
            'cls': 'WARRIOR', 'race': 'Scourge', 'sex': 3, 'lvl': 60, 'gold': 123456,
            'gear': {'head': {'id': 12640, 'e': 2543}},
            'bags': {'items': [[14256, 4, 0]], 'slots': 64, 'free': 20},
            'profs': {'tailoring': {'r': 300, 'm': 300, 'n': '裁缝'}},
        }
        code = character.encode_gvchar(payload)
        self.assertTrue(code.startswith('GVCHAR1.'))
        self.assertEqual(len(code.split('.')), 3)

        # Whitespace/newlines from copy-paste are ignored
        dec = character.decode_gvchar('  ' + code[:25] + '\n' + code[25:] + '  ')
        self.assertEqual(dec['name'], '测试战士')
        self.assertEqual(dec['cls'], 'WARRIOR')
        self.assertEqual(dec['race3d'], 'undead_f')
        self.assertEqual(dec['gold'], 123456)
        self.assertEqual(dec['gear']['head']['id'], 12640)

        # Corrupted checksum must be rejected
        bad_code = code[:-1] + ('0' if code[-1] != '0' else '1')
        with self.assertRaises(ValueError):
            character.decode_gvchar(bad_code)

        # Raw JSON fallback works
        dec_json = character.decode_gvchar(json.dumps(payload, ensure_ascii=False))
        self.assertEqual(dec_json['name'], '测试战士')

        # Invalid class rejected
        with self.assertRaises(ValueError):
            character.decode_gvchar({'name': 'Bad', 'cls': 'DEATHKNIGHT'})

    def test_addon_files_and_lua_structure(self):
        addon_dir = Path(__file__).resolve().parent / 'addon' / 'GoldveinSync'
        toc = addon_dir / 'GoldveinSync.toc'
        lua = addon_dir / 'GoldveinSync.lua'
        ps1 = addon_dir.parent / 'install_addon.ps1'
        self.assertTrue(toc.is_file())
        self.assertTrue(lua.is_file())
        self.assertTrue(ps1.is_file())

        toc_txt = toc.read_text(encoding='utf-8')
        self.assertIn('## Interface: 16001', toc_txt)
        self.assertIn('GoldveinSync.lua', toc_txt)
        self.assertIn('GoldveinSyncDB', toc_txt)

        # Token-order Lua comment & string stripper to verify exact block balance
        src = lua.read_text(encoding='utf-8')
        self.assertIn('4294967.296', src)
        self.assertIn('calcCooldownRem', src)
        self.assertIn('sanitizeReadyAt', src)
        cleaned = re.sub(
            r'--[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
            lambda m: '' if m.group(0).startswith('--') else '""',
            src,
        )
        opens = len(re.findall(r'\b(?:function|if|for|while)\b', cleaned))
        ends = len(re.findall(r'\bend\b', cleaned))
        self.assertGreater(opens, 100)
        self.assertEqual(opens, ends, f'Lua block mismatch: opens={opens}, ends={ends}')
        self.assertEqual(cleaned.count('('), cleaned.count(')'))
        self.assertEqual(cleaned.count('{'), cleaned.count('}'))


class CharacterAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.terminal = server.Terminal(refresh=False)
        cls.scans = market.scans()

    def test_enchant_cost_and_spec_selection(self):
        data = self.terminal.halls().ensure_ready()
        cat = self.terminal.level_catalog()
        def pick(book, spec='Arms'):
            s = next(s for s in halls.SPEC_DEFS['WARRIOR'] if s['id'] == spec)
            return enchants.recommend(data, halls.CLASS_BY_ID['WARRIOR'], s, 60, 'wrist',
                                      {'invType': 9}, cat, book, {})
        def quote(price, units=1):
            return dict(levels=[[price, units, 1, price * units]], low=price)
        # A formula teaches the enchanter. Its AH price is not the price to enchant a wrist.
        book = {16246: quote(1), 273547: quote(50000), 273539: quote(5000), 11137: quote(700)}
        row = pick(book)
        self.assertEqual((row['recEnchant']['spellId'], row['recEnchant']['cost']), (20010, 50000))
        self.assertEqual((row['valueEnchant']['spellId'], row['valueEnchant']['cost']), (13661, 700))
        self.assertEqual(pick(book, 'Protection')['recEnchant']['spellId'], 1248665)
        # A cheap listing without enough stock must not undercut a complete quote.
        book.update({16203: quote(2, 5), 16204: quote(3, 6)})
        self.assertEqual(pick(book)['recEnchant']['cost'], 50000)
        book[16203] = quote(2, 6)
        row = pick(book)
        self.assertEqual(row['valueEnchant']['spellId'], row['recEnchant']['spellId'])
        self.assertEqual((row['valueEnchant']['costSource'], row['valueEnchant']['cost']), ('materials', 30))
        self.assertIsNone(pick({16246: quote(1)})['valueEnchant'])

    def test_enchant_target_constraints_and_quest_costs(self):
        data = self.terminal.halls().ensure_ready()
        cat = self.terminal.level_catalog()
        def rec(cls, spec, slot, inv, sub=0, level=60):
            s = next(x for x in halls.SPEC_DEFS[cls] if x['id'] == spec)
            return enchants.recommend(data, halls.CLASS_BY_ID[cls], s, level, slot,
                                      dict(invType=inv, subId=sub), cat, {}, {})
        one = rec('PRIEST', 'Discipline', 'main', 13)
        self.assertNotIn(1248636, [x['spellId'] for x in [one['recEnchant'], *one['altEnchants']]])
        self.assertEqual(rec('WARRIOR', 'Protection', 'off', 14)['recEnchant']['spellId'], 1219581)
        self.assertEqual(rec('WARRIOR', 'Arms', 'hands', 10)['recEnchant']['spellId'], 1248640)
        self.assertIsNone(rec('WARRIOR', 'Arms', 'ranged', 25, 16))
        self.assertIsNone(rec('HUNTER', 'Marksmanship', 'ranged', 26, 19))
        self.assertIsNone(rec('WARRIOR', 'Arms', 'ranged', 15, 2, 35))
        self.assertIsNone(rec('PRIEST', 'Holy', 'head', 1, level=45))
        ed = data['enchantsDict']['15397']
        book = {i: {'levels': [[100, 10, 1, 1000]]} for i in (11737, 11754, 11951, 11563)}
        price = enchants._quote(ed, cat, book, {})
        self.assertEqual(price['questCash'], 300200)
        self.assertIsNone(price['cost'])
        self.assertEqual([x['qty'] for x in price['materials'] if x['bound']], [4, 4])

    def test_all_specs_and_already_enchanted_slots(self):
        raw = dict(v=1, name='附魔检查', lvl=60, cls='PRIEST', race='Human',
                   gear=dict(main={'id': 944}, off={'id': 11904}, wrist={'id': 13400, 'e': 98765},
                             neck={'id': 22340}, head={'id': 12640}))
        with patch.object(self.terminal, 'book', return_value={}), patch.object(self.terminal, 'analyze', return_value=()):
            for cls, specs in halls.SPEC_DEFS.items():
                for spec in specs:
                    with self.subTest(cls=cls, spec=spec['id']):
                        profile = self.terminal.analyze_character(dict(raw={**raw, 'cls': cls}, spec=spec['id'],
                                                                       stage='lv50', key='5/PvE//Horde', ts=1))
                        audit = profile['gearRecs']['enchants']
                        missing = {e['slot']: e for e in audit['items'] if e['status'] == 'missing'}
                        self.assertEqual(set(missing), {'head', 'neck', 'main'})
                        self.assertEqual(audit['missingCount'], 3)
                        self.assertTrue(missing['neck']['recEnchant']['effect'])
                        self.assertIsNone(missing['neck']['valueEnchant'])

    def test_blinding_powder_is_not_vendor_income(self):
        raw = character.encode_gvchar(dict(v=1, name='测试', cls='ROGUE', race='Orc',
                                           lvl=60, gold=1000000, bags=dict(items=[[5530, 20, 0]])))
        book = {5530: dict(id=5530, name='致盲粉', sell=125, sellSource='游戏缓存',
                           levels=[[14, 100, 1, 1400]], low=14, units=100, lots=1, median=14)}
        stale = dict(kind='vendor', vendor=True, id=5530, cost=1400, profit=11100, qty=100)
        with patch.object(self.terminal, 'book', return_value=book), \
                patch.object(self.terminal, 'analyze', return_value=(stale,)):
            res = self.terminal.analyze_character(dict(raw=raw, key='5/PvE//Horde', ts=1))
            tip = self.terminal.route('/api/tooltip', dict(id='5530', key='5/PvE//Horde', ts='1'))
        row = res['assets']['items'][0]
        self.assertEqual((row['sellUnit'], row['suggestTag'], row['totalVal']), (0, 'ah', 266))
        self.assertFalse(res['goldRecs']['bagLiquidateOps']['vendorBetter'])
        self.assertFalse(res['goldRecs']['budgetFlips'])
        self.assertTrue(tip['noVendorValue'])
        self.assertEqual(tip['sell'], 0)
        item = self.terminal.encyclopedia().detail('item', '5530')['item']
        self.assertEqual((item['sell'], item['buy']), (0, 500))

    def test_sample_analysis_and_shared_cooldown_propagation(self):
        code = character.make_sample_gvchar(self.terminal.halls())
        res = self.terminal.analyze_character({'raw': code})

        self.assertEqual(res['profile']['name'], '铁血战魂')
        self.assertEqual(res['profile']['cls'], 'WARRIOR')
        self.assertEqual(res['profile']['race3d'], 'orc_m')
        self.assertTrue(res['talents']['gif2'].startswith('GIF2.Warrior.'))
        self.assertGreater(res['assets']['totalNetWorth'], res['assets']['cashGold'])
        self.assertGreater(res['assets']['junkVendorVal'], 0)

        # Shared 23h elemental transmute CD: 17563 is on CD -> ALL cat_82800s must be on CD!
        elem_cds = [c for c in res['cooldowns']['items'] if c['cdGroup'] == 'cat_82800s']
        self.assertTrue(len(elem_cds) >= 1)
        for c in elem_cds:
            self.assertFalse(c['ready'], f'{c["name"]} should inherit shared 23h CD!')
            self.assertGreater(c['remSec'], 0)

        # Mooncloth is ready & materials owned
        mc = next(c for c in res['cooldowns']['items'] if c['id'] == 18560)
        self.assertTrue(mc['ready'])
        self.assertTrue(mc['matsOwned'])

        # Gear upgrade recommendations & enchant audit populated
        self.assertGreater(res['gearRecs']['totalSlots'], 10)
        self.assertGreater(res['gearRecs']['enchants']['missingCount'], 0)

        # Spec & stage override works
        res_prot = self.terminal.analyze_character({'raw': code, 'spec': 'Protection', 'stage': 'pre'})
        self.assertEqual(res_prot['profile']['activeSpec'], 'Protection')
        self.assertEqual(res_prot['gearRecs']['stage'], 'pre')

    def test_salt_shaker_leatherworking_cd(self):
        now_ts = int(time.time())
        raw = character.encode_gvchar({
            'v': 1, 'name': '制皮小号', 'realm': '无限服', 'fac': 'Alliance',
            'cls': 'ROGUE', 'race': 'NightElf', 'sex': 3, 'lvl': 60, 'gold': 500000,
            'profs': {'leatherworking': {'r': 300, 'm': 300, 'n': '制皮'}},
            'bags': {'items': [[8150, 3, 0], [15846, 1, 1]], 'slots': 64, 'free': 40},
            'cds': [{'k': 'i', 'id': 15846, 'n': '筛盐器', 'prof': 'leatherworking', 'known': 1, 'readyAt': 0, 'dur': 259200}],
        })
        res = self.terminal.analyze_character({'raw': raw})
        self.assertEqual(res['profile']['race3d'], 'nightelf_f')
        ss = next(c for c in res['cooldowns']['items'] if c['kind'] == 'i' and c['id'] == 15846)
        self.assertTrue(ss['ready'])
        self.assertTrue(ss['matsOwned'])
        self.assertEqual(ss['outputId'], 15409)

    def use_cooldown_quotes(self):
        # Both scenarios require profitable Mooncloth and Legion Stone, even before the first scan.
        prices = {14256: 10000, 14342: 90000, 248819: 10000, 251291: 10000, 251290: 120000}
        book = {i: dict(id=i, low=p, units=20, lots=1, median=p, levels=[[p, 20, 1, p * 20]])
                for i, p in prices.items()}
        for mock in (patch.object(market, 'scans', return_value=[
                dict(key='qd/PvE//Horde', ahMarket='normal-horde', observedAt=1)]),
                     patch.object(self.terminal, 'book', return_value=book),
                     patch.object(self.terminal, 'analyze', return_value=())):
            mock.start()
            self.addCleanup(mock.stop)

    def test_personal_assistant_sessions_and_roadmap(self):
        self.use_cooldown_quotes()
        code = character.make_sample_gvchar(self.terminal.halls())
        for goal in ('gold', 'gear', 'balanced'):
            for hrs in (0.5, 2.0, 4.0):
                plan = self.terminal.char_assistant({
                    'raw': code, 'hours': hrs, 'goal': goal, 'playstyle': 'any', 'useCash': True, 'daysPerWeek': 5,
                })
                ss = plan['session']
                rm = plan['roadmap']
                self.assertGreater(len(ss['blocks']), 0)
                self.assertLessEqual(ss['plannedMin'], ss['totalMin'])
                prev_end = 0
                for b in ss['blocks']:
                    self.assertEqual(b['startMin'], prev_end)
                    self.assertEqual(b['endMin'] - b['startMin'], b['durationMin'])
                    prev_end = b['endMin']
                self.assertEqual(len(rm['horizons']), 4)
                self.assertEqual(len(rm['stages']), 3)
                self.assertGreater(rm['weeklyCdGold'], 0)

        # Solo mode must never schedule raid or 5-man dungeon blocks
        solo_plan = self.terminal.char_assistant({
            'raw': code, 'hours': 3.0, 'goal': 'gear', 'playstyle': 'solo', 'useCash': False,
        })
        for b in solo_plan['session']['blocks']:
            self.assertNotIn(b['kind'], ('raid', 'dungeon', 'enchant', 'buy_gear'))

        # Low-level character in gear mode prioritizes leveling
        low_raw = character.encode_gvchar({
            'v': 1, 'name': '练级小号', 'realm': '无限服', 'fac': 'Alliance',
            'cls': 'MAGE', 'race': 'Gnome', 'sex': 3, 'lvl': 38, 'rested': 42000, 'gold': 250000,
            'profs': {'tailoring': {'r': 185, 'm': 225, 'n': '裁缝'}},
        })
        low_plan = self.terminal.char_assistant({'raw': low_raw, 'hours': 2.0, 'goal': 'gear'})
        self.assertTrue(any(b['kind'] == 'leveling' for b in low_plan['session']['blocks']))

    def test_on_cooldown_and_unlearned_cds_never_scheduled(self):
        self.use_cooldown_quotes()
        now_ts = int(time.time())
        raw = character.encode_gvchar({
            'v': 1, 'name': '冷却测试号', 'realm': '无限服', 'fac': 'Alliance',
            'cls': 'PRIEST', 'race': 'Human', 'sex': 3, 'lvl': 60, 'gold': 5000000,
            'profs': {
                'tailoring': {'r': 300, 'm': 300, 'n': '裁缝'},
                'alchemy': {'r': 300, 'm': 300, 'n': '炼金术'},
            },
            'recipes': {
                'tailoring': [18560],
                'alchemy': [17187, 1317279],
            },
            'bags': {'items': [[14256, 6, 0], [12359, 4, 0], [12363, 2, 0], [248819, 2, 0], [251291, 2, 0], [12808, 3, 0]], 'slots': 80, 'free': 40},
            'cds': [
                {'k': 's', 'id': 11479,   'n': '点铁成金',    'prof': 'alchemy',   'known': 0, 'readyAt': 0,              'dur': 3600},
                {'k': 's', 'id': 18560,   'n': '月布',        'prof': 'tailoring', 'known': 1, 'readyAt': now_ts + 200000, 'dur': 342000},
                {'k': 's', 'id': 17187,   'n': '转化：奥金',  'prof': 'alchemy',   'known': 1, 'readyAt': now_ts + 100000, 'dur': 169200},
                {'k': 's', 'id': 1317279, 'n': '转化：军团石', 'prof': 'alchemy',  'known': 1, 'readyAt': now_ts + 100000, 'dur': 169200},
                {'k': 's', 'id': 17563,   'n': '转化：死灵化水', 'prof': 'alchemy', 'known': 0, 'readyAt': now_ts + 100000, 'dur': 169200},
            ],
        })
        ana = self.terminal.analyze_character({'raw': raw})
        self.assertEqual(ana['cooldowns']['readyCount'], 0)
        blocked = {18560, 17187, 1317279, 17563, 11479}
        for op in ana['goldRecs']['bagCraftOps']:
            self.assertNotIn(op['spell'], blocked)
        for op in ana['goldRecs']['profCraftKnown']:
            self.assertNotIn(op['spell'], blocked)

        plan = self.terminal.char_assistant({'raw': raw, 'hours': 2.0, 'goal': 'gold'})
        self.assertIn('月布', plan['session']['cdNotice'])
        self.assertIn('转化：军团石', plan['session']['cdNotice'])
        for b in plan['session']['blocks']:
            self.assertNotEqual(b['kind'], 'cd')
            for st in b['steps']:
                for forbidden in ('月布', '军团石锭', '奥金锭', '点铁成金'):
                    self.assertNotIn(forbidden, st['text'])

    def test_cooldown_32bit_gettime_wrap_repair(self):
        now_ts = int(time.time())
        wrap = character.WOW_GETTIME_WRAP_SEC
        raw = character.encode_gvchar({
            'v': 1, 'ver': '1.0.0', 'at': now_ts, 'name': '回绕测试号', 'realm': '无限服', 'fac': 'Horde',
            'cls': 'SHAMAN', 'race': 'Troll', 'sex': 2, 'lvl': 60, 'gold': 100000,
            'profs': {
                'tailoring': {'r': 300, 'm': 300, 'n': '裁缝'},
                'alchemy': {'r': 300, 'm': 300, 'n': '炼金术'},
            },
            'recipes': {'tailoring': [18560], 'alchemy': [17187, 11479]},
            'cds': [
                # Mooncloth (~2d 20h remaining) corrupted by +2^32/1000s (~52d 13h) and rem-as-dur
                {'k': 's', 'id': 18560, 'n': '月布', 'prof': 'tailoring', 'known': 1,
                 'readyAt': now_ts + 244880 + wrap, 'dur': 260303},
                # Already-expired 1h CD corrupted by +2^32/1000s (~49d 16h)
                {'k': 's', 'id': 11479, 'n': '点铁成金', 'prof': 'alchemy', 'known': 1,
                 'readyAt': now_ts - 1400 + wrap, 'dur': 3600},
                # Normal non-wrapped CD (~1d 3h remaining) must stay intact
                {'k': 's', 'id': 17187, 'n': '转化：奥金', 'prof': 'alchemy', 'known': 1,
                 'readyAt': now_ts + 98000, 'dur': 169200},
            ],
        })
        ana = self.terminal.analyze_character({'raw': raw})
        by_id = {c['id']: c for c in ana['cooldowns']['items'] if c['kind'] == 's'}

        mc = by_id[18560]
        self.assertFalse(mc['ready'])
        self.assertAlmostEqual(mc['remSec'], 244880, delta=5)
        self.assertEqual(mc['dur'], 342000)

        iron = by_id[11479]
        self.assertTrue(iron['ready'])
        self.assertEqual(iron['remSec'], 0)

        arc = by_id[17187]
        self.assertFalse(arc['ready'])
        self.assertAlmostEqual(arc['remSec'], 98000, delta=5)

    def test_http_endpoints_and_zip_download(self):
        srv = server.LocalServer(('127.0.0.1', 0), server.Handler)
        srv.terminal = self.terminal
        port = srv.server_port
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            base = f'http://127.0.0.1:{port}'
            # 1. GET /api/char/sample
            with urlopen(f'{base}/api/char/sample', timeout=10) as r:
                sample = json.loads(r.read().decode('utf-8'))
            self.assertTrue(sample['code'].startswith('GVCHAR1.'))

            # 2. GET /api/char/addon-info
            with urlopen(f'{base}/api/char/addon-info', timeout=10) as r:
                ainfo = json.loads(r.read().decode('utf-8'))
            self.assertEqual(ainfo['name'], 'GoldveinSync')

            # 3. GET /api/char/download-addon -> valid zip
            with urlopen(f'{base}/api/char/download-addon', timeout=10) as r:
                self.assertEqual(r.headers.get('Content-Type'), 'application/zip')
                zbytes = r.read()
            with zipfile.ZipFile(io.BytesIO(zbytes), 'r') as zf:
                names = set(zf.namelist())
                self.assertIn('GoldveinSync/GoldveinSync.toc', names)
                self.assertIn('GoldveinSync/GoldveinSync.lua', names)

            # 4. POST /api/char/analyze -> 200 OK
            req = Request(
                f'{base}/api/char/analyze',
                data=json.dumps({'raw': sample['code']}).encode('utf-8'),
                headers={
                    'Content-Type': 'application/json',
                    'Origin': base,
                    'X-Goldvein-Prefs': '1',
                },
                method='POST',
            )
            with urlopen(req, timeout=15) as r:
                ana = json.loads(r.read().decode('utf-8'))
            self.assertEqual(ana['profile']['name'], '铁血战魂')
            self.assertTrue(ana['statAudit']['available'])
            self.assertGreaterEqual(len(ana['statAudit']['items']), 5)

            # 5. POST /api/char/assistant -> 200 OK
            ast_req = Request(
                f'{base}/api/char/assistant',
                data=json.dumps({'raw': sample['code'], 'hours': 2, 'goal': 'balanced'}).encode('utf-8'),
                headers={
                    'Content-Type': 'application/json',
                    'Origin': base,
                    'X-Goldvein-Prefs': '1',
                },
                method='POST',
            )
            with urlopen(ast_req, timeout=15) as r:
                ast_res = json.loads(r.read().decode('utf-8'))
            self.assertEqual(ast_res['params']['goal'], 'balanced')
            self.assertGreater(len(ast_res['session']['blocks']), 0)
            self.assertEqual(len(ast_res['roadmap']['stages']), 3)

            # 6. POST /api/char/analyze with corrupted checksum -> 400
            bad_req = Request(
                f'{base}/api/char/analyze',
                data=json.dumps({'raw': sample['code'][:-2] + '00'}).encode('utf-8'),
                headers={
                    'Content-Type': 'application/json',
                    'Origin': base,
                    'X-Goldvein-Prefs': '1',
                },
                method='POST',
            )
            with self.assertRaises(HTTPError) as ctx:
                urlopen(bad_req, timeout=10)
            self.assertEqual(ctx.exception.code, 400)

            # 6. POST /api/char/analyze without header -> 403
            no_hdr = Request(
                f'{base}/api/char/analyze',
                data=json.dumps({'raw': sample['code']}).encode('utf-8'),
                headers={'Content-Type': 'application/json', 'Origin': base},
                method='POST',
            )
            with self.assertRaises(HTTPError) as ctx2:
                urlopen(no_hdr, timeout=10)
            self.assertEqual(ctx2.exception.code, 403)
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=5)

    def test_stat_priority_and_thresholds_all_specs(self):
        code = character.make_sample_gvchar(self.terminal.halls())
        arms = self.terminal.analyze_character({'raw': code, 'spec': 'Arms'})
        sa = arms['statAudit']
        self.assertTrue(sa['available'])
        self.assertTrue(sa['isMaxLevel'])
        self.assertEqual([x['key'] for x in sa['items'][:3]], ['hitP', 'critP', 'str'])
        by_k = {x['key']: x for x in sa['items']}
        # Blackhand's Breadth has 1% passive crit + 5% on-use crit; only passive 1% should count (9.0%, not 14.0%)
        self.assertAlmostEqual(by_k['critP']['cur'], 9.0, places=1)
        self.assertEqual(by_k['hitP']['status'], 'met')
        self.assertEqual(by_k['critP']['status'], 'met')
        self.assertEqual(by_k['str']['status'], 'met')
        self.assertEqual(by_k['ap']['status'], 'short')

        # Switching sample Arms Warrior to Protection should flag tank core stats as short
        prot = self.terminal.analyze_character({'raw': code, 'spec': 'Protection'})
        psa = prot['statAudit']
        self.assertEqual([x['key'] for x in psa['items'][:3]], ['def', 'sta', 'armor'])
        self.assertEqual(psa['overallStatus'], 'short')
        self.assertTrue(any('防御技能' in h for h in prot['goldRecs']['summary']['headlines']))

        # Expertise (stat 37) must NOT inflate hitP; caster merges generic hit/crit into shitP/scritP
        raw_caster = dict(
            v=1, name='法系测试', lvl=45, cls='MAGE', race='Human',
            gear=dict(
                head={'id': 22267},      # 织法者头巾: +1% hit (stat 31), +33 sp
                chest={'id': 14152},     # 大法师之袍: +1% crit (stat 32), +40 sp
                trinket1={'id': 13968},  # 比斯巨兽之眼: passive +1% scrit, on-use +7% shit (must skip on-use)
                legs={'id': 13498},      # 手工精制护腿: +10 expertise (stat 37, must NOT count as hit)
            ),
        )
        with patch.object(self.terminal, 'book', return_value={}), patch.object(self.terminal, 'analyze', return_value=()):
            mage = self.terminal.analyze_character({'raw': raw_caster, 'spec': 'Fire', 'key': '5/PvE//Horde', 'ts': 1})
            msa = mage['statAudit']
            self.assertFalse(msa['isMaxLevel'])
            m_by_k = {x['key']: x for x in msa['items']}
            self.assertAlmostEqual(m_by_k['shitP']['cur'], 1.0, places=1)
            self.assertAlmostEqual(m_by_k['scritP']['cur'], 2.0, places=1)
            self.assertEqual(m_by_k['spTotal']['cur'], 73)

            # Verify every single one of the 28 specs across all 9 classes produces ordered thresholds & conversions
            for cls, specs in halls.SPEC_DEFS.items():
                for spec in specs:
                    with self.subTest(cls=cls, spec=spec['id']):
                        out = self.terminal.analyze_character({
                            'raw': {**raw_caster, 'cls': cls, 'lvl': 60},
                            'spec': spec['id'], 'key': '5/PvE//Horde', 'ts': 1,
                        })
                        st = out['statAudit']
                        self.assertTrue(st['available'])
                        self.assertGreaterEqual(st['totalCount'], 4)
                        self.assertGreater(st['sampleCount'], 0)
                        self.assertEqual([x['priority'] for x in st['items']], list(range(1, len(st['items']) + 1)))
                        self.assertTrue(all(x['status'] in ('met', 'close', 'short') for x in st['items']))
                        conv = st['conversions']
                        self.assertEqual([c['key'] for c in conv['primary']], ['str', 'agi', 'sta', 'int', 'spi'])
                        self.assertTrue(all(len(c['effects']) >= 1 for c in conv['primary']))
                        self.assertGreaterEqual(len(conv['ratings']), 3)

            # Spot-check class/spec conversion specifics & active talent rank scaling
            ret_trees = self.terminal.halls().talents_class('PALADIN')['trees']
            champ_node = next(nd for nd in ret_trees[2]['nodes'] if nd['name'] == '光芒勇士')
            ret_out = self.terminal.analyze_character({
                'raw': {
                    **raw_caster, 'cls': 'PALADIN', 'lvl': 60,
                    'talents': [[3, champ_node['row'], champ_node['col'], 3, champ_node.get('spid') or 0]],
                },
                'spec': 'Retribution', 'key': '5/PvE//Horde', 'ts': 1,
            })
            ret_int = next(c for c in ret_out['statAudit']['conversions']['primary'] if c['key'] == 'int')
            self.assertTrue(any('29.5智=1%' in ef for ef in ret_int['effects']))
            champ_tal = next(t for t in ret_int['talents'] if t['name'] == '光芒勇士')
            self.assertTrue(champ_tal['active'])
            self.assertIn('+0.36 法伤', champ_tal['text'])

            enh_out = self.terminal.analyze_character({
                'raw': {**raw_caster, 'cls': 'SHAMAN', 'lvl': 60},
                'spec': 'Enhancement', 'key': '5/PvE//Horde', 'ts': 1,
            })
            enh_int = next(c for c in enh_out['statAudit']['conversions']['primary'] if c['key'] == 'int')
            self.assertTrue(any(t['name'] == '聪慧' and '+1.50' in t['text'] for t in enh_int['talents']))

            cat_out = self.terminal.analyze_character({
                'raw': {**raw_caster, 'cls': 'DRUID', 'lvl': 60},
                'spec': 'Feral', 'key': '5/PvE//Horde', 'ts': 1,
            })
            bear_out = self.terminal.analyze_character({
                'raw': {**raw_caster, 'cls': 'DRUID', 'lvl': 60},
                'spec': 'Guardian', 'key': '5/PvE//Horde', 'ts': 1,
            })
            cat_agi = next(c for c in cat_out['statAudit']['conversions']['primary'] if c['key'] == 'agi')
            bear_agi = next(c for c in bear_out['statAudit']['conversions']['primary'] if c['key'] == 'agi')
            self.assertTrue(any('+1 近战攻强' in ef for ef in cat_agi['effects']))
            self.assertTrue(any('熊形态不加攻强' in ef for ef in bear_agi['effects']))


if __name__ == '__main__':
    unittest.main()
