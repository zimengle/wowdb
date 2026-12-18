"""Export local ForeverAH snapshots without executing any SavedVariables Lua."""
import argparse
import csv
import json
import re
import tempfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

from paths import BASE, WTF

TAG = re.compile(r'"FAH1\|(\d+)\|([a-z]+)\|([^"]*)"')
LABELS = ("observedAt", "realm", "ruleset", "faction")


def blocks(path, auctions):
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            for match in TAG.finditer(line):
                stamp, name, data = match.groups()
                if (name == "auctions") == auctions:
                    yield stamp, name, data


def records(block):
    for line in block.split(";"):
        yield [unquote(s) if "%" in s else s for s in line.split(",")]


def safe(value):
    # Text fields should not become spreadsheet formulas when double-clicked.
    if value.lstrip().startswith(("=", "+", "-", "@")) and not re.fullmatch(r"-\d+(\.\d+)?", value):
        return "'" + value
    return value


def parse_tables(source):
    scans = defaultdict(lambda: defaultdict(dict))
    for stamp, name, data in blocks(source, False):
        table = scans[stamp][name]
        for key, *values in records(data):
            if key in table:
                raise ValueError(f"{stamp} 的 {name} 有重复键 {key}")
            table[key] = values[0] if name == "meta" else values
    if not scans:
        raise ValueError("未找到快照。请先在游戏内完成扫描并输入 /reload。")
    return scans


def validate(scan):
    meta, cols = scan["meta"], scan["columns"]
    for table, field in (("variants", "variantCount"), ("prices", "itemCount"), ("items", "itemCount")):
        if len(scan[table]) != int(meta[field]):
            raise ValueError(f"{table} 条数与快照不符")
        for values in scan[table].values():
            if len(values) + 1 != len(cols[table]):
                raise ValueError(f"{table} 字段数量与快照不符")
    if scan["prices"].keys() != scan["items"].keys():
        raise ValueError("价格汇总和物品资料的物品 ID 不一致")
    if not 0 < int(meta["rows"]) == int(meta["expected"]):
        raise ValueError("挂单总数与服务器返回条数不符")


def export_one(source, out, stamp, scan):
    validate(scan)
    meta, cols = scan["meta"], scan["columns"]
    time = datetime.fromtimestamp(int(stamp)).strftime("%Y%m%d_%H%M%S")
    label = re.sub(r"[^a-zA-Z0-9_-]", "_", meta["ruleset"] + "_" + meta["faction"])
    dest = out / (f"{time}_{label}" + ("" if meta["complete"] == "1" else "_INCOMPLETE"))
    if dest.exists():
        print(f"已存在，跳过 {dest}")
        return
    market = [safe(meta[key]) for key in LABELS]
    total = int(meta["rows"])
    if total > source.stat().st_size:
        raise ValueError("文件大小与声明的挂单数不符")
    seen = bytearray(total)
    variants = {key: list(map(safe, row)) for key, row in scan["variants"].items()}
    items = {key: list(map(safe, row)) for key, row in scan["items"].items()}
    missing = [""] * (len(cols["items"]) - 1)
    with tempfile.TemporaryDirectory(dir=out) as staging:
        folder = Path(staging) / dest.name
        folder.mkdir()
        with (folder / "auctions.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            write = csv.writer(stream).writerow
            write([*LABELS, *cols["auctions"], *cols["variants"][2:], *cols["items"][1:]])
            invalid = quantity = buyouts = 0
            for observed, _, data in blocks(source, True):
                if observed != stamp:
                    continue
                for row in records(data):
                    if len(row) != len(cols["auctions"]):
                        raise ValueError("挂单行字段数量异常")
                    index, item, variant = int(row[0]), row[1], variants[row[2]]
                    if not 0 <= index < total or seen[index] or variant[0] != item:
                        raise ValueError(f"挂单 {index} 索引重复、越界或关联物品错误")
                    seen[index] = 1
                    if row[-1]:
                        invalid += 1
                    else:
                        quantity += int(row[3])
                        buyouts += int(row[6]) > 0
                        if item not in items:
                            raise ValueError(f"挂单 {index} 无物品资料行")
                    write([*market, *map(safe, row), *variant[1:], *items.get(item, missing)])
        if not all(seen) or (invalid, quantity, buyouts) != tuple(
            int(meta[key]) for key in ("invalid", "quantity", "buyoutCount")
        ):
            raise ValueError("挂单缺失或数量校验失败。请等待游戏写盘完成后重试。")
        with (folder / "prices.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            write = csv.writer(stream).writerow
            write([*LABELS, *cols["prices"], *cols["items"][1:]])
            for item, values in scan["prices"].items():
                write([*market, safe(item), *map(safe, values), *items[item]])
        (folder / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        folder.rename(dest)
    print(f"{meta['key']}  {total} 条挂单，{meta['itemCount']} 种物品，异常 {invalid} 条\n{dest}")


def main():
    parser = argparse.ArgumentParser(description="导出无限拍卖快照，默认查找最近写入的 ForeverAH.lua")
    parser.add_argument("source", nargs="?", type=Path)
    parser.add_argument("--out", type=Path, default=BASE / "Exports")
    args = parser.parse_args()
    source = args.source
    if source is None:
        source = max(WTF.glob("*/SavedVariables/ForeverAH.lua"), key=lambda p: p.stat().st_mtime, default=None)
    if not source:
        raise ValueError("找不到 ForeverAH.lua。请在游戏内扫描完成后输入 /reload。")
    scans = parse_tables(source)
    args.out.mkdir(parents=True, exist_ok=True)
    for stamp, scan in sorted(scans.items(), reverse=True):
        export_one(source, args.out, stamp, scan)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, IndexError) as exc:
        raise SystemExit(f"导出失败，{exc}")
