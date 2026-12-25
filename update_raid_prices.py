"""Fetch public WoW Forever gold-run aggregates. Run directly or from server.py."""
import argparse
from datetime import date
from http.client import HTTPException
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from paths import BASE

CACHE = BASE / 'data' / 'raid_online.json'
QIANDAO_URL = 'https://qiandao.com/wow-auction-web/v1/raid-prices/weekly?scope=all&weeks=4'
GI_URL = 'https://gearinsight.cn/api/wow/forever/gprice/stats'
MAX_BYTES = 8 * 1024 * 1024


def fetch(url):
    req = Request(url, headers={'User-Agent': 'Goldvein/1.0 (WoW Forever price reader)',
                                'Accept': 'application/json'})
    with urlopen(req, timeout=10) as response:
        if response.geturl() != url:
            raise ValueError('unexpected redirect')
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('response too large')
    return json.loads(data)


def integer(n, *, minimum=1):
    if type(n) is not int or not minimum <= n < 10**9:
        raise ValueError('invalid count or ID')
    return n


def gold(n, scale=1):
    if type(n) not in (int, float) or not 0 < n < scale * 10**9:
        raise ValueError('invalid price')
    return round(n / scale, 4)


def qiandao(payload):
    d = payload['data']
    if payload['code'] != 0 or d['scope'] != 'all' or d['raidCode'] != 'all':
        raise ValueError('invalid scope')
    weeks = [date.fromisoformat(w['weekStart']).isoformat() for w in d['weeks']]
    kpi = d['kpi']
    if len(set(weeks)) != 4 or len(weeks) != 4 or len(d['items']) != kpi['totalDistinctItems']:
        raise ValueError('incomplete report')
    rows = {}
    for item in d['items']:
        # A suffix-specific price cannot be applied to the base item.
        if item['suffixId'] != 0:
            continue
        iid = integer(item['itemId'])
        weekly = []
        for w in item['weekly']:
            if w is None:
                continue
            if w['weekStart'] not in weeks:
                raise ValueError('unexpected week')
            weekly.append(dict(start=w['weekStart'], mean=gold(w['avgPriceCopper'], 10000),
                               count=integer(w['saleCount'])))
        count = integer(item['totalSaleCount'])
        if iid in rows or sum(w['count'] for w in weekly) != count:
            raise ValueError('inconsistent item sales')
        rows[iid] = dict(median=gold(item['medianPriceCopper'], 10000),
                         mean=gold(item['overallAvgCopper'], 10000),
                         min=gold(item['minPriceCopper'], 10000), max=gold(item['maxPriceCopper'], 10000),
                         count=count, runs=integer(item['distinctRunCount']), weekly=weekly)
    if not rows:
        raise ValueError('empty report')
    return dict(rows=rows, weeks=weeks, runs=integer(kpi['totalWindowRuns']))


def gearinsight(d):
    if d['ok'] is not True or type(d['ready']) is not bool:
        raise ValueError('invalid GI response')
    days = integer(d['windowDays'])
    result = dict(rows={}, runs=integer(d['runs'], minimum=0), days=days, ready=d['ready'])
    if not d['ready']:
        return result
    if len(d['items']) != d['nItems']:
        raise ValueError('incomplete GI report')
    for item in d['items']:
        runs = integer(item['nRaids'])
        result['rows'][integer(item['id'])] = dict(
            median=gold(item['median']), mean=gold(item['avg']), days=days, runs=runs,
            lowSample=item.get('tier') == 'low' or runs < 3)
    return result


SOURCES = {'qiandao': ('千岛', QIANDAO_URL, qiandao), 'public': ('GearInsight', GI_URL, gearinsight)}


def read_cache(path=CACHE):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            return {}
        for key in data:
            data[key]['rows'] = {int(i): row for i, row in data[key]['rows'].items()}
        return data
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


def update(path=CACHE):
    data = read_cache(path)
    for key, (_, url, parse) in SOURCES.items():
        try:
            report = parse(fetch(url))
            data[key] = dict(report, updated=int(time.time()))
        except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            error = '网络异常' if isinstance(exc, (OSError, HTTPException)) else '数据校验失败'
            if isinstance(exc, HTTPError):
                error = f'HTTP {exc.code}'
                exc.close()
            data.setdefault(key, dict(rows={}))['error'] = error
        data[key]['checked'] = int(time.time())
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        temp.write_text(json.dumps(data, separators=(',', ':'), allow_nan=False), encoding='utf-8')
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return data


def export_public(reports, path):
    """Portable public prices for browsers connected to a pre-update server."""
    from encyclopedia import Encyclopedia
    quotes, sources = {}, {}
    for key in SOURCES:
        report = reports.get(key, {})
        sources[key] = {k: v for k, v in report.items() if k != 'rows'}
        for iid, price in report.get('rows', {}).items():
            quotes.setdefault(iid, {})[key] = price
    if not quotes:
        raise ValueError('没有可导出的网络价格')
    rows = Encyclopedia().raid_price_items(quotes)
    if not rows:
        raise ValueError('未匹配到装备，请先加载交易台数据库')
    path.write_text(json.dumps(dict(format='goldvein-prices-v1', rows=rows, sources=sources),
                               ensure_ascii=False, allow_nan=False, separators=(',', ':')), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--export', action='store_true', help='同时导出仅含公开价格的浏览器导入文件')
    args = parser.parse_args()
    reports = update()
    if args.export:
        export_path = CACHE.with_name('raid_public.json')
        export_public(reports, export_path)
        print('已导出', export_path)
    for key, (name, _, _) in SOURCES.items():
        report = reports[key]
        note = report.get('error') or ('样本不足' if report.get('ready') is False else '更新完成')
        print(f"{name} {note} · 缓存 {len(report['rows'])} 种物品")
    raise SystemExit(int(any(r.get('error') for r in reports.values())))
