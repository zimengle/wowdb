import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import ah_prices as ah
import market


SLUG = 'normal-horde'
TS = 1700000000


def listing(iid, price, ts=TS):
    return dict(item=dict(itemId=iid, nameCn='物品', classId=7, quality=1),
                quoteSnapshotTsMs=ts*1000, isOnsale=True, suffixId=0,
                lowestPrice=price, onsaleCount=100, listingCount=8)


def page(*rows, more=False):
    return dict(rows=rows, totalCount=2, marketCoverageState='full',
                hasMore=more, nextCursor='next' if more else '')


class AuctionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for ctx in [patch.object(market, 'HISTORY', Path(tmp.name)/'market.db'),
                    patch.dict('os.environ', GOLDVEIN_AH_MARKETS=SLUG),
                    patch.object(ah.time, 'sleep')]:
            ctx.start()
            self.addCleanup(ctx.stop)
        market.initialize()
        self.version = dict(versions={SLUG: dict(publishedTsMs=TS*1000, version='2:1:1')})

    def test_cursor_and_skip_unchanged_market(self):
        with patch.object(ah, 'request', side_effect=[self.version, page(listing(10, 700), more=True),
                                                       page(listing(11, 999)), self.version]) as get:
            self.assertEqual(ah.update(lambda _: None), (1, []))
            self.assertEqual(get.call_args.kwargs['cursor'], 'next')
            self.assertEqual(ah.update(lambda _: None), (0, []))
            self.assertEqual(get.call_count, 4)
        self.assertEqual(len(ah.scans()), 1)
        self.assertEqual(ah.tooltip_data()[SLUG][2][10], (700, 100))
        r = market.load(ah.key(SLUG), TS, {})[10]
        self.assertEqual((r['median'], r['levels'][0][1]), (0, 1))

    def test_reject_incomplete_mixed_or_duplicate_pages(self):
        bad = [page(listing(10, 780)), page(listing(10, 780), listing(10, 810)),
               page(listing(10, 780), listing(11, 810, TS+1)),
               page(listing(10, 780), listing(11, 0))]
        for result in bad:
            with patch.object(ah, 'request', return_value=result), self.assertRaises(ValueError):
                ah.overview(None, SLUG, TS*1000)
        self.assertFalse(ah.scans())

    def test_partial_pages_resume_only_for_matching_version(self):
        first = page(listing(10, 780), more=True)
        with patch.object(ah, 'request', side_effect=[first, OSError()]), self.assertRaises(OSError):
            ah.overview(None, SLUG, TS*1000, version='v1')
        self.assertFalse(ah.scans())
        with patch.object(ah, 'request', return_value=page(listing(11, 880))) as fetch:
            rows = ah.overview(None, SLUG, TS*1000, version='v1')
            self.assertEqual(set(rows), {10, 11})
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(fetch.call_args.kwargs['cursor'], 'next')
        with patch.object(ah, 'request', return_value=page(listing(12, 500),listing(13, 600))) as fetch:
            rows = ah.overview(None, SLUG, TS*1000, version='v2')
            self.assertEqual(set(rows), {12, 13})
            self.assertNotIn('cursor', fetch.call_args.kwargs)

    def test_newer_revision_removes_absent_items_and_keeps_history(self):
        first = ah.row_of(12, '草药', None, None, 780, 3, 1, False)
        second = ah.row_of(13, '矿石', 7, 1, 500, 4, 2, False)
        self.assertTrue(ah.publish(SLUG, TS, '1', '千岛', {12:first, 13:second}))
        self.assertTrue(ah.publish(SLUG, TS+1, '2', '千岛', {13:second}))
        self.assertFalse(ah.publish(SLUG, TS, '1', '旧行情', {12:first}))
        self.assertEqual(ah.scans()[0]['removed'], 1)
        self.assertEqual(ah.scans()[0]['changed'], 0)
        self.assertNotIn(12, ah.tooltip_data()[SLUG][2])
        self.assertEqual(market.timeline(ah.key(SLUG), 12, TS+1), [[TS,780,None,3],[TS+1,None,None,None]])

    def test_backup_aggregates_variants_and_tooltip_prefers_freshest(self):
        with ah.closing(market.connect()) as db, db:
            local = dict(key='5/PvE//Horde', observedAt=str(TS-10), source='replicate')
            db.execute('INSERT INTO scans VALUES(?,?,?,?)', (local['key'], TS-10, json.dumps(local), b''))
            db.execute('INSERT INTO history VALUES(?,?,?,?,?,?)', (local['key'], 12, TS-10, 650.0, 700.0, 5))
            db.execute('INSERT INTO history VALUES(?,?,?,?,?,?)', (local['key'], 99, TS-10, 0.0, 0.0, 1))
        self.assertFalse(ah.scans())
        self.assertEqual(ah.tooltip_data()[SLUG], ['本机扫描', TS-10, {12: (650, 5)}])
        index = dict(houses=[dict(key=SLUG, updated=TS)])
        row = dict(id=12, n='装备', c=4, q=2, min=900, l=1, qty=1)
        backup = dict(key=SLUG, snapshot=dict(house=dict(key=SLUG),time=TS,items=1,listings=2),
                      items=[row,dict(row, min=700)])
        with patch.object(ah, 'request', side_effect=OSError()), \
                patch.object(ah, 'fetch', side_effect=[index,backup,index]) as fetch:
            self.assertEqual(ah.update(lambda _: None)[0], 1)
            self.assertEqual(ah.update(lambda _: None)[0], 0)
            self.assertEqual(fetch.call_count, 3)
        self.assertEqual(ah.tooltip_data()[SLUG], ['无限图鉴 · WIRUS', TS, {12: (700, 2)}])
        self.assertEqual(len(ah.scans()), 1)
        with ah.closing(market.connect()) as db, db:
            newer = dict(key='5/PvE//Horde', observedAt=str(TS+10), source='replicate')
            db.execute('INSERT INTO scans VALUES(?,?,?,?)', (newer['key'], TS+10, json.dumps(newer), b''))
            db.execute('INSERT INTO history VALUES(?,?,?,?,?,?)', (newer['key'], 12, TS+10, 680.0, 720.0, 9))
        self.assertEqual(ah.tooltip_data()[SLUG], ['本机扫描', TS+10, {12: (680, 9)}])

    def test_depth_matches_only_the_requested_snapshot(self):
        packet = dict(exactMetrics=dict(ladderSnapshotTsMs=TS*1000, quoteSnapshotTsMs=TS*1000,
                                        onsaleCount=12, lowestPrice=500),
                      priceLevels=[dict(quantity=2, cumQty=2, cumCost=1000, listingCount=1)])
        with patch.object(ah, 'request', return_value=packet):
            self.assertEqual(ah.depth(ah.key(SLUG), TS, 22, 500, 12), [[500, 2, 1, 1000]])
            self.assertEqual(ah.depth(ah.key(SLUG), TS-1, 22, 500, 12), [])
