"""Build a self-contained WoW tooltip database from the same snapshots as the web UI."""
import json
import tempfile
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path

import ah_prices
import encyclopedia
import halls
import market
import raid_prices
import update_raid_prices
from paths import BASE, CLIENT

NAME = 'GoldveinTips'
SOURCE = BASE / 'addon' / NAME


def lua(value):
    if isinstance(value, dict):
        return '{' + ',\n'.join(f'[{lua(k)}]={lua(v)}' for k, v in value.items()) + '}'
    if isinstance(value, (list, tuple)):
        return '{' + ','.join(map(lua, value)) + '}'
    if isinstance(value, str):
        # Lua 5.1 has no JSON \u escapes. Also disallow embedded WoW markup.
        value = ''.join(c if ord(c) >= 32 and c != '|' else ' ' for c in value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def gold(value):
    precision = 4 if value < 1 else 2
    return f'{value:,.{precision}f}'.rstrip('0').rstrip('.')


def price_lines(item, sources):
    lines = []
    for key, title in [('qiandao', '千岛'), ('local', '本机'), ('public', 'GearInsight')]:
        q = item.get(key)
        if not q:
            continue
        meta = sources.get(key, {})
        if key == 'qiandao':
            weeks = len(meta.get('weeks', []))
            if weeks:
                title += f' {weeks}周'
        else:
            title += f" {q.get('days', 30)}天"
        if meta.get('error'):
            title += ' 缓存'
            if meta.get('updated'):
                title += datetime.fromtimestamp(meta['updated']).strftime('%m/%d')
        sample = f"{q['count']}笔" if 'count' in q else f"{q['runs']}团"
        span = ''
        if 'min' in q and 'max' in q and q['min'] != q['max']:
            span = f"{gold(q['min'])}–{gold(q['max'])} 金 · "
        lines.append([f'{title} · {sample}', span + f"均价 {gold(q['mean'])} 金"])
    return lines


def rankings(data):
    """Use full dungeon ranks and supplement non-dungeon gear with the curated lists."""
    grouped = defaultdict(lambda: defaultdict(list))
    for cid, specs in halls.SPEC_DEFS.items():
        for spec in specs:
            sid = spec['id']
            dungeon = data['dungeonLoot']['gear'][cid][sid]
            positions = {int(i): dict(ranks) for i, (_, ranks) in dungeon.items()}
            for stage, slots in data['gearBis'][cid][sid].items():
                for items in slots.values():
                    for rank, (iid, *_) in enumerate(items, 1):
                        if str(iid) in dungeon:
                            continue
                        entry = positions.setdefault(int(iid), {})
                        entry[stage] = min(rank, entry.get(stage, rank))
            for iid, ranks in positions.items():
                for stage, rank in ranks.items():
                    grouped[iid][stage, cid].append((spec['name'], rank))
    result = {}
    for iid, groups in grouped.items():
        order = sorted(groups, key=lambda k: (halls.STAGE_IDS.index(k[0]), min(r for _, r in groups[k])))
        result[iid] = [[cid, stage, ' · '.join(f'{name} #{r}' for name, r in groups[stage, cid])]
                       for stage, cid in order]
    return result


def exchanges(enc):
    classes = {c['name']: c['id'] for c in halls.CLASS_DEFS}
    rewards, tokens = {}, defaultdict(list)
    with closing(enc._conn()) as con:
        for token, ids in encyclopedia.loot_token_rewards().items():
            row = con.execute('SELECT name FROM items WHERE id=?', (token,)).fetchone()
            if not row:
                continue
            for gear in enc._exchange_items(con, ids):
                iid = gear['id']
                record = con.execute('SELECT * FROM items WHERE id=?', (iid,)).fetchone()
                stats = '  '.join(s['text'] for s in enc._fmt_stats(record))
                info = f"{gear['ilvl']}级 {gear['slot']}  {gear['spec']}".rstrip()
                rewards.setdefault(token, []).append(
                    [iid, classes.get(gear['className'], ''), gear['name'], info, stats])
                tokens[iid].append([token, row['name']])
    return rewards, tokens


def snapshot(quotes, sources, enc, catalog):
    prices = {item['id']: price_lines(item, sources) for item in enc.raid_price_items(quotes)}
    rewards, tokens = exchanges(enc)
    ranks = rankings(catalog.ensure_ready())
    return dict(updated=datetime.now().strftime('%Y-%m-%d %H:%M'), count=len(prices),
                classes={c['id']: [c['name'], c['color'][1:]] for c in halls.CLASS_DEFS},
                stages={s['id']: s['short'] for s in halls.STAGES},
                prices=prices, ranks=ranks, rewards=rewards, tokens=tokens)


def write_addon(data, client=CLIENT):
    dest = client / 'Interface' / 'AddOns' / NAME
    if not client.is_dir():
        raise FileNotFoundError(f'找不到无限服目录 {client}')
    if dest.is_symlink() or dest.resolve() != dest.parent.resolve() / NAME:
        raise ValueError(f'跳过链接目录 {dest}')
    dest.mkdir(parents=True, exist_ok=True)
    toc = NAME + '.toc'
    if any(dest.iterdir()) and (not (dest / toc).is_file() or
                                b'## Title: GoldveinTips' not in (dest / toc).read_bytes()):
        raise ValueError(f'已有同名目录，未覆盖 {dest}')
    content = 'local _, ns = ...\n' + ''.join(f'ns.{k}={lua(v)}\n' for k, v in data.items())
    files = {NAME + '.lua': (SOURCE / (NAME + '.lua')).read_bytes(),
             'Data.lua': content.encode('utf-8'), toc: (SOURCE / toc).read_bytes()}
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        staged = []
        for name, payload in files.items():
            target = dest / name
            if target.is_symlink():
                raise ValueError(f'跳过链接文件 {target}')
            if target.exists() and target.read_bytes() == payload:
                continue
            path = Path(tmp) / name
            path.write_bytes(payload)
            staged.append((path, target))
        for path, target in staged:
            path.replace(target)
    return dest


def install(quotes, sources, enc, catalog):
    data = snapshot(quotes, sources, enc, catalog)
    data['ah'] = ah_prices.tooltip_data()
    dest = write_addon(data)
    print(f"金脉装备提示已同步  {data['count']} 件有价格，{len(data['ranks'])} 件有排名，"
          f"{len(data['rewards'])} 种信物，{len(data['ah'])} 个拍卖行  {dest}", flush=True)


def sync_once():
    try:
        local_added, local_notes = market.sync()
        if local_added or local_notes:
            print(f'新增 {local_added} 份本机 AH 快照', *local_notes, flush=True)
    except Exception as exc:
        print('本机 AH 扫描导入失败，跳过', exc, flush=True)
    try:
        count, notes = ah_prices.update()
        print(f'新增 {count} 份网络 AH 行情', *notes, flush=True)
    except Exception as exc:
        print('网络 AH 更新失败，保留上次行情', exc, flush=True)
    update_raid_prices.update()
    prices = raid_prices.RaidPrices()
    prices.refresh()
    enc = encyclopedia.Encyclopedia()
    install(prices.quotes, prices.sources, enc, halls.Halls(encyclopedia_engine=enc))


if __name__ == '__main__':
    sync_once()
