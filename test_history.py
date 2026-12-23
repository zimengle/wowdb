"""Synthetic fixtures are always imported into an isolated temporary database."""
from contextlib import closing, redirect_stdout
import io
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

import export as fah
import importer
import market


def fixture(ts, price=120, item=14048, faction='Horde', complete=True, qty=5):
    m=dict(observedAt=ts,region='5',ruleset='PvE',realm='',faction=faction,
           key='5/PvE//'+faction,complete=int(complete),expected=1,rows=1,quantity=qty,
           variantCount=1,itemCount=1,buyoutCount=int(price>0),invalid=0,build=71427,currency='copper')
    def tag(k,values):
        return '"FAH1|'+str(ts)+'|'+k+'|'+';'.join(','.join(map(str,v)) for v in values)+'",\n'
    def cols(name,keys,n):
        return [name]+keys+['field']*(n-len(keys))
    columns=[cols('items',['itemID','itemName'],19),cols('variants',['variantID','itemID','name'],21),
             cols('prices',['itemID','auctionCount'],15),cols('auctions',['index','itemID','variantID'],16)+['issue']]
    prices=[item,1,qty,1,qty,0,0,price*qty,price,qty,price,price,price,price,price] if price else [
        item,1,qty,0,0,1,qty,0,'',0,'','','','','']
    return (tag('meta',m.items())+tag('columns',columns)+tag('items',[[item]+['']*18])+
            tag('variants',[[1,item,'测试变体']+['']*18])+tag('prices',[prices])+
            tag('auctions',[[0,item,1,qty,0,0,price*qty]+['']*10]))


class ImportTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        for mod,k,p in ((market,'HISTORY','history.sqlite'),(market,'WTF','account'),
                        (importer,'INBOX','incoming'),(importer,'EXPORTS','out')):
            ctx=patch.object(mod,k,self.root/p)
            ctx.start()
            self.addCleanup(ctx.stop)
        market.initialize()
        self.key='5/PvE//Horde'
        self.ts=int(time.time())-90000

    def put(self,content):
        p=self.root/'sample.lua'
        p.write_text(content,encoding='utf8')
        return [e['status'] for e in importer.ingest(p)]

    def test_backfill_market_isolation_and_gaps(self):
        t=self.ts
        self.assertEqual(self.put(fixture(t+3,160)+fixture(t,120)),['added','added'])
        self.assertEqual(self.put(fixture(t)),['duplicate'])
        self.assertEqual(self.put(fixture(t+1,135,item=14049)),['added'])
        self.assertEqual(self.put(fixture(t+2,0)),['added'])
        self.assertEqual(self.put(fixture(t,40,faction='Alliance')),['added'])
        self.assertEqual(market.timeline(self.key,14048,t+3),
            [[t,120,120,5],[t+1,None,None,None],[t+2,None,None,0],[t+3,160,160,5]])
        self.assertEqual(market.timeline(self.key,14048,t),[[t,120,120,5]])
        self.assertEqual(importer.recent()['archived'],5)
        self.assertEqual(len(importer.recent()['logs']),6)
        self.assertEqual(len(list((self.root/'archives').glob('*.zip'))),4)
        with zipfile.ZipFile(next((self.root/'archives').glob('*.zip'))) as z:
            self.assertIn(b'FAH1|',z.read('ForeverAH.lua'))

    def test_reject_bad_inputs_and_keep_prior(self):
        t=self.ts
        original=fixture(t)
        self.assertEqual(self.put(original),['added'])
        self.assertEqual(self.put(fixture(t,qty=8)),['failed'])
        self.assertEqual(self.put(fixture(t+1,complete=False)),['incomplete'])
        self.assertEqual(self.put(fixture(t+2).replace('0,0,600,','0,0,500,')),['failed'])
        self.assertEqual(self.put('invalid lua'),['failed'])
        self.assertEqual(len(market.scans()),1)
        self.assertEqual(market.series(self.key,14048,t+3),[[t,120,120,5]])

    def test_stable_files_replacement_and_legacy_archive(self):
        watcher=importer.Monitor()
        file=importer.INBOX/'copy.lua.bak'
        file.write_text('partial',encoding='utf8')
        self.assertFalse(watcher.poll())
        file.write_text(fixture(self.ts),encoding='utf8')
        self.assertFalse(watcher.poll())
        self.assertEqual(watcher.poll()[0]['status'],'added')
        self.assertFalse(watcher.poll())
        # Touching the same snapshot during automatic background poll skips logging a duplicate row.
        before_logs=len(importer.recent(100)['logs'])
        file.write_text(fixture(self.ts)+'-- rewrite\n',encoding='utf8')
        self.assertFalse(watcher.poll())
        self.assertEqual(watcher.poll()[0]['status'],'duplicate')
        self.assertEqual(len(importer.recent(100)['logs']),before_logs)
        with closing(market.connect()) as db,db:
            db.execute('delete from archives')
        self.assertEqual(watcher.poll(True)[0]['status'],'archived')
        file.write_text(fixture(self.ts+10,2000),encoding='utf8')
        self.assertFalse(watcher.poll())
        self.assertEqual(watcher.poll()[0]['status'],'added')
        self.assertEqual(len(market.scans()),2)

    def test_csv_round_trip(self):
        source=self.root/'input.lua'
        source.write_text(fixture(self.ts),encoding='utf8')
        importer.EXPORTS.mkdir()
        with redirect_stdout(io.StringIO()):
            for stamp,scan in fah.parse_tables(source).items():
                fah.export_one(source,importer.EXPORTS,stamp,scan)
        self.assertEqual(importer.Monitor().poll(True)[0]['status'],'added')
        self.assertEqual(market.timeline(self.key,14048,self.ts),[[self.ts,120,120,5]])
        self.assertEqual(importer.ingest(source)[0]['status'],'duplicate')
