"""python -m unittest -v test_terminal (no writes to production files)."""
import json
import sqlite3
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from unittest.mock import patch

import engine
import item_prices
import leveling
import market
import server


def levels(*pairs):
    return [[price,qty,1,price*qty] for price,qty in pairs]


ZERO_TIME = dict(engine.DEFAULTS, hourlyGold=0)


class TradingTests(unittest.TestCase):
    def test_vendor_flags_and_hotfix_precedence(self):
        def sparse(flags):
            fixed = bytearray(301)
            struct.pack_into('<I', fixed, 180, 125)
            struct.pack_into('<I', fixed, 204, flags)
            return b'\0\0\0\0item\0' + fixed

        yes, no = sparse(0x6004), sparse(0x7004)
        base = item_prices.base_no_vendor_ids([(11, [0, yes]), (12, [0, no]), (13, [0, no])])
        self.assertEqual(base, {12, 13})
        table = item_prices.ITEM_SPARSE_HASH
        patches = [(table, 11, 1, no), (table, 12, 1, yes),
                   (table, 13, 1, yes), (table, 13, 2, b''), (table, 14, 1, no),
                   (table, 15, 1, no[:42]), (table + 1, 16, 1, no)]
        with patch.object(item_prices, '_base_ids', return_value=base), \
                patch.object(item_prices, 'dbc_records', return_value=patches):
            self.assertEqual(item_prices.no_vendor_ids.__wrapped__(), {11, 13, 14})

    def test_no_vendor_value_across_cached_and_missing_quotes(self):
        catalog = {i: dict(name=str(i), sell_price_copper=125) for i in (5530, 1, 2)}
        with tempfile.TemporaryDirectory() as folder, patch.object(market, 'HISTORY', Path(folder)/'test.db'):
            market.initialize()
            for stamp, price in enumerate(('', '125', 125)):
                payload = {str(i): dict(id=i, cls='15', category='', name='', quality='1',
                                          variants=[], sell=q) for i, q in [(5530, price), (1, 0), (2, '')]}
                with market.connect() as db:
                    db.execute('INSERT INTO scans VALUES (?,?,?,?)',
                               ('A', stamp, '{}', zlib.compress(json.dumps(payload).encode())))
                db.close()
                book = market.load('A', stamp, catalog)
                self.assertTrue(book[5530]['noVendorValue'])
                self.assertEqual([book[i]['sell'] for i in (5530, 1, 2)], [0, 0, 125])
                self.assertEqual(book[1]['sellSource'], '游戏缓存')
        cat = leveling.Catalog.__new__(leveling.Catalog)
        cat.db_items = catalog
        cat.items_meta = {i: dict(sellPriceCopper=125) for i in catalog}
        self.assertEqual(cat.item_sell(5530), 0)
        self.assertEqual(cat.item_sell(1, book), 0)
        self.assertEqual(cat.item_sell(1, {1: dict(sell=0, sellSource='wowdb')}), 125)
        self.assertEqual(leveling._output_recovery(cat, dict(kind='item', output=5530),
                                                   30, {}, {}, 'net_vendor'), (0, 'none'))
        self.assertEqual(engine.craft_economics([], 1, 1, book, catalog, {})['vendorRev'], 0)

    def test_blinding_powder_only_exits_through_ah(self):
        powder = dict(id=5530, name='致盲粉', cls=15, levels=levels((14, 1), (80, 100)),
                      low=14, q1=80, lots=20, units=101, sell=125, sellSource='游戏缓存',
                      variants=[], history=[], maxStack=20)
        book = {5530: powder}
        catalog = {5530: dict(name='致盲粉', class_id=15, sell_price_copper=125, max_stack=20)}
        recipe = dict(spell=6510, output=5530, mats=[(3818, 1)], prof='毒药', skill=170,
                      yieldMin=3, cd=0, cdGroup='')
        offers = {3818: (1, 10)}
        self.assertIsNone(engine.vendor_trade(powder, 10000, ZERO_TIME))
        self.assertIsNone(engine.craft_plan(recipe, {}, catalog, offers, ZERO_TIME, 10000))
        craft = engine.craft_plan(recipe, book, catalog, offers, ZERO_TIME, 10000)
        flip = engine.flip_trade(powder, 10000, ZERO_TIME)
        for p in (craft, flip):
            self.assertGreater(p['profit'], 0)
            self.assertFalse(p['vendor'])
            self.assertNotIn('floor', p)
            self.assertNotIn('altVendor', p)
        ec = engine.craft_economics(recipe['mats'], 5530, 3, book, catalog, offers)
        self.assertEqual((ec['exit'], ec['vendorRev'], ec['vendorProfit']), ('ah', 0, None))
        self.assertEqual(engine.craft_economics(recipe['mats'], 5530, 3, {}, catalog, offers)['exit'], 'none')

    def test_depth_and_pack_boundaries(self):
        book = levels((12,2),(18,4),(40,5))
        self.assertEqual(engine.buy(book,4), (60,4,60,0))
        self.assertIsNone(engine.buy(book,12))
        for quantity in range(1,19):
            result = engine.buy(book,quantity,(5,86))
            expect = min((engine.ah_cost(book,k) if k else 0) + 86*((quantity-k+4)//5)
                         for k in range(min(quantity,11)+1))
            self.assertEqual(result[0], expect)
        # Telescoping offset invariant with fractional unit prices (100c for 3 units).
        frac = [[100/3, 3, 1, 100], [50, 4, 1, 200]]
        for a in range(1, 6):
            for b in range(1, 8 - a):
                self.assertEqual(engine.ah_cost(frac, a) + engine.ah_cost(frac, b, a),
                                 engine.ah_cost(frac, a + b))
        # Single-pass buy() must match brute-force even with fractional ceilings and offsets.
        frac_book = [[2/3, 3, 1, 2], [10/3, 30, 1, 100], [5, 10, 1, 50]]
        for pack, price in ((1, 1), (1, 3), (1, 4), (2, 7), (5, 17), (5, 25)):
            for offset in (0, 1, 2, 3, 5, 32):
                for qty in (1, 2, 3, 5, 7, 10, 15, 45):
                    got = engine.buy(frac_book, qty, (pack, price), offset)
                    packs = (qty + pack - 1) // pack
                    expect = (packs * price, 0, 0, packs * pack)
                    for bundles in range(packs - 1, -1, -1):
                        n = qty - bundles * pack
                        paid = engine.ah_cost(frac_book, n, offset)
                        if paid is None:
                            break
                        expect = min(expect, (paid + bundles * price, n, paid, bundles * pack))
                    self.assertEqual(got, expect, (pack, price, offset, qty))

    def test_budget_and_fee(self):
        r = dict(id=1,levels=levels((100,2),(120,4),(300,40)), sell=150, sellSource='wowdb',
                 lots=20,units=46,q1=300,low=100,history=[])
        p = engine.vendor_trade(r,325,ZERO_TIME)
        self.assertEqual((p['cost'],p['profit'],p['qty']),(320,130,3))
        # Flip dominated by vendor (119 * 0.95 = 113 <= sell 150) is rejected.
        loose = dict(ZERO_TIME, flipShare=5, minFlipRoi=0)
        self.assertIsNone(engine.flip_trade(r,300,loose))
        r['sell'] = 50
        self.assertIsNone(engine.flip_trade(r,199,loose))
        p = engine.flip_trade(r,300,loose)
        self.assertEqual((p['cost'],p['target'],p['profit']),(200,119,26))
        self.assertEqual(p['stress'],-9)
        # Default minFlipRoi=15 rejects 13% ROI thin flip.
        self.assertIsNone(engine.flip_trade(r,300,dict(ZERO_TIME, flipShare=5)))
        # Relist deposit reduces net and drops unprofitable flips.
        pd1 = engine.flip_trade(r,300,dict(loose, deposit=20, relists=1))
        self.assertEqual((pd1['deposit1'], pd1['profit']), (20, 6))
        self.assertIsNone(engine.flip_trade(r,300,dict(loose, deposit=20, relists=2)))
        # Flip whose net after relist deposit drops to/below direct vendor sell is rejected.
        r_dep = dict(id=9,levels=levels((50,1),(110,40)), sell=95, sellSource='游戏缓存',
                     lots=20,units=41,q1=110,low=50,history=[])
        self.assertIsNotNone(engine.flip_trade(r_dep, 200, loose))  # 109*0.95=103 > 95
        self.assertIsNone(engine.flip_trade(r_dep, 200, dict(loose, deposit=20, relists=1)))  # 103-19=84 <= 95
        # Thin supporting next wall (1 < qty 2) rejected.
        thin = dict(r, levels=levels((100,2),(120,1),(300,43)))
        self.assertIsNone(engine.flip_trade(thin,300,loose))
        # Craft-cost ceiling caps flip target.
        self.assertIsNone(engine.flip_trade(r,300,loose,craft_caps={1:95}))
        r['history']=[[4,103],[3,98],[2,114]]
        self.assertIsNone(engine.flip_trade(r,300,loose))

    def test_subcraft_depth_and_opportunity_cost(self):
        # Raw ore #1: 2 units at 10c, 10 units at 50c.
        # Bar #2 crafted from 2 ore #1; AH bar #2 is 200c (or 40c when liquid).
        # Final #3 needs 1 ore #1 + 1 bar #2 (total 3 ore #1 -> 10+10+50 = 70c, NOT 10+20+10=40c!).
        r_bar = dict(spell=10,output=2,mats=[(1,2)],prof='锻造',skill=1,yieldMin=1,cd=0,cdGroup='',castSec=3)
        r_fin = dict(spell=11,output=3,mats=[(1,1),(2,1)],prof='锻造',skill=1,yieldMin=1,cd=0,cdGroup='',castSec=5.125)
        book = {
            1: dict(id=1,name='矿',cls=7,levels=levels((10,2),(50,10)),low=10,q1=50,lots=10,units=12,sell=0,variants=[],history=[]),
            2: dict(id=2,name='锭',cls=7,levels=levels((200,50)),low=200,q1=200,lots=20,units=50,sell=0,variants=[],history=[]),
            3: dict(id=3,name='件',cls=7,levels=levels((150,50)),low=150,q1=150,lots=20,units=50,sell=0,variants=[],history=[]),
        }
        cfg = dict(ZERO_TIME, subcraft='same', batches=1)
        plans = engine.analyze(book, {}, [r_bar, r_fin], {}, cfg)
        fin = next(p for p in plans if p['id']==3 and p['kind']=='craft')
        self.assertEqual((fin['castSec'], fin['castEstimated']), (5.125, False))
        self.assertEqual(fin['subcrafts'][0]['castSec'], 3)
        self.assertEqual(fin['cost'], 70)
        self.assertEqual(sum(m['cost'] for m in fin['mats']), 70)
        self.assertEqual(sum(m['cost'] for m in fin['rawMats']), 70)
        # Selling bar #2 directly at 199*0.95=189 beats final #3 net 149*0.95=141 -> flagged!
        self.assertTrue(fin['sellIntermediate'])
        self.assertLess(fin['valueAdd'], 0)

    def test_gear_vendor_offah_and_portfolio(self):
        # Fixed-stat gear #4 allowed when craftGear=1; random suffix rejected.
        # Off-AH #5 craft-to-vendor allowed when profitable.
        # Two shared-CD recipes #6 and #7 -> only one picked in portfolio.
        book = {
            1: dict(id=1,name='布',cls=7,levels=levels((100,20)),low=100,q1=100,lots=20,units=20,sell=10,sellSource='游戏缓存',variants=[],history=[],maxStack=20),
            4: dict(id=4,name='好披风',cls=4,levels=levels((500,20)),low=500,q1=500,lots=10,units=20,sell=10,sellSource='游戏缓存',variants=[['好披风',10,500]],history=[],maxStack=1),
            6: dict(id=6,name='转化A',cls=7,levels=levels((1000,100)),low=1000,q1=1000,lots=30,units=100,sell=10,sellSource='游戏缓存',variants=[],history=[],maxStack=20),
            7: dict(id=7,name='转化B',cls=7,levels=levels((900,100)),low=900,q1=900,lots=30,units=100,sell=10,sellSource='游戏缓存',variants=[],history=[],maxStack=20),
            8: dict(id=8,name='便宜绿装',cls=4,levels=levels((100,2),(500,10)),low=100,q1=500,lots=12,units=12,sell=250,sellSource='游戏缓存',variants=[['熊之绿装',1,100]],history=[],maxStack=1),
        }
        catalog = {
            4: dict(name='好披风',class_id=4,sell_price_copper=10,bonding=2,max_stack=1),
            5: dict(name='隐藏盔',class_id=4,sell_price_copper=300,bonding=1,max_stack=1),
        }
        recipes = [
            dict(spell=20,output=4,mats=[(1,1)],prof='裁缝',skill=1,yieldMin=1,cd=0,cdGroup=''),
            dict(spell=21,output=5,mats=[(1,1)],prof='裁缝',skill=1,yieldMin=1,cd=0,cdGroup=''),
            dict(spell=22,output=6,mats=[(1,1)],prof='炼金术',skill=1,yieldMin=1,cd=86400,cdGroup='g1'),
            dict(spell=23,output=7,mats=[(1,1)],prof='炼金术',skill=1,yieldMin=1,cd=86400,cdGroup='g1'),
        ]
        cfg = dict(ZERO_TIME, budget=10, craftGear=1, batches=1)
        plans = engine.analyze(book, catalog, recipes, {}, cfg)
        ids_kinds = {(p['id'], p['kind']) for p in plans if p['profit']>0}
        self.assertIn((4, 'craft'), ids_kinds)
        self.assertIn((5, 'craft'), ids_kinds)
        self.assertIn((8, 'vendor'), ids_kinds)
        p7 = next(p for p in plans if p['id']==7 and p['kind']=='craft')
        self.assertFalse(p7['cdBest'])
        # Portfolio picks at most one of #6 and #7, and shopping sum == cost.
        port = engine.portfolio(plans, book, recipes, {}, cfg, catalog)
        cd_ids = {a['id'] for a in port['actions'] if a['id'] in (6, 7)}
        self.assertEqual(len(cd_ids), 1)
        self.assertEqual(sum(s['total'] for s in port['shopping']), port['cost'])

    def test_craft_and_cd(self):
        recipe = dict(spell=99,output=2,mats=[(1,2)],prof='测试',skill=1,yieldMin=2,cd=3600)
        book = {1:dict(levels=levels((5,1),(7,15)),name='材料'),2:dict(id=2,low=75,lots=10,units=500,
                sell=4,levels=levels((75,500)),cls=7,name='成品',history=[],variants=[],sellSource='wowdb')}
        p = engine.craft_plan(recipe,book,{}, {},ZERO_TIME,100)
        self.assertEqual((p['runs'],p['qty'],p['cost'],p['target']),(1,2,12,74))
        # Cooldown-constrained gph divides by max(timeSec, cd), while activeGph tracks single-click efficiency.
        self.assertEqual(p['gph'], round(p['profit'] * 3600 / max(p['timeSec'], 3600)))
        self.assertEqual(p['activeGph'], round(p['profit'] * 3600 / p['timeSec']))
        self.assertGreater(p['activeGph'], p['gph'])
        self.assertIsNone(engine.craft_plan(recipe,book,{}, {},ZERO_TIME,11))
        del book[1]
        self.assertIsNone(engine.craft_plan(recipe,book,{}, {},ZERO_TIME,20000))

    def test_essence_conversions_and_max_unit(self):
        lua = (
            'return {\n'
            '    essences = {\n'
            '      [10938] = { inputCount = 3, inputItemID = 10938, noSkillGain = true, outputCount = 1, outputItemID = 10939, pairKey = "magic", profession = "enchanting" },\n'
            '      [10939] = { inputCount = 1, inputItemID = 10939, noSkillGain = true, outputCount = 3, outputItemID = 10938, pairKey = "magic", profession = "enchanting" },\n'
            '      [99999] = { inputCount = 3, inputItemID = 99999, outputCount = 1, outputItemID = 10939, profession = "enchanting" },\n'
            '    },\n'
            '}\n'
        )
        items = {
            10938: dict(name='次级魔法精华', class_id=7, sell_price_copper=0, bonding=0, max_stack=10),
            10939: dict(name='强效魔法精华', class_id=7, sell_price_copper=0, bonding=0, max_stack=10),
            20001: dict(name='符文棒', class_id=7, sell_price_copper=0, bonding=0, max_stack=1),
        }
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'Systems.lua').write_text(lua, encoding='utf-8')
            with patch.object(market, 'PROF', Path(folder)):
                convs = market.essence_conversions(items)
        self.assertEqual(len(convs), 2)
        by_spell = {c['spell']: c for c in convs}
        self.assertEqual(by_spell[-10938]['convert'], '3合1')
        self.assertEqual(by_spell[-10939]['convert'], '1拆3')
        # Lesser 100c (x3=300c) vs Greater 500c -> 3合1 profitable; subcraft uses 3x Lesser for final #20001.
        book = {
            10938: dict(id=10938, name='次级魔法精华', cls=7, levels=levels((100, 2), (120, 40)), low=100, q1=120, lots=20, units=42, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=10),
            10939: dict(id=10939, name='强效魔法精华', cls=7, levels=levels((500, 2), (900, 40)), low=500, q1=900, lots=20, units=42, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=10),
            20001: dict(id=20001, name='符文棒', cls=7, levels=levels((800, 40)), low=800, q1=800, lots=20, units=40, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=1),
        }
        recipes = convs + [dict(spell=500, output=20001, mats=[(10939, 1)], prof='附魔', skill=1, yieldMin=1, cd=0, cdGroup='')]
        cfg = dict(ZERO_TIME, subcraft='same', batches=1, flipShare=10, minFlipRoi=0)
        plans = engine.analyze(book, items, recipes, {}, cfg)
        merge = next(p for p in plans if p['spell'] == -10938)
        self.assertEqual(merge['convert'], '3合1')
        self.assertEqual(merge['cost'], 320)  # 100*2 + 120*1
        self.assertEqual(merge['mats'][0]['maxUnit'], 120)
        self.assertGreater(merge['profit'], 0)
        # Flip on Greater #10939 is capped by 3*100 / 0.95 = 315 < 500, so no spurious flip.
        self.assertFalse(any(p['id'] == 10939 and p['kind'] == 'flip' for p in plans))
        # Subcraft for #20001 merges 3x Lesser instead of buying 500c Greater, without cycling.
        fin = next(p for p in plans if p['spell'] == 500)
        self.assertEqual(fin['cost'], 320)
        self.assertEqual(fin['rawMats'][0]['maxUnit'], 120)
        self.assertEqual(sum(m['cost'] for m in fin['rawMats']), fin['cost'])
        # Reverse 1拆3 profitable when Greater is cheap.
        book_rev = {
            10938: dict(book[10938], levels=levels((300, 100)), low=300, q1=300, units=100),
            10939: dict(book[10939], levels=levels((400, 20)), low=400, q1=400, units=20),
        }
        plans_rev = engine.analyze(book_rev, items, convs, {}, cfg)
        split = next(p for p in plans_rev if p['spell'] == -10939)
        self.assertEqual((split['convert'], split['qty'], split['cost']), ('1拆3', 3, 400))
        self.assertGreater(split['profit'], 0)
        # Inverse 3合1 must NOT buy Greater #10939 to split & re-merge into itself.
        merge_rev = next(p for p in plans_rev if p['spell'] == -10938)
        self.assertEqual(merge_rev['cost'], 900)
        self.assertEqual(merge_rev['mats'][0]['maxUnit'], 300)
        self.assertFalse(merge_rev.get('subcrafts'))
        # vendor_trade and flip_trade expose exact maxUnit.
        vr = dict(id=1, levels=levels((100, 2), (120, 4)), sell=150, sellSource='游戏缓存', lots=10, units=6, q1=120, low=100, history=[])
        self.assertEqual(engine.vendor_trade(vr, 325, ZERO_TIME)['maxUnit'], 120)
        fr = dict(id=2, levels=levels((100, 2), (200, 40)), sell=10, sellSource='游戏缓存', lots=20, units=42, q1=200, low=100, history=[])
        self.assertEqual(engine.flip_trade(fr, 500, dict(ZERO_TIME, flipShare=5, minFlipRoi=0))['maxUnit'], 100)

    def test_prefs_storage_and_http_csrf(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(market, 'HISTORY', Path(folder) / 'history.db'):
            market.initialize()
            self.assertEqual(market.get_prefs(), {'items': {}, 'rev': 0})
            r1 = market.save_prefs({'stars': [10938, 10939], 'cfg': {'budget': 250}})
            self.assertEqual(r1, 1)
            # Seed must not overwrite existing keys, only insert missing ones.
            r2 = market.save_prefs({'stars': [1], 'lvlProg:5/PvE//Horde:alchemy': {'steps': {'0': 1}, 'items': {}}}, mode='seed')
            self.assertEqual(r2, 2)
            self.assertEqual(market.get_prefs()['items']['stars'], [10938, 10939])
            self.assertIn('lvlProg:5/PvE//Horde:alchemy', market.get_prefs()['items'])
            # No-op seed keeps rev unchanged.
            self.assertEqual(market.save_prefs({'stars': [2]}, mode='seed'), 2)
            # Replace clears omitted keys.
            r3 = market.save_prefs({'trades': [{'name': 'test', 'cost': 10, 'income': 20}]}, mode='replace')
            self.assertEqual(r3, 3)
            self.assertEqual(list(market.get_prefs()['items'].keys()), ['trades'])
            # Empty replace resets rev to 0.
            self.assertEqual(market.save_prefs({}, mode='replace'), 0)
            # Validation rejects invalid keys/types/values.
            for bad in ({'evil': {}}, {'stars': [True]}, {'stars': [0]}, {'cfg': []}, {'trades': [1]}, {'lvlProg:a:BAD': {}}):
                with self.assertRaises(ValueError):
                    market.save_prefs(bad)
            with self.assertRaises(ValueError):
                market.save_prefs({}, mode='drop')

            # HTTP endpoint + CSRF protection check.
            class StubTerminal:
                def route(self, path, params):
                    if path == '/api/prefs':
                        return market.get_prefs()
                    raise ValueError('unknown')

            httpd = server.LocalServer(('127.0.0.1', 0), server.Handler)
            httpd.allow_tailscale = False
            httpd.terminal = StubTerminal()
            port = httpd.server_port
            th = threading.Thread(target=httpd.serve_forever, daemon=True)
            th.start()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            base = f'http://127.0.0.1:{port}'
            try:
                req = urllib.request.Request(
                    f'{base}/api/prefs',
                    data=json.dumps({'items': {'stars': [10938]}}).encode(),
                    headers={'Origin': base, 'X-Goldvein-Prefs': '1', 'Content-Type': 'application/json'},
                    method='POST',
                )
                with opener.open(req, timeout=5) as resp:
                    self.assertEqual(json.loads(resp.read()), {'rev': 1})
                with opener.open(f'{base}/api/prefs', timeout=5) as resp:
                    self.assertEqual(json.loads(resp.read()), {'items': {'stars': [10938]}, 'rev': 1})
                # Missing header -> 403
                bad_hdr = urllib.request.Request(f'{base}/api/prefs', data=b'{"items":{}}', headers={'Origin': base}, method='POST')
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    opener.open(bad_hdr, timeout=5)
                self.assertEqual(ctx.exception.code, 403)
                # Wrong origin -> 403
                bad_org = urllib.request.Request(f'{base}/api/prefs', data=b'{"items":{}}',
                                                 headers={'Origin': 'http://evil.example', 'X-Goldvein-Prefs': '1'}, method='POST')
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    opener.open(bad_org, timeout=5)
                self.assertEqual(ctx.exception.code, 403)
                # Invalid key -> 400
                bad_val = urllib.request.Request(f'{base}/api/prefs', data=b'{"items":{"unknown":{}}}',
                                                 headers={'Origin': base, 'X-Goldvein-Prefs': '1'}, method='POST')
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    opener.open(bad_val, timeout=5)
                self.assertEqual(ctx.exception.code, 400)
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_snapshot_isolation(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(market,'HISTORY',Path(folder)/'history.db'):
            market.initialize()
            db = market.connect()
            for k,t,price in [('A',10,80),('B',12,100),('A',20,90),('A',30,500)]:
                book={'1':dict(id=1,cls='0',name='item',quality='1',sell='',variants=[],category='A')}
                db.execute('insert into scans values(?,?,?,?)',(k,t,'{}',zlib.compress(json.dumps(book).encode())))
                db.execute('insert into history values(?,?,?,?,?,?)',(k,1,t,price,price,1))
            db.commit()
            db.close()
            self.assertEqual(market.load('A',20,{})[1]['history'],[[10,80]])
            self.assertEqual(len(market.series('A',1,20)),2)

    @unittest.skipUnless(market.DB.exists() and market.sources(),'needs local game data')
    def test_real_snapshots(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(market,'HISTORY',Path(folder)/'history.db'):
            market.initialize()
            market.sync()
            self.assertEqual(market.sync()[0],0)
            items,spells,origin=market.game_catalog()
            recipes,offers=market.recipes_and_vendors(items,spells)
            self.assertGreater(len(recipes),0)
            for s in market.scans():
                book=market.load(s['key'],s['observedAt'],items)
                self.assertEqual(sum(r['lots'] for r in book.values()),int(s['buyoutCount']))
                self.assertEqual(len(book),int(s['itemCount']))
                for cfg in (engine.DEFAULTS, ZERO_TIME):
                    plans=engine.analyze(book,items,recipes,offers,cfg)
                    for p in plans:
                        self.assertTrue(0<p['cost']<=1000000)
                        self.assertGreaterEqual(p['profit'],p['stress'])
                        self.assertEqual(p['profit'],p['target']*p['qty']-p['fees']-p['cost'])
                        self.assertEqual(p['econProfit'],p['profit']-p['timeCost'])
                        self.assertEqual(p['econStress'],p['stress']-p['timeCost'])
                        self.assertGreaterEqual(p['timeSec'],0)
                        if cfg['hourlyGold']==0:
                            self.assertEqual(p['timeCost'],0)
                        if p['kind']=='craft':
                            self.assertEqual(sum(m['cost'] for m in p['mats']),p['cost'])
                            if p.get('rawMats'):
                                self.assertEqual(sum(m['cost'] for m in p['rawMats']),p['cost'])
                        else:
                            self.assertEqual(engine.ah_cost(book[p['id']]['levels'],p['qty']),p['cost'])
                    port=engine.portfolio(plans,book,recipes,offers,cfg,items)
                    self.assertLessEqual(port['cost'],port['budget'])
                    self.assertEqual(sum(x['total'] for x in port['shopping']),port['cost'])
                    self.assertEqual(port['econProfit'],port['profit']-port['timeCost'])
                    self.assertEqual(port['econStress'],port['stress']-port['timeCost'])
                    self.assertEqual(sum(a['timeCost'] for a in port['actions']),port['timeCost'])
                    self.assertEqual(sum(a['econProfit'] for a in port['actions']),port['econProfit'])


    def test_anomaly_demotion_and_marginal_portfolio(self):
        # 1. Spike (>3x historical median anchor) and no-CD extreme spread (>10x cost) drop to Tier 1;
        #    cooldown-gated recipes with >10x spread stay Tier 3; single-level book gets thinBook flag only.
        book = {
            1: dict(id=1, name='料', cls=7, levels=levels((100, 1000)), low=100, q1=100, lots=50, units=1000,
                    sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            2: dict(id=2, name='拉盘菜', cls=0, levels=levels((5000, 50)), low=5000, q1=5000, lots=10, units=50,
                    sell=0, sellSource='游戏缓存', variants=[], history=[[2, 5000], [1, 200]],
                    histMeds=[5000, 200], maxStack=20),
            3: dict(id=3, name='暴利无CD', cls=0, levels=levels((1500, 50), (1600, 50)), low=1500, q1=1500,
                    lots=20, units=100, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            4: dict(id=4, name='月布类CD', cls=7, levels=levels((2000, 50), (2100, 50)), low=2000, q1=2000,
                    lots=20, units=100, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            5: dict(id=5, name='正常单档', cls=7, levels=levels((400, 100)), low=400, q1=400,
                    lots=20, units=100, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
        }
        recipes = [
            dict(spell=101, output=2, mats=[(1, 1)], prof='烹饪', skill=1, yieldMin=1, cd=0, cdGroup=''),
            dict(spell=102, output=3, mats=[(1, 1)], prof='烹饪', skill=1, yieldMin=1, cd=0, cdGroup=''),
            dict(spell=103, output=4, mats=[(1, 1)], prof='裁缝', skill=1, yieldMin=1, cd=86400, cdGroup=''),
            dict(spell=104, output=5, mats=[(1, 1)], prof='裁缝', skill=1, yieldMin=1, cd=0, cdGroup=''),
        ]
        cfg = dict(ZERO_TIME, budget=10, batches=1)
        plans = {p['id']: p for p in engine.analyze(book, {}, recipes, {}, cfg) if p['kind'] == 'craft'}
        self.assertGreater(plans[2].get('spike', 0), 20)
        self.assertTrue(plans[2].get('extremeSpread'))
        self.assertTrue(plans[2].get('thinBook'))
        self.assertEqual(engine._tier(plans[2]), 1)
        self.assertTrue(plans[3].get('extremeSpread'))
        self.assertEqual(engine._tier(plans[3]), 1)
        self.assertFalse(plans[4].get('extremeSpread'))
        self.assertEqual(engine._tier(plans[4]), 3)
        self.assertTrue(plans[5].get('thinBook'))
        self.assertEqual(engine._tier(plans[5]), 3)
        port = engine.portfolio(list(plans.values()), book, recipes, {}, cfg)
        self.assertEqual({a['id'] for a in port['actions']}, {4, 5})

        # 2. Marginal portfolio stops before a negative-marginal-stress run when shared depth shifts.
        book2 = {
            1: dict(id=1, name='矿', cls=7, levels=levels((100, 3), (450, 20)), low=100, q1=450, lots=20, units=23,
                    sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            10: dict(id=10, name='高利', cls=7, levels=levels((2000, 200), (2010, 200)), low=2000, q1=2000, lots=30, units=400,
                     sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            11: dict(id=11, name='中利', cls=7, levels=levels((500, 200), (510, 200)), low=500, q1=500, lots=30, units=400,
                     sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
        }
        r2 = [
            dict(spell=201, output=10, mats=[(1, 1)], prof='锻造', skill=1, yieldMin=1, cd=86400, cdGroup=''),
            dict(spell=202, output=11, mats=[(1, 1)], prof='锻造', skill=1, yieldMin=1, cd=0, cdGroup=''),
        ]
        # #10 takes 1 cheap ore (100c); #11 gets 2 remaining cheap ore (100c each, stressed 403 > 100),
        # and MUST NOT buy a 3rd run at 450c (stressed 403 < 450).
        cfg2 = dict(ZERO_TIME, budget=10, batches=10)
        pl2 = engine.analyze(book2, {}, r2, {}, cfg2)
        pt2 = engine.portfolio(pl2, book2, r2, {}, cfg2)
        runs_by_id = {a['id']: a['runs'] for a in pt2['actions']}
        self.assertEqual(runs_by_id.get(10), 1)
        self.assertEqual(runs_by_id.get(11), 2)
        self.assertEqual(sum(x['total'] for x in pt2['shopping']), pt2['cost'])

        # 3. Also assert subcraft opportunity cost is checked dynamically in portfolio.
        book3 = {
            1: dict(id=1, name='矿', cls=7, levels=levels((100, 100)), low=100, q1=100, lots=20, units=100,
                    sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            2: dict(id=2, name='锭', cls=7, levels=levels((500, 200)), low=500, q1=500, lots=20, units=200,
                    sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            3: dict(id=3, name='件', cls=7, levels=levels((400, 200)), low=400, q1=400, lots=20, units=200,
                    sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
        }
        r3 = [
            dict(spell=301, output=2, mats=[(1, 1)], prof='锻造', skill=1, yieldMin=1, cd=0, cdGroup=''),
            dict(spell=302, output=3, mats=[(2, 1)], prof='锻造', skill=1, yieldMin=1, cd=0, cdGroup=''),
        ]
        # Even if #3 is Tier 3 without sellIntermediate flag, portfolio re-checks dnet >= opp.
        fake_p = engine.position('craft', book3[3], 1, 100, 399, dict(ZERO_TIME, subcraft='same'),
                                 spell=302, mats=[], prof='锻造', skill=1, cd=0, cdGroup='', runs=1, yieldMin=1)
        self.assertEqual(engine._tier(fake_p), 3)
        pt3 = engine.portfolio([fake_p], book3, r3, {}, dict(ZERO_TIME, budget=10, subcraft='same'))
        self.assertEqual(pt3['actions'], [])

    def test_time_cost_model_truncation_and_portfolio_dedup(self):
        # 1. ah_lots telescoping invariant across mixed stack sizes and lot counts.
        lvls = [[100, 20, 4, 2000], [150, 10, 10, 1500]]
        for ms in (1, 5, 20):
            for a in range(1, 25):
                for b in range(1, 31 - a):
                    self.assertEqual(engine.ah_lots(lvls, a, 0, ms) + engine.ah_lots(lvls, b, a, ms),
                                     engine.ah_lots(lvls, a + b, 0, ms))

        # 2. recipe_cast_sec reflects Classic profession/class/CD timings.
        cat = {
            1: dict(class_id=0),
            2: dict(class_id=4),
            3: dict(class_id=1),
            4: dict(class_id=7),
        }
        self.assertEqual(engine.recipe_cast_sec(dict(prof='附魔', output=4, convert='3合1', cd=0, skill=0), cat), 1.5)
        self.assertEqual(engine.recipe_cast_sec(dict(prof='烹饪', output=1, cd=0, skill=100), cat), 2.0)
        self.assertEqual(engine.recipe_cast_sec(dict(prof='炼金术', output=1, cd=0, skill=200), cat), 3.0)
        self.assertEqual(engine.recipe_cast_sec(dict(prof='炼金术', output=4, cd=86400, skill=275), cat), 25.0)
        self.assertEqual(engine.recipe_cast_sec(dict(prof='制皮', output=2, cd=0, skill=280), cat), 12.0)
        self.assertEqual(engine.recipe_cast_sec(dict(prof='裁缝', output=3, cd=0, skill=290), cat), 10.0)

        # 3. Vendor batch truncation: take high-margin tier (5 items @ 40s -> 1g), skip trailing 1s-margin tier.
        # At 36g/h (100c/s), 1 unstackable item adds 2s buy + 2s sell = 4s = 400c marginal time cost.
        v_item = dict(
            id=50, name='高价绿装', cls=4, maxStack=1, sell=10000, sellSource='游戏缓存',
            levels=[[4000, 5, 5, 20000], [9900, 20, 20, 198000]],
            low=4000, q1=9900, lots=25, units=25, variants=[], history=[],
        )
        cfg_t = dict(engine.DEFAULTS, hourlyGold=36, opBaseSec=20, buySec=8, postSec=4, budget=100)
        vp_t = engine.vendor_trade(v_item, 1000000, cfg_t)
        vp_0 = engine.vendor_trade(v_item, 1000000, dict(cfg_t, hourlyGold=0))
        self.assertEqual(vp_0['qty'], 25)
        self.assertEqual(vp_t['qty'], 5)
        self.assertGreater(vp_t['econProfit'], 0)
        self.assertEqual(vp_t['econProfit'], vp_t['profit'] - vp_t['timeCost'])

        # 4. Subcraft time-cost pruning: crafting 10 bolts saves 500c cash (50c/bolt),
        #    but 10*2.5s + 3s = 28s costs 2800c at 36g/h -> skip subcraft when hourlyGold=36, subcraft when 0.
        book_sub = {
            1: dict(id=1, name='布料', cls=7, levels=levels((100, 500)), low=100, q1=100, lots=50, units=500,
                    sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            2: dict(id=2, name='布卷', cls=7, levels=levels((250, 500)), low=250, q1=250, lots=50, units=500,
                    sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            3: dict(id=3, name='法袍', cls=4, levels=levels((20000, 50), (20100, 50)), low=20000, q1=20000,
                    lots=20, units=100, sell=0, sellSource='游戏缓存', variants=[['法袍', 50, 20000]], history=[], maxStack=1),
        }
        cat_sub = {1: dict(class_id=7, max_stack=20), 2: dict(class_id=7, max_stack=20), 3: dict(name='法袍', class_id=4, max_stack=1)}
        recs_sub = [
            dict(spell=401, output=2, mats=[(1, 2)], prof='裁缝', skill=1, yieldMin=1, cd=0, cdGroup=''),
            dict(spell=402, output=3, mats=[(2, 10)], prof='裁缝', skill=100, yieldMin=1, cd=0, cdGroup=''),
        ]
        p_sub0 = next(p for p in engine.analyze(book_sub, cat_sub, recs_sub, {}, dict(cfg_t, hourlyGold=0, batches=1)) if p['spell'] == 402)
        p_sub36 = next(p for p in engine.analyze(book_sub, cat_sub, recs_sub, {}, dict(cfg_t, hourlyGold=36, batches=1)) if p['spell'] == 402)
        self.assertTrue(p_sub0.get('subcrafts'))
        self.assertFalse(p_sub36.get('subcrafts'))
        self.assertEqual(p_sub0['cost'], 2000)
        self.assertEqual(p_sub36['cost'], 2500)

        # 5. Craft setup amortization + marginal truncation & time-loss tiering.
        #    Run 1 alone earns 2000c cash < 3500c fixed time cost; 10 runs earn 20000c >> time cost;
        #    trailing tier (19000c raw mat for 20000c output -> negative cash) stops at 10 runs.
        book_c = {
            10: dict(id=10, name='草药', cls=7, levels=[[1000, 10, 1, 10000], [19000, 20, 2, 380000]],
                     low=1000, q1=19000, lots=3, units=30, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            11: dict(id=11, name='药水', cls=0, levels=levels((3500, 500), (3600, 500)),
                     low=3500, q1=3500, lots=40, units=1000, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            12: dict(id=12, name='低利药', cls=0, levels=levels((1200, 500), (1300, 500)),
                     low=1200, q1=1200, lots=40, units=1000, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
        }
        recs_c = [
            dict(spell=501, output=11, mats=[(10, 1)], prof='炼金术', skill=100, yieldMin=1, cd=0, cdGroup=''),
            dict(spell=502, output=12, mats=[(10, 1)], prof='炼金术', skill=100, yieldMin=1, cd=0, cdGroup=''),
        ]
        plans_c = {p['spell']: p for p in engine.analyze(book_c, {}, recs_c, {}, dict(cfg_t, batches=20))}
        self.assertEqual(plans_c[501]['runs'], 10)
        self.assertGreater(plans_c[501]['econProfit'], 0)
        self.assertEqual(engine._tier(plans_c[501]), 3)
        # #502 is cash-positive (1199*0.95=1139 > 1000 -> +139c/run), but < 300c/run cast time cost -> econProfit <= 0 -> Tier 0.
        self.assertGreater(plans_c[502]['profit'], 0)
        self.assertLessEqual(plans_c[502]['econProfit'], 0)
        self.assertEqual(engine._tier(plans_c[502]), 0)

        # 6. Portfolio deduplicates shared AH shopping search time (`buySec`) and filters low-GPH plans.
        book_p = {
            20: dict(id=20, name='共用矿', cls=7, levels=[[1000, 20, 1, 20000]],
                     low=1000, q1=1000, lots=1, units=20, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            21: dict(id=21, name='成品A', cls=7, levels=levels((15000, 100), (15100, 100)),
                     low=15000, q1=15000, lots=30, units=200, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            22: dict(id=22, name='成品B', cls=7, levels=levels((14000, 100), (14100, 100)),
                     low=14000, q1=14000, lots=30, units=200, sell=0, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
        }
        recs_p = [
            dict(spell=601, output=21, mats=[(20, 1)], prof='锻造', skill=1, yieldMin=1, cd=86400, cdGroup=''),
            dict(spell=602, output=22, mats=[(20, 1)], prof='锻造', skill=1, yieldMin=1, cd=86400, cdGroup=''),
        ]
        pl_p = engine.analyze(book_p, {}, recs_p, {}, cfg_t)
        pt_p = engine.portfolio(pl_p, book_p, recs_p, {}, cfg_t)
        self.assertEqual(len(pt_p['actions']), 2)
        # Single shared AH material (1 lot of 20 units) incurs buySec (8s) ONCE across the two actions, not 16s!
        self.assertEqual(pt_p['timeDetail']['buy'], 8.0)
        self.assertEqual(pt_p['econProfit'], pt_p['profit'] - pt_p['timeCost'])
        self.assertEqual(sum(a['timeCost'] for a in pt_p['actions']), pt_p['timeCost'])
        self.assertEqual(sum(a['econProfit'] for a in pt_p['actions']), pt_p['econProfit'])
        self.assertGreater(pt_p['gph'], 0)

    def test_recipe_acquisition_sources(self):
        import leveling
        self.assertEqual(leveling.faction_from_key('5/PvE//Horde'), 'H')
        self.assertEqual(leveling.faction_from_key('5/PvE//Alliance'), 'A')
        self.assertEqual(leveling.faction_from_key('other'), 'N')

        # Build a lightweight synthetic Catalog to test every acquisition route cleanly.
        cat = leveling.Catalog.__new__(leveling.Catalog)
        cat.available = True
        cat.db_items = {}
        cat.db_spells = {}
        cat.loc = {
            'item': {9001: '配方：不限量测试', 9002: '配方：限量测试', 9003: '配方：掉落测试', 9004: '配方：货币兑换测试', 9901: '兑换代币'},
            'spell': {1001: '训练师配方', 1002: '不限量配方', 1003: '限量配方', 1004: '掉落配方', 1005: '货币配方', 20222: '地精工程师'},
            'npc': {101: '部落训练师', 102: '联盟训练师', 201: '中立商人', 202: '限量商人', 301: '精英怪'},
            'npc_tag': {201: '炼金供应商', 202: '旅行商人'},
            'zone': {1: '奥格瑞玛', 2: '暴风城', 3: '塔纳利斯', 4: '燃烧平原'},
            'quest': {},
            'faction': {529: '银色黎明'},
            'station': {'alchemy_lab': '炼金实验室'},
            'currency': {3402: '商人青睐'},
            'object': {},
        }
        cat.npcs = {
            101: {'faction': 'H', 'spawns': [{'areaID': 1, 'x': 55.2, 'y': 34.0}]},
            102: {'faction': 'A', 'spawns': [{'areaID': 2, 'x': 40.0, 'y': 50.0}]},
            201: {'faction': 'N', 'spawns': [{'areaID': 3, 'x': 50.8, 'y': 27.0}]},
            202: {'faction': 'N', 'areaIDs': [4]},
        }
        cat.zones = {1: {'isCapital': True}, 2: {'isCapital': True}, 3: {'isCapital': False}, 4: {'isCapital': False}}
        cat.quests = {}
        cat.factions = {}
        cat.items_meta = {
            9001: {'bindType': 0, 'buyPriceCopper': 50000, 'quality': 1, 'icon': 'inv_scroll_03'},
            9002: {'bindType': 1, 'nonAuctionable': True, 'buyPriceCopper': 20000, 'quality': 2, 'icon': 134942},
            9003: {'bindType': 0, 'quality': 2},
            9004: {'bindType': 1, 'nonAuctionable': True, 'quality': 1},
        }
        cat.recipes_by_spell = {
            1002: {'spec': 0, 'station': 'alchemy_lab', 'tools': ['philosophers_stone']},
            1003: {'spec': 20222, 'station': '', 'tools': []},
        }
        cat.recipes_by_output = {}
        cat.recipe_items_by_name = {}
        cat.learning = {
            1001: {'routes': [{'kind': 'trainer', 'trainers': [{'npcID': 101}, {'npcID': 102}], 'totalTrainerCount': 2}]},
            1002: {'routes': [{'kind': 'item', 'teachingItemID': 9001}]},
            1003: {'routes': [{'kind': 'item', 'teachingItemID': 9002}]},
            1004: {'routes': [{'kind': 'item', 'teachingItemID': 9003}]},
            1005: {'routes': [{'kind': 'item', 'teachingItemID': 9004}]},
        }
        cat.vendor_offers = {
            9001: {'offers': [{'npcID': 201, 'priceCopper': 45000, 'maxStock': -1}]},
            9002: {'offers': [{'npcID': 202, 'priceCopper': 20000, 'maxStock': 1}]},
            9004: {'offers': [{'npcID': 201, 'priceCopper': 0, 'maxStock': -1, 'currencies': [{'currencyID': 3402, 'amount': 45}]}]},
        }
        cat.drops = {9003: [{'npcID': 301, 'areaID': 4, 'dropRatePct': 4.5, 'minLevel': 55, 'maxLevel': 57}]}
        cat.extra_sources = {}

        book = {
            9001: dict(id=9001, low=60000.0, median=62000.0, units=12, lots=8, levels=levels((60000, 12))),
            9003: dict(id=9003, low=80000.0, median=85000.0, units=5, lots=4, levels=levels((80000, 5))),
        }

        # Essence conversion -> free / direct
        conv = leveling.recipe_source(cat, -10938, 'H', book, full=True)
        self.assertEqual((conv['kind'], conv['easy']), ('free', True))

        # Trainer filters to Horde NPC only
        tr = leveling.recipe_source(cat, 1001, 'H', book, full=True)
        self.assertEqual((tr['kind'], tr['easy'], len(tr['trainers']), tr['trainers'][0]['name']), ('trainer', True, 1, '部落训练师'))

        # Unlimited vendor cheaper than AH -> vendorPrice 45000, ahPrice 60000, buyCost 45000, station & tool attached
        unlim = leveling.recipe_source(cat, 1002, 'H', book, full=True)
        self.assertEqual((unlim['kind'], unlim['ease'], unlim['easy'], unlim['vendorPrice'], unlim['ahPrice'], unlim['buyCost']),
                         ('vendor', '很好买', True, 45000, 60000, 45000))
        self.assertEqual(unlim['station'], '炼金实验室')
        self.assertIn('比拍卖行便宜 1金50银', unlim['easeNote'])

        # Limited BoP vendor + specialization -> not easy, areaIDs fallback populated, specReq set
        lim = leveling.recipe_source(cat, 1003, 'H', book, full=True)
        self.assertEqual((lim['kind'], lim['vendorLimited'], lim['vendorStock'], lim['easy'], lim['specReq']),
                         ('limited', True, 1, False, '地精工程师'))
        self.assertEqual(lim['vendors'][0]['zone'], '燃烧平原')

        # Drop recipe with AH stock -> kind='ah', drops included, buyCost=80000
        drp = leveling.recipe_source(cat, 1004, 'H', book, full=True)
        self.assertEqual((drp['kind'], drp['ahPrice'], drp['ahUnits'], drp['buyCost']), ('ah', 80000, 5, 80000))
        self.assertEqual(drp['drops'][0]['npc'], '精英怪')

        # Currency exchange -> kind='exchange', exchange text includes localized currency
        ex = leveling.recipe_source(cat, 1005, 'H', book, full=True)
        self.assertEqual(ex['kind'], 'exchange')
        self.assertIn('商人青睐', ex['exchange'])

        # WoW item tooltip payload: recipe scroll + weapon + crafted output
        cat.db_items = {
            9001: dict(item_id=9001, name='配方：不限量测试', quality=1, class_id=9, subclass_id=6,
                       inventory_type=0, item_level=55, required_level=0, sell_price_copper=12500,
                       buy_price_copper=50000, max_stack=1, bonding=0, item_delay_ms=0,
                       description='教你学会制作不限量测试药剂。'),
            9100: dict(item_id=9100, name='测试战斧', quality=4, class_id=2, subclass_id=0,
                       inventory_type=13, item_level=79, required_level=60, sell_price_copper=164024,
                       buy_price_copper=0, max_stack=1, bonding=1, item_delay_ms=2600,
                       description='强化战斧。'),
        }
        cat.spell_by_teaching_item = {9001: 1002}
        cat.recipes_by_spell[1002].update(spell=1002, slug='alchemy', learnedAt=275, yieldMin=1, cd=0,
                                          output=9100, mats=[(9901, 2)])
        tt_rec = leveling.item_tooltip(cat, 9001, 'H', book)
        self.assertEqual((tt_rec['itemLevel'], tt_rec['category'], tt_rec['subclass'], tt_rec['isRecipe']),
                         (55, '配方', '炼金术', True))
        self.assertEqual(tt_rec['craft']['skill'], 275)
        self.assertEqual(tt_rec['craft']['outputId'], 9100)
        self.assertEqual(tt_rec['market']['low'], 60000)

        tt_wep = leveling.item_tooltip(cat, 9100, 'H', book)
        self.assertEqual((tt_wep['bonding'], tt_wep['slot'], tt_wep['subclass'], tt_wep['speed'], tt_wep['reqLevel']),
                         ('拾取后绑定', '单手', '单手斧', 2.6, 60))

    def test_uncached_fixed_gear_and_craft_economics(self):
        # Uncached-link fixed gear (variants=[]) in catalog uses AH price instead of losing vendor fallback.
        book = {
            1: dict(id=1, name='布料', cls=7, levels=levels((5000, 100)), low=5000, q1=5000, lots=50, units=100, sell=10, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            2: dict(id=2, name='布卷', cls=7, levels=levels((28000, 50)), low=28000, q1=28000, lots=20, units=50, sell=20, sellSource='游戏缓存', variants=[], history=[], maxStack=20),
            275609: dict(id=275609, name='护群者软靴', cls=4, levels=levels((2000700, 9)), low=2000700, q1=2000700, lots=9, units=9, sell=13774, sellSource='wowdb', variants=[], history=[], maxStack=1),
            275606: dict(id=275606, name='喷毒软靴', cls=4, levels=levels((500000, 3)), low=500000, q1=500000, lots=3, units=3, sell=1000, sellSource='wowdb', variants=[], history=[], maxStack=1),
            8210: dict(id=8210, name='蛮皮护肩', cls=4, levels=levels((90000, 10)), low=90000, q1=90000, lots=10, units=10, sell=5537, sellSource='wowdb', variants=[], history=[], maxStack=1),
        }
        catalog = {
            1: dict(name='布料', class_id=7, sell_price_copper=10, bonding=0, max_stack=20),
            2: dict(name='布卷', class_id=7, sell_price_copper=20, bonding=0, max_stack=20),
            275609: dict(name='护群者软靴', class_id=4, sell_price_copper=13774, bonding=2, max_stack=1),
            275606: dict(name='喷毒软靴', class_id=4, sell_price_copper=1000, bonding=2, max_stack=1),
            8210: dict(name='蛮皮护肩', class_id=4, sell_price_copper=5537, bonding=2, max_stack=1),
            9999: dict(name='拾取绑定长袍', class_id=4, sell_price_copper=2000, bonding=1, max_stack=1),
        }
        recipes = [
            dict(spell=10, output=2, mats=[(1, 5)], prof='裁缝', skill=200, yieldMin=1, cd=0, cdGroup=''),
            dict(spell=20, output=275609, mats=[(2, 5)], prof='裁缝', skill=295, yieldMin=1, cd=0, cdGroup=''),
            dict(spell=21, output=275606, mats=[(2, 5)], prof='裁缝', skill=295, yieldMin=1, cd=0, cdGroup=''),
            dict(spell=22, output=8210, mats=[(1, 5)], prof='制皮', skill=195, yieldMin=1, cd=0, cdGroup=''),
        ]
        cfg = dict(ZERO_TIME, budget=100, subcraft='same', craftGear=1, batches=1)
        plans = {p['id']: p for p in engine.analyze(book, catalog, recipes, {}, cfg) if p['kind'] == 'craft'}

        # #275609 uses AH 200.07g (NOT vendor 1.38g), subcrafts 布卷 for 125000c (saving 15000c), profitable!
        p_boots = plans[275609]
        self.assertFalse(p_boots['vendor'])
        self.assertEqual(p_boots['cost'], 125000)
        self.assertGreater(p_boots['profit'], 1700000)
        self.assertTrue(p_boots['partialCache'])

        # #275606 (3 lots < 8) uses AH price (not losing vendor) but gets lowLots Tier-1 demotion
        p_low = plans[275606]
        self.assertFalse(p_low['vendor'])
        self.assertTrue(p_low.get('lowLots'))
        self.assertEqual(engine._tier(p_low), 1)

        # #8210 (known random-suffix gear) stays rejected by fixed_gear even with empty variants
        self.assertFalse(engine.fixed_gear(book[8210], catalog))

        # craft_economics covers subcraft savings, BoP self-use, enchanting service, and missing mats
        by_out = engine._index_subcrafts(recipes)
        ec = engine.craft_economics([(2, 5)], 275609, 1, book, catalog, {}, prof='裁缝', spell=20, by_out=by_out)
        self.assertEqual((ec['cost'], ec['directCost'], ec['subcraftSave'], ec['exit']), (125000, 140000, 15000, 'ah'))
        self.assertGreater(ec['profit'], 1700000)

        ec_bop = engine.craft_economics([(2, 5)], 9999, 1, book, catalog, {}, prof='裁缝', by_out=by_out)
        self.assertEqual((ec_bop['cost'], ec_bop['exit'], ec_bop['isBop']), (125000, 'bop', True))
        self.assertIsNone(ec_bop['profit'])

        ec_ench = engine.craft_economics([(1, 3)], 0, 1, book, catalog, {}, prof='附魔', by_out=by_out)
        self.assertEqual((ec_ench['cost'], ec_ench['exit']), (15000, 'service'))

        ec_miss = engine.craft_economics([(1, 2), (77777, 1)], 275609, 1, book, catalog, {}, prof='裁缝', by_out=by_out)
        self.assertIsNone(ec_miss['cost'])
        self.assertEqual(ec_miss['knownCost'], 10000)
        self.assertEqual(len(ec_miss['missingMats']), 1)


if __name__=='__main__':
    unittest.main()
