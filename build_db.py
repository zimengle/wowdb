"""Read the installed wowf build using wowdb's DB2 reader, with no sample fallbacks."""
import argparse
from functools import lru_cache
import sqlite3
import sys
import tempfile
from pathlib import Path

from item_prices import base_no_vendor_ids
from paths import BASE, DB, ROOT

REV = '5406c853fc91fb89e6ca96f70317ac36c560ccd5'


def installed_version(root):
    """Read the same wowf entry as CASCStorage, without opening the archives."""
    try:
        from vendor.wowdb.backend.detector import parse_build_info
        builds = parse_build_info(root / '.build.info')
    except (ImportError, OSError):
        return ''
    return next((b['version'] for b in builds if b['product'] == 'wowf'), '')


def spell_cast_seconds():
    """Share base cast durations across the planner, market and encyclopedia."""
    return _cast_table(ROOT, installed_version(ROOT))


@lru_cache(maxsize=1)
def _cast_table(root, version):
    if not version:
        return {}
    try:
        from vendor.wowdb.backend.casc_reader import CASCStorage
        from vendor.wowdb.backend.db2_parser import parse_wdc_db2
        from vendor.wowdb.backend.schema import DB2_FILE_DATA_IDS
        DB2_FILE_DATA_IDS.update({'SpellMisc.db2': 1003144, 'SpellCastTimes.db2': 1134089})
        casc = CASCStorage(root / 'Data', root, product='wowf', logger=lambda *a: None)
        casc.open()
        times = casc.extract_db2_by_fid(1134089)
        misc = casc.extract_db2_by_fid(1003144)
        if not times or not misc:
            return {}
        base_ms = {idx: fields[0] for idx, fields in parse_wdc_db2(times).records
                   if fields and isinstance(fields[0], int) and fields[0] >= 0}
        spells = parse_wdc_db2(misc)
        # Use the base difficulty only. SpellMisc[2] references SpellCastTimes.
        return {spells.relationships[rid]: base_ms[row[2]] / 1000
                for rid, row in spells.records if len(row) > 2 and not row[1]
                and row[2] in base_ms and rid in spells.relationships}
    except Exception:
        # A portable installation may only have the SQLite catalog available.
        return {}


def build(repo, root, target=DB):
    if str(repo.resolve()) not in sys.path:
        sys.path.insert(0, str(repo.resolve()))
    from backend.casc_reader import CASCStorage
    from backend.db2_parser import parse_wdc_db2, map_items_tables, map_spells_and_recipes
    from backend.schema import DB2_FILE_DATA_IDS, SECTION_DB2_FILES
    from backend.exporter import export_sqlite

    casc = CASCStorage(root / 'Data', root, product='wowf', logger=print)
    casc.open()
    if casc.active_build['product'] != 'wowf':
        raise RuntimeError('当前没有已安装的无限服客户端')
    tables = {}
    for section in ['items', 'spells']:
        for name in SECTION_DB2_FILES[section]:
            raw = casc.extract_db2_by_fid(DB2_FILE_DATA_IDS[name])
            if not raw:
                raise ValueError(f'缺少 {name}')
            tables[name] = parse_wdc_db2(raw)
            print(name, len(tables[name].records))
    items = map_items_tables(*(tables[n] for n in SECTION_DB2_FILES['items']))
    blocked = base_no_vendor_ids(tables['ItemSparse.db2'].records)
    if not blocked:
        raise ValueError('无法解析 ItemSparse 卖店标记，保留原数据库')
    spells = map_spells_and_recipes(*(tables[n] for n in SECTION_DB2_FILES['spells']))
    valid = sum(r['crafted_item_id'] > 0 and r['reagents_json'] != '[]' for r in spells)
    print(len(items), 'items', len(spells), 'spells', valid, 'crafts')
    if not (valid and items):
        raise ValueError('提取失败，保留原数据库')
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        path = Path(temp) / DB.name
        export_sqlite(Path(temp), dict(items=items, spells=spells), ['items', 'spells'])
        db = sqlite3.connect(path)
        with db:
            db.execute('CREATE TABLE no_vendor_value (item_id INTEGER PRIMARY KEY)')
            db.executemany('INSERT INTO no_vendor_value VALUES (?)', [(i,) for i in sorted(blocked)])
            db.execute('CREATE TABLE origin (product TEXT, version TEXT, upstream TEXT)')
            db.execute("INSERT INTO origin VALUES ('wowf',?,?)", (casc.active_build.get('version'), REV))
        db.close()
        path.replace(target)
    print(target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo', type=Path, default=BASE / 'vendor' / 'wowdb')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    build(args.repo, args.root)
