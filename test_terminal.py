"""python -m unittest -v test_terminal (no writes to production files)."""
import json
import sqlite3
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import engine
import market


def levels(*pairs):
    return [[price,qty,1,price*qty] for price,qty in pairs]


class TradingTests(unittest.TestCase):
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

    def test_budget_and_fee(self):
        r = dict(id=1,levels=levels((100,2),(120,4),(300,40)), sell=150, sellSource='wowdb',
                 lots=20,units=46,q1=300,low=100,history=[])
        p = engine.vendor_trade(r,325,engine.DEFAULTS)
        self.assertEqual((p['cost'],p['profit'],p['qty']),(320,130,3))
        # Flip dominated by vendor (119 * 0.95 = 113 <= sell 150) is rejected.
        loose = dict(engine.DEFAULTS, flipShare=5, minFlipRoi=0)
        self.assertIsNone(engine.flip_trade(r,300,loose))
        r['sell'] = 50
        self.assertIsNone(engine.flip_trade(r,199,loose))
        p = engine.flip_trade(r,300,loose)
        self.assertEqual((p['cost'],p['target'],p['profit']),(200,119,26))
        self.assertEqual(p['stress'],-9)
        # Default minFlipRoi=15 rejects 13% ROI thin flip.
        self.assertIsNone(engine.flip_trade(r,300,dict(engine.DEFAULTS, flipShare=5)))
        # Relist deposit reduces net and drops unprofitable flips.
        pd1 = engine.flip_trade(r,300,dict(loose, deposit=20, relists=1))
        self.assertEqual((pd1['deposit1'], pd1['profit']), (20, 6))
        self.assertIsNone(engine.flip_trade(r,300,dict(loose, deposit=20, relists=2)))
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
        r_bar = dict(spell=10,output=2,mats=[(1,2)],prof='锻造',skill=1,yieldMin=1,cd=0,cdGroup='')
        r_fin = dict(spell=11,output=3,mats=[(1,1),(2,1)],prof='锻造',skill=1,yieldMin=1,cd=0,cdGroup='')
        book = {
            1: dict(id=1,name='矿',cls=7,levels=levels((10,2),(50,10)),low=10,q1=50,lots=10,units=12,sell=0,variants=[],history=[]),
            2: dict(id=2,name='锭',cls=7,levels=levels((200,50)),low=200,q1=200,lots=20,units=50,sell=0,variants=[],history=[]),
            3: dict(id=3,name='件',cls=7,levels=levels((150,50)),low=150,q1=150,lots=20,units=50,sell=0,variants=[],history=[]),
        }
        cfg = dict(engine.DEFAULTS, subcraft='same', batches=1)
        plans = engine.analyze(book, {}, [r_bar, r_fin], {}, cfg)
        fin = next(p for p in plans if p['id']==3 and p['kind']=='craft')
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
        cfg = dict(engine.DEFAULTS, budget=10, craftGear=1, batches=1)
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
        p = engine.craft_plan(recipe,book,{}, {},engine.DEFAULTS,100)
        self.assertEqual((p['runs'],p['qty'],p['cost'],p['target']),(1,2,12,74))
        self.assertIsNone(engine.craft_plan(recipe,book,{}, {},engine.DEFAULTS,11))
        del book[1]
        self.assertIsNone(engine.craft_plan(recipe,book,{}, {},engine.DEFAULTS,20000))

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
                plans=engine.analyze(book,items,recipes,offers,engine.DEFAULTS)
                for p in plans:
                    self.assertTrue(0<p['cost']<=1000000)
                    self.assertGreaterEqual(p['profit'],p['stress'])
                    self.assertEqual(p['profit'],p['target']*p['qty']-p['fees']-p['cost'])
                    if p['kind']=='craft':
                        self.assertEqual(sum(m['cost'] for m in p['mats']),p['cost'])
                        if p.get('rawMats'):
                            self.assertEqual(sum(m['cost'] for m in p['rawMats']),p['cost'])
                    else:
                        self.assertEqual(engine.ah_cost(book[p['id']]['levels'],p['qty']),p['cost'])
                port=engine.portfolio(plans,book,recipes,offers,engine.DEFAULTS,items)
                self.assertLessEqual(port['cost'],port['budget'])
                self.assertEqual(sum(x['total'] for x in port['shopping']),port['cost'])


if __name__=='__main__':
    unittest.main()
