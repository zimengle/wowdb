"""Read-only BGNext auction results and optional GearInsight public gold prices."""
from collections import Counter, defaultdict
from contextlib import closing
import logging
import re
import sqlite3
from statistics import median
import time

from leveling import parse_lua
from paths import BASE, CLIENT, WTF
import update_raid_prices

DAY = 86400
WINDOW = 30 * DAY
PACK = CLIENT / 'Interface' / 'AddOns' / 'GearInsight_Forever' / 'DataPack.lua'


def auction_results(text, now):
    """Read final outcomes only. BGNext also records a starting price on failed auctions."""
    marker = re.search(r'(?m)^\s*BiaoGe\s*=\s*(?=\{)', text)
    if not marker:
        raise ValueError('缺少 BiaoGe')
    root, _ = parse_lua(text, marker.end())
    if not isinstance(root, dict):
        raise ValueError('BiaoGe 格式异常')
    seen = Counter()
    for raid, sheet in root.items():
        if not str(raid).endswith('forever') or not isinstance(sheet, dict):
            continue
        log = sheet.get('auctionLog')
        if isinstance(log, dict):
            log = [log[k] for k in sorted(k for k in log if isinstance(k, int))]
        if not isinstance(log, list):
            continue
        for row in log:
            if not isinstance(row, dict) or type(row.get('type')) is not int or row['type'] not in (1, 2):
                continue
            link = re.search(r'(?:\|H|^)item:(\d{1,9})(?=[:|]|$)', str(row.get('zhuangbei', '')))
            ts = row.get('time')
            if not link or type(ts) is not int or not now - WINDOW <= ts <= now:
                continue
            iid = int(link[1])
            gold = str(row.get('jine', '')).strip()
            if not iid or (row['type'] == 1 and not re.fullmatch(r'[1-9]\d{0,8}', gold)):
                continue
            # The same file may be scanned repeatedly. Keep distinct copies sold in one second.
            key = (iid, ts)
            seen[key] += 1
            yield (*key, seen[key], int(gold) if row['type'] == 1 else 0)


def public_prices(text):
    """Only accept the updater's published aggregate block, never execute Lua."""
    marker = re.search(r'(?:\bgp|\["gp"\])\s*=\s*(?=\{)', text)
    if not marker:
        return {}
    gp, _ = parse_lua(text, marker.end())
    if not isinstance(gp, dict) or gp.get('ok') is not True or not isinstance(gp.get('i'), dict):
        return {}
    days = gp.get('d', 30)
    if type(days) is not int or not 0 < days <= 365:
        return {}
    result = {}
    for iid, values in gp['i'].items():
        if type(iid) is not int or not 0 < iid < 10**9 or not isinstance(values, list) or len(values) < 3:
            continue
        avg, mid, runs = values[:3]
        if type(runs) is int and runs > 0 and all(type(n) in (int, float) and 0 < n < 10**9 for n in (avg, mid)):
            result[iid] = dict(mean=avg, median=mid, runs=runs, days=days,
                               lowSample=runs < 3 or values[3:4] == [1])
    return result


class RaidPrices:
    def __init__(self, path=BASE / 'data' / 'raid_prices.sqlite', wtf=WTF, pack=PACK):
        self.path, self.wtf, self.pack = path, wtf, pack
        self.cache = path.with_name(update_raid_prices.CACHE.name)
        self.sources = {}
        self.signature = None
        self.next_check = 0
        self.quotes = {}
        self.revision = 0

    def refresh(self, now=None):
        """Called under Terminal.lock. Publish a new immutable snapshot after a successful read."""
        now = int(time.time()) if now is None else now
        files = sorted(self.wtf.glob('*/SavedVariables/BGNext.lua'))
        if self.pack.is_file():
            files.append(self.pack)
        signature = (tuple((p, p.stat().st_mtime_ns, p.stat().st_size) for p in files),
                     self.cache.stat().st_mtime_ns if self.cache.is_file() else 0)
        if self.signature == signature and now < self.next_check:
            return
        next_check = now + 3600
        public, results = {}, []
        for path in files:
            try:
                text = path.read_text(encoding='utf-8-sig')
                if path == self.pack:
                    public = public_prices(text)
                else:
                    results.extend(list(auction_results(text, now)))
            except (OSError, ValueError, TypeError, RecursionError):
                next_check = now + 60
                logging.warning('无法解析 %s，将在下次检查时重试', path.name)

        reports = update_raid_prices.read_cache(self.cache)
        sources, quotes = {}, {}
        for key in update_raid_prices.SOURCES:
            report = reports.get(key, {})
            sources[key] = {k: v for k, v in report.items() if k != 'rows'}
            rows = report.get('rows', {})
            if key == 'public' and public and (not rows or self.pack.stat().st_mtime > report['updated']):
                rows = public
                sources[key] = dict(pack=True, updated=int(self.pack.stat().st_mtime))
            for iid, stats in rows.items():
                quotes.setdefault(iid, {})[key] = stats
        if results or self.path.exists():
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS sales (
                    item INTEGER, ts INTEGER, seq INTEGER, gold INTEGER, PRIMARY KEY(item,ts,seq)
                ) WITHOUT ROWID""")
                db.executemany("""INSERT INTO sales VALUES (?,?,?,?)
                    ON CONFLICT(item,ts,seq) DO UPDATE SET gold=excluded.gold
                    WHERE gold<>excluded.gold""", results)
                db.execute('DELETE FROM sales WHERE ts < ? OR gold = 0', (now - WINDOW,))
                by_item = defaultdict(list)
                for iid, ts, gold in db.execute('SELECT item,ts,gold FROM sales WHERE ts<=? ORDER BY ts DESC,seq DESC', (now,)):
                    by_item[iid].append((ts, gold))
                for iid, sales in by_item.items():
                    next_check = min(next_check, sales[-1][0] + WINDOW + 1)
                    prices = [g for _, g in sales]
                    quotes.setdefault(iid, {})['local'] = dict(
                        median=median(prices), mean=round(sum(prices) / len(prices), 2),
                        min=min(prices), max=max(prices), count=len(prices), recent=sales[:5])
        if quotes != self.quotes or sources != self.sources:
            self.sources = sources
            self.quotes = quotes
            self.revision = time.time_ns() // 1000
        self.signature = signature
        self.next_check = next_check
