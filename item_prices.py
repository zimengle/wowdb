"""Vendor payouts in wowf. A positive ItemSparse SellPrice alone isn't sufficient."""
from contextlib import closing
from functools import lru_cache
import logging
import sqlite3
import struct
import sys

from paths import BASE, CLIENT, DB, ROOT

NO_VENDOR_VALUE = 0x1000  # ItemSparse.Flags[1], ITEM_FLAG2_NO_VENDOR_VALUE
ITEM_SPARSE_HASH = 0x919BE54E


def dbc_records(path=CLIENT / 'Cache' / 'ADB' / 'zhCN' / 'DBCache.bin'):
    """Yield complete XFTH v9 records in patch order, including removals."""
    try:
        data = path.read_bytes()
    except OSError:
        return
    if data[:4] != b'XFTH':
        return
    pos = 44
    while pos + 32 <= len(data):
        magic, _, _, _, table, rid, size, state = struct.unpack_from('<4sIIIIIIB', data, pos)
        pos += 32
        if magic != b'XFTH' or pos + size > len(data):
            break
        yield table, rid, state, data[pos:pos + size]
        pos += size


def sparse_parts(blob):
    """Split a wowf 1.60.1 ItemSparse record into strings, fixed fields and flags."""
    parts = blob.split(b'\0', 5)
    if len(parts) != 6 or not 301 <= len(parts[5]) < 386:
        return None
    fixed = parts[5]
    return parts[:5], fixed, struct.unpack_from('<5I', fixed, 200)


def _no_value(blob):
    parts = sparse_parts(blob)
    if parts is None:
        return None
    _, _, flags = parts
    return bool(flags[1] & NO_VENDOR_VALUE)


def base_no_vendor_ids(records):
    return {int(iid) for iid, fields in records
            if len(fields) > 1 and isinstance(fields[1], (bytes, bytearray)) and _no_value(fields[1])}


def _base_ids(path=DB):
    # New exports include the flag for use without access to the game directory.
    if path.is_file():
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='no_vendor_value'").fetchone():
                return {iid for iid, in db.execute('SELECT item_id FROM no_vendor_value')}

    # Older wowdb exports only contain the nominal price. Read the original flags once.
    repo = BASE / 'vendor' / 'wowdb'
    if (ROOT / 'Data').is_dir() and repo.is_dir():
        if str(repo) not in sys.path:
            sys.path.insert(0, str(repo))
        from backend.casc_reader import CASCStorage, CASCError
        from backend.db2_parser import parse_wdc_db2, DB2ParseError
        from backend.schema import DB2_FILE_DATA_IDS
        try:
            casc = CASCStorage(ROOT / 'Data', ROOT, product='wowf', logger=lambda *a: None)
            casc.open()
            raw = casc.extract_db2_by_fid(DB2_FILE_DATA_IDS['ItemSparse.db2'])
            if raw:
                ids = base_no_vendor_ids(parse_wdc_db2(raw).records)
                if ids:
                    return ids
        except (CASCError, DB2ParseError, OSError, struct.error, ValueError) as exc:
            logging.warning('无法读取物品卖店标记: %s', exc)
    # Confirmed in game, also protect legacy offline installations.
    return {5530}


@lru_cache(maxsize=1)
def no_vendor_ids(path=DB):
    ids = _base_ids(path)
    overrides = {}
    for table, iid, state, blob in dbc_records():
        if table != ITEM_SPARSE_HASH:
            continue
        if state == 1:
            overrides[iid] = _no_value(blob)
        elif state in (2, 3):
            overrides.pop(iid, None)
    for iid, blocked in overrides.items():
        if blocked:
            ids.add(iid)
        elif blocked is False:
            ids.discard(iid)
    return frozenset(ids)


def sell_price(iid, *prices):
    """First available quote in copper. Explicit zero overrides every fallback."""
    if iid not in no_vendor_ids():
        for price in prices:
            if price is not None and price != '':
                return max(0, int(price))
    return 0
