import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from raid_prices import RaidPrices, WINDOW, public_prices
import update_raid_prices as online


NOW = 1800000000


def report():
    row = dict(itemId=278208, suffixId=0, medianPriceCopper=3250000, overallAvgCopper=4875000,
               minPriceCopper=3000000, maxPriceCopper=10000000, totalSaleCount=4, distinctRunCount=4,
               weekly=[None, dict(weekStart='2026-12-17', avgPriceCopper=4875000, saleCount=4), None, None])
    return dict(code=0, data=dict(scope='all', raidCode='all',
                weeks=[dict(weekStart=f'2026-12-{d:02}') for d in (24,17,10,3)],
                items=[row, dict(row, suffixId=100, itemId=8)], kpi=dict(totalDistinctItems=2, totalWindowRuns=139)))


def gi():
    return dict(ok=True, ready=True, windowDays=30, runs=35, nItems=1,
                items=[dict(id=278208, avg=180, median=170, nRaids=12)])


def entry(gold, ts=NOW, kind=1, item=278208):
    return ('{type=%d,time=%d,zhuangbei="|cnIQ4:|Hitem:%d:0|h[物品]|h|r",'
            'jine=%s,maijia="买家",log={{money=30}}}' % (kind, ts, item, gold))


class RaidPriceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / 'test' / 'SavedVariables' / 'BGNext.lua'
        self.path.parent.mkdir(parents=True)
        self.args = self.root / 'raid.sqlite', self.root, self.root / 'DataPack.lua'
        self.prices = RaidPrices(*self.args)

    def write(self, *rows):
        self.path.write_text('BiaoGe = { HSforever = { auctionLog = {' + ','.join(rows) +
                             '}, boss1 = {jine1=500} }, other = {auctionLog={' + entry(800) + '}} }',
                             encoding='utf-8-sig')

    def test_only_successful_sales_in_window(self):
        self.write(entry('"130"', NOW-10), entry(160), entry(50, kind=2), entry(70, kind=3),
                   entry(0), entry(-1), entry('"异常"'), entry(400, NOW-WINDOW-1), entry(650, NOW+1))
        self.prices.refresh(NOW)
        q = self.prices.quotes[278208]['local']
        self.assertEqual(q, dict(median=145, mean=145, min=130, max=160, count=2,
                                 recent=[(NOW, 160), (NOW-10, 130)]))
        self.assertNotIn('买家', str(self.prices.quotes))
        self.assertNotIn('买家'.encode(), self.args[0].read_bytes())

    def test_repeat_refresh_corrections_and_expiry(self):
        self.write(entry(100), entry(120))
        self.prices.refresh(NOW)
        self.prices.refresh(NOW+65)
        self.assertEqual(self.prices.quotes[278208]['local']['count'], 2)
        self.write(entry(100, kind=2), entry(130))
        self.prices.refresh(NOW+130)
        self.path.unlink()
        restored = RaidPrices(*self.args)
        restored.refresh(NOW+200)
        self.assertEqual(restored.quotes[278208]['local']['recent'], [(NOW, 130)])
        restored.refresh(NOW+WINDOW+1)
        self.assertEqual(restored.quotes, {})

    def test_incomplete_save_does_not_replace_prices(self):
        self.write(entry(125))
        self.prices.refresh(NOW)
        self.path.write_text('BiaoGe = { HSforever = {', encoding='utf-8')
        with self.assertLogs(level='WARNING'):
            self.prices.refresh(NOW+100)
        self.assertEqual(self.prices.quotes[278208]['local']['median'], 125)

    def test_public_stats_are_separate(self):
        self.assertEqual(public_prices('GIF_PACK={gp={n=2,d=30,ok=false,i={[1]={99,99,1}}}}'), {})
        self.write(entry(125))
        self.args[2].write_text('GIF_PACK={gp={n=15,d=30,ok=true,i={[278208]={350,300,4,1},'
                                '[5]={0,0,0}}}}', encoding='utf-8')
        self.prices.refresh(NOW)
        self.assertEqual(set(self.prices.quotes), {278208})
        row = self.prices.quotes[278208]
        self.assertEqual(row['local']['median'], 125)
        self.assertEqual(row['public'], dict(mean=350, median=300, runs=4, lowSample=True, days=30))

    def test_cross_source_merge_and_partial_failure(self):
        self.write(entry(130), entry(160))
        with patch.object(online, 'fetch', side_effect=[report(), gi(), TimeoutError(), dict(gi(), ready=False)]):
            online.update(self.prices.cache)
            self.prices.refresh(NOW)
            self.assertEqual(set(self.prices.quotes), {278208})
            row = self.prices.quotes[278208]
            self.assertEqual(row['local']['median'], 145)
            self.assertEqual(row['qiandao']['median'], 325)
            self.assertEqual(row['qiandao']['weekly'][0]['mean'], 487.5)
            self.assertEqual(row['public']['median'], 170)
            online.update(self.prices.cache)
            reread = RaidPrices(*self.args)
            reread.refresh(NOW)
            self.assertEqual(reread.quotes[278208]['qiandao'], row['qiandao'])
            self.assertIn('error', reread.sources['qiandao'])
            self.assertNotIn('public', reread.quotes[278208])
            self.assertEqual(reread.quotes[278208]['local']['count'], 2)

    def test_invalid_report_cannot_replace_good_cache(self):
        bad = report()
        bad['data']['items'][0]['totalSaleCount'] = 45
        with patch.object(online, 'fetch', side_effect=[report(), gi(), bad, ValueError('bad json')]):
            first = online.update(self.prices.cache)
            last = online.update(self.prices.cache)
        for key in first:
            self.assertIn('error', last[key])
            self.assertEqual(first[key]['rows'], last[key]['rows'])
            self.assertEqual(first[key]['updated'], last[key]['updated'])

    def test_export_has_public_rows_only(self):
        out = self.root / 'raid_public.json'
        reports = dict(qiandao=online.qiandao(report()), public=online.gearinsight(gi()),
                       local={'rows': {278208: {'buyer': 'private'}}})
        with patch('encyclopedia.Encyclopedia') as enc:
            enc.return_value.raid_price_items.side_effect = lambda quotes: [
                dict(id=iid, **values) for iid, values in quotes.items()]
            online.export_public(reports, out)
        payload = json.loads(out.read_text(encoding='utf-8'))
        self.assertEqual(payload['format'], 'goldvein-prices-v1')
        self.assertEqual(set(payload['sources']), {'public', 'qiandao'})
        self.assertEqual(len(payload['rows']), 1)
        self.assertEqual(set(payload['rows'][0]), {'id', 'qiandao', 'public'})


if __name__ == '__main__':
    unittest.main()
