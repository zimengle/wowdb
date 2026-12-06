"""Generic Blizzard WDC3 / WDC4 / WDC5 binary .db2 parser and 8-domain record mapper."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


# Field compression types in WDC3 / WDC4 / WDC5
COMP_NONE = 0
COMP_BITPACKED = 1
COMP_COMMON_DATA = 2
COMP_BITPACKED_INDEXED = 3
COMP_BITPACKED_INDEXED_ARRAY = 4
COMP_BITPACKED_SIGNED = 5


class DB2ParseError(Exception):
    """Raised when a .db2 binary stream cannot be decoded."""


@dataclass
class FieldStorageInfo:
    field_offset_bits: int
    field_size_bits: int
    additional_data_size: int
    storage_type: int
    val1: int
    val2: int
    val3: int


@dataclass
class SectionHeader:
    tact_key_hash: int
    file_offset: int
    record_count: int
    string_table_size: int
    offset_records_end: int
    id_list_size: int
    relationship_data_size: int
    offset_map_id_count: int
    copy_table_count: int


@dataclass
class DB2Table:
    magic: str
    schema_version: int
    schema_string: str
    table_hash: int
    layout_hash: int
    record_count: int
    field_count: int
    record_size: int
    flags: int
    id_index: int
    records: List[Tuple[int, List[Any]]]
    # Optional foreign-key relationship map: record_id -> parent foreign_id (e.g. SpellEffect -> SpellID)
    relationships: Dict[int, int] = field(default_factory=dict)


def _read_bits(buf: bytes, bit_offset: int, bit_width: int, signed: bool = False) -> int:
    """Read an arbitrary little-endian bitfield from bytes."""
    if bit_width <= 0:
        return 0
    byte_off = bit_offset // 8
    inner_bit = bit_offset % 8
    byte_len = (inner_bit + bit_width + 7) // 8
    if byte_off + byte_len > len(buf):
        return 0
    val = int.from_bytes(buf[byte_off : byte_off + byte_len], "little")
    val = (val >> inner_bit) & ((1 << bit_width) - 1)
    if signed and val >= (1 << (bit_width - 1)):
        val -= 1 << bit_width
    return val


def _decode_cstr(buf: bytes, offset: int) -> str:
    if offset < 0 or offset >= len(buf):
        return ""
    end = buf.find(b"\x00", offset)
    if end == -1:
        end = len(buf)
    if end <= offset:
        return ""
    return buf[offset:end].decode("utf-8", errors="replace")


def parse_wdc_db2(data: bytes) -> DB2Table:
    """Parse Blizzard WDC3 / WDC4 / WDC5 .db2 binary buffer into generic (id, fields) rows."""
    if len(data) < 72:
        raise DB2ParseError("DB2 文件长度不足，无法读取文件头")

    magic = data[:4].decode("ascii", errors="replace")
    if magic not in ("WDC3", "WDC4", "WDC5"):
        raise DB2ParseError(f"不支持的 DB2 格式头: {magic!r} (支持 WDC3 / WDC4 / WDC5)")

    pos = 4
    schema_version = 0
    schema_string = ""
    if magic == "WDC5":
        if len(data) < 204:
            raise DB2ParseError("WDC5 文件头不完整")
        schema_version = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        schema_string = data[pos : pos + 128].split(b"\x00", 1)[0].decode("ascii", errors="replace")
        pos += 128

    (
        total_record_count,
        field_count,
        record_size,
        _total_string_table_size,
        table_hash,
        layout_hash,
        min_id,
        max_id,
        locale,
        flags,
        id_index,
        total_field_count,
        bitpacked_data_offset,
        lookup_column_count,
        field_storage_info_size,
        common_data_size,
        pallet_data_size,
        section_count,
    ) = struct.unpack_from("<9IHH7I", data, pos)
    pos += 68

    # Section headers (40 bytes each in WDC3/4/5)
    sections: List[SectionHeader] = []
    for _ in range(section_count):
        if pos + 40 > len(data):
            break
        sh = SectionHeader(*struct.unpack_from("<QIIIIIIII", data, pos))
        pos += 40
        sections.append(sh)

    # Field structure info (4 bytes * total_field_count)
    pos += total_field_count * 4

    # Field storage info (24 bytes each)
    storage_infos: List[FieldStorageInfo] = []
    num_storage = field_storage_info_size // 24
    for _ in range(num_storage):
        if pos + 24 > len(data):
            break
        si = FieldStorageInfo(*struct.unpack_from("<HHIIIII", data, pos))
        pos += 24
        storage_infos.append(si)

    # Pallet data
    pallet_bytes = data[pos : pos + pallet_data_size]
    pos += pallet_data_size

    # Common data
    common_bytes = data[pos : pos + common_data_size]
    pos += common_data_size

    # Pre-slice per-column pallet & common lookup tables
    pallet_slices: Dict[int, List[int]] = {}
    common_maps: Dict[int, Dict[int, int]] = {}
    p_off = 0
    c_off = 0
    for idx, si in enumerate(storage_infos):
        if si.storage_type in (COMP_BITPACKED_INDEXED, COMP_BITPACKED_INDEXED_ARRAY):
            cnt = si.additional_data_size // 4
            if p_off + cnt * 4 <= len(pallet_bytes):
                pallet_slices[idx] = list(struct.unpack_from(f"<{cnt}I", pallet_bytes, p_off))
            p_off += si.additional_data_size
        elif si.storage_type == COMP_COMMON_DATA:
            cnt = si.additional_data_size // 8
            cmap: Dict[int, int] = {}
            cur = c_off
            for _ in range(cnt):
                if cur + 8 <= len(common_bytes):
                    rec_id, val = struct.unpack_from("<II", common_bytes, cur)
                    cmap[rec_id] = val
                cur += 8
            common_maps[idx] = cmap
            c_off += si.additional_data_size

    has_offset_map = bool(flags & 0x01)
    has_non_inline_id = bool(flags & 0x04)

    parsed_records: List[Tuple[int, List[Any]]] = []
    id_to_fields: Dict[int, List[Any]] = {}
    relationships: Dict[int, int] = {}

    global_rec_base = 0
    for sec in sections:
        sec_rec_base = global_rec_base
        global_rec_base += sec.record_count

        # Skip encrypted sections (tact_key_hash != 0)
        if sec.tact_key_hash != 0 or sec.record_count == 0 or sec.file_offset >= len(data):
            continue

        sec_pos = sec.file_offset

        if has_offset_map:
            # Sparse / variable-length inline records (e.g. ItemSparse.db2)
            # Layout after offset_records_end:
            #   id_list (id_list_size)
            #   copy_table (copy_table_count * 8)
            #   offset_map (offset_map_id_count * 6)
            #   relationship_data (relationship_data_size)
            id_list_off = sec.offset_records_end
            id_list: List[int] = []
            if sec.id_list_size > 0 and id_list_off + sec.id_list_size <= len(data):
                cnt = sec.id_list_size // 4
                id_list = list(struct.unpack_from(f"<{cnt}I", data, id_list_off))

            copy_off = id_list_off + sec.id_list_size
            copy_pairs: List[Tuple[int, int]] = []
            if sec.copy_table_count > 0 and copy_off + sec.copy_table_count * 8 <= len(data):
                for ci in range(sec.copy_table_count):
                    new_id, old_id = struct.unpack_from("<II", data, copy_off + ci * 8)
                    copy_pairs.append((new_id, old_id))

            offset_map_off = copy_off + sec.copy_table_count * 8
            omap_count = sec.offset_map_id_count or sec.record_count

            for ri in range(omap_count):
                entry_pos = offset_map_off + ri * 6
                if entry_pos + 6 > len(data):
                    break
                r_off, r_sz = struct.unpack_from("<IH", data, entry_pos)
                rec_id = id_list[ri] if ri < len(id_list) else (min_id + ri)
                if r_sz > 0 and r_off + r_sz <= len(data):
                    rec_blob = data[r_off : r_off + r_sz]
                    row = [rec_id, rec_blob]
                    parsed_records.append((rec_id, row))
                    id_to_fields[rec_id] = row

            for new_id, old_id in copy_pairs:
                if old_id in id_to_fields and new_id not in id_to_fields:
                    copied = [new_id, id_to_fields[old_id][1]]
                    parsed_records.append((new_id, copied))
                    id_to_fields[new_id] = copied
            continue

        # Standard fixed-size records
        rec_block_size = sec.record_count * record_size
        str_block_off = sec_pos + rec_block_size
        str_block_end = str_block_off + sec.string_table_size
        id_list_off = str_block_end

        id_list = []
        if sec.id_list_size > 0 and id_list_off + sec.id_list_size <= len(data):
            cnt = sec.id_list_size // 4
            id_list = list(struct.unpack_from(f"<{cnt}I", data, id_list_off))

        copy_off = id_list_off + sec.id_list_size
        copy_pairs = []
        if sec.copy_table_count > 0 and copy_off + sec.copy_table_count * 8 <= len(data):
            for ci in range(sec.copy_table_count):
                new_id, old_id = struct.unpack_from("<II", data, copy_off + ci * 8)
                copy_pairs.append((new_id, old_id))

        # Parse relationship_data (maps local record index -> parent foreign_id)
        rel_off = copy_off + sec.copy_table_count * 8
        sec_rel_by_idx: Dict[int, int] = {}
        if sec.relationship_data_size >= 12 and rel_off + 12 <= len(data):
            num_rel = struct.unpack_from("<I", data, rel_off)[0]
            rel_cursor = rel_off + 12
            max_rel = min(num_rel, (len(data) - rel_cursor) // 8)
            for _ in range(max_rel):
                foreign_id, rec_idx = struct.unpack_from("<II", data, rel_cursor)
                sec_rel_by_idx[rec_idx] = foreign_id
                rel_cursor += 8

        virtual_total_rec_bytes = total_record_count * record_size

        for ri in range(sec.record_count):
            rec_file_off = sec_pos + ri * record_size
            if rec_file_off + record_size > len(data):
                break
            rec_buf = data[rec_file_off : rec_file_off + record_size]
            global_ri = sec_rec_base + ri

            # Determine record ID
            if has_non_inline_id and ri < len(id_list):
                rec_id = id_list[ri]
            elif storage_infos and id_index < len(storage_infos):
                si_id = storage_infos[id_index]
                rec_id = _decode_field(
                    rec_buf,
                    global_ri,
                    record_size,
                    virtual_total_rec_bytes,
                    data,
                    str_block_off,
                    str_block_end,
                    si_id,
                    id_index,
                    0,
                    pallet_slices,
                    common_maps,
                )
                if not isinstance(rec_id, int):
                    rec_id = min_id + global_ri
            else:
                rec_id = id_list[ri] if ri < len(id_list) else (min_id + global_ri)

            fields: List[Any] = []
            for fi, si in enumerate(storage_infos):
                val = _decode_field(
                    rec_buf,
                    global_ri,
                    record_size,
                    virtual_total_rec_bytes,
                    data,
                    str_block_off,
                    str_block_end,
                    si,
                    fi,
                    rec_id,
                    pallet_slices,
                    common_maps,
                )
                fields.append(val)

            parsed_records.append((rec_id, fields))
            id_to_fields[rec_id] = fields
            if ri in sec_rel_by_idx:
                relationships[rec_id] = sec_rel_by_idx[ri]

        for new_id, old_id in copy_pairs:
            if old_id in id_to_fields and new_id not in id_to_fields:
                copied = list(id_to_fields[old_id])
                parsed_records.append((new_id, copied))
                id_to_fields[new_id] = copied
                if old_id in relationships:
                    relationships[new_id] = relationships[old_id]

    return DB2Table(
        magic=magic,
        schema_version=schema_version,
        schema_string=schema_string,
        table_hash=table_hash,
        layout_hash=layout_hash,
        record_count=len(parsed_records),
        field_count=field_count,
        record_size=record_size,
        flags=flags,
        id_index=id_index,
        records=parsed_records,
        relationships=relationships,
    )


def _decode_field(
    rec_buf: bytes,
    global_rec_idx: int,
    record_size: int,
    virtual_total_rec_bytes: int,
    full_data: bytes,
    str_block_off: int,
    str_block_end: int,
    si: FieldStorageInfo,
    field_idx: int,
    rec_id: int,
    pallet_slices: Dict[int, List[int]],
    common_maps: Dict[int, Dict[int, int]],
) -> Any:
    st = si.storage_type
    if st == COMP_NONE:
        byte_off = si.field_offset_bits // 8
        byte_len = si.field_size_bits // 8
        if byte_len == 4 and byte_off + 4 <= len(rec_buf):
            raw_u32 = struct.unpack_from("<I", rec_buf, byte_off)[0]
            # WDC3/4/5 string offset is relative to the field's position in the virtual
            # concatenated records buffer (total_record_count * record_size bytes before string table).
            if raw_u32 > 0 and str_block_end > str_block_off:
                rel_str_off = (global_rec_idx * record_size + byte_off + raw_u32) - virtual_total_rec_bytes
                abs_str_pos = str_block_off + rel_str_off
                if str_block_off <= abs_str_pos < str_block_end:
                    s = _decode_cstr(full_data, abs_str_pos)
                    if s:
                        return (raw_u32, s)
            return raw_u32
        if byte_len in (1, 2, 8) and byte_off + byte_len <= len(rec_buf):
            return int.from_bytes(rec_buf[byte_off : byte_off + byte_len], "little")
        return _read_bits(rec_buf, si.field_offset_bits, min(si.field_size_bits, 64))

    if st == COMP_BITPACKED:
        return _read_bits(rec_buf, si.field_offset_bits, si.field_size_bits, signed=False)

    if st == COMP_BITPACKED_SIGNED:
        return _read_bits(rec_buf, si.field_offset_bits, si.field_size_bits, signed=True)

    if st == COMP_COMMON_DATA:
        cmap = common_maps.get(field_idx)
        if cmap and rec_id in cmap:
            return cmap[rec_id]
        return si.val1

    if st == COMP_BITPACKED_INDEXED:
        idx = _read_bits(rec_buf, si.field_offset_bits, si.field_size_bits, signed=False)
        pal = pallet_slices.get(field_idx, [])
        return pal[idx] if idx < len(pal) else 0

    if st == COMP_BITPACKED_INDEXED_ARRAY:
        idx = _read_bits(rec_buf, si.field_offset_bits, si.field_size_bits, signed=False)
        cardinality = max(1, si.val3)
        pal = pallet_slices.get(field_idx, [])
        start = idx * cardinality
        return pal[start : start + cardinality] if start + cardinality <= len(pal) else []

    return 0


def _extract_str(val: Any) -> str:
    if isinstance(val, tuple) and len(val) == 2 and isinstance(val[1], str):
        return val[1]
    if isinstance(val, str):
        return val
    return ""


def _extract_int(val: Any, default: int = 0) -> int:
    if isinstance(val, tuple) and len(val) == 2 and isinstance(val[0], int):
        return val[0]
    if isinstance(val, int):
        return val
    if isinstance(val, list) and val and isinstance(val[0], int):
        return val[0]
    return default


def _parse_item_sparse_blob(blob: bytes) -> Optional[Dict[str, Any]]:
    """Parse an inline WDC5 ItemSparse record blob into name + numeric attributes."""
    # ItemSparse starts with 5 null-terminated inline strings:
    #   [0] Description_lang, [1] Display3_lang, [2] Display2_lang, [3] Display1_lang, [4] Display_lang (item name)
    pos = 0
    strs: List[str] = []
    for _ in range(5):
        end = blob.find(b"\x00", pos)
        if end == -1:
            return None
        strs.append(blob[pos:end].decode("utf-8", errors="replace"))
        pos = end + 1

    name = strs[4].strip() or strs[3].strip() or strs[0].strip()
    if not name:
        return None
    description = strs[0].strip()

    fixed = blob[pos:]
    quality = 1
    item_level = 0
    required_level = 0
    inventory_type = 0
    sell_price_copper = 0
    buy_price_copper = 0
    max_stack = 1
    bonding = 0
    item_delay_ms = 0

    if len(fixed) >= 386:
        # Wrath / Titan Classic (3.80.x) ItemSparse post-string layout
        raw_stack = struct.unpack_from("<i", fixed, 184)[0]
        max_stack = raw_stack if 1 <= raw_stack <= 100_000 else 1
        sell_price_copper = struct.unpack_from("<I", fixed, 208)[0]
        buy_price_copper = struct.unpack_from("<I", fixed, 212)[0]
        item_delay_ms = struct.unpack_from("<H", fixed, 294)[0]
        item_level = struct.unpack_from("<H", fixed, 302)[0]
        bonding = fixed[377]
        inventory_type = fixed[382]
        quality = fixed[383]
        required_level = fixed[385]
    elif len(fixed) >= 301:
        # Classic Era / Infinite (wowf 1.60.x) & Anniversary (2.5.x) ItemSparse post-string layout
        raw_stack = struct.unpack_from("<i", fixed, 156)[0]
        max_stack = raw_stack if 1 <= raw_stack <= 100_000 else 1
        sell_price_copper = struct.unpack_from("<I", fixed, 180)[0]
        buy_price_copper = struct.unpack_from("<I", fixed, 184)[0]
        item_delay_ms = struct.unpack_from("<H", fixed, 272)[0]
        item_level = struct.unpack_from("<H", fixed, 280)[0]
        bonding = fixed[293]
        required_level = fixed[298]
        inventory_type = fixed[299]
        quality = fixed[300]

    # Guard against uninitialized high values
    if sell_price_copper > 2_000_000_000:
        sell_price_copper = 0
    if buy_price_copper > 2_000_000_000:
        buy_price_copper = 0
    if item_level > 2000:
        item_level = 0
    if quality > 7:
        quality = 1
    if required_level > 120:
        required_level = 0
    if inventory_type > 40:
        inventory_type = 0
    if bonding > 6:
        bonding = 0
    if item_delay_ms > 20000:
        item_delay_ms = 0

    return {
        "name": name,
        "description": description,
        "quality": int(quality),
        "item_level": int(item_level),
        "required_level": int(required_level),
        "inventory_type": int(inventory_type),
        "sell_price_copper": int(sell_price_copper),
        "buy_price_copper": int(buy_price_copper),
        "max_stack": int(max_stack),
        "bonding": int(bonding),
        "item_delay_ms": int(item_delay_ms),
    }


def map_items_tables(
    item_sparse: Optional[DB2Table],
    item_basic: Optional[DB2Table],
    source_tag: str = "db2:ItemSparse+Item",
) -> List[Dict[str, Any]]:
    """Merge ItemSparse.db2 (names, prices, quality, ilvl, stack) with Item.db2 (class, subclass, inv_type)."""
    basic_meta: Dict[int, Tuple[int, int, int]] = {}
    if item_basic:
        for rec_id, fields in item_basic.records:
            class_id = _extract_int(fields[0]) if len(fields) > 0 else 0
            subclass_id = _extract_int(fields[1]) if len(fields) > 1 else 0
            inv_type = _extract_int(fields[3]) if len(fields) > 3 else 0
            basic_meta[int(rec_id)] = (class_id, subclass_id, inv_type)

    rows: List[Dict[str, Any]] = []
    if item_sparse:
        for rec_id, fields in item_sparse.records:
            cls_id, sub_id, basic_inv = basic_meta.get(int(rec_id), (0, 0, 0))
            if len(fields) >= 2 and isinstance(fields[1], (bytes, bytearray)):
                parsed = _parse_item_sparse_blob(bytes(fields[1]))
                if not parsed:
                    continue
                inv_type = parsed["inventory_type"] or basic_inv
                rows.append(
                    {
                        "item_id": int(rec_id),
                        "name": parsed["name"],
                        "description": parsed["description"],
                        "quality": parsed["quality"],
                        "item_level": parsed["item_level"],
                        "required_level": parsed["required_level"],
                        "class_id": int(cls_id),
                        "subclass_id": int(sub_id),
                        "inventory_type": int(inv_type),
                        "sell_price_copper": parsed["sell_price_copper"],
                        "buy_price_copper": parsed["buy_price_copper"],
                        "max_stack": parsed["max_stack"],
                        "bonding": parsed["bonding"],
                        "item_delay_ms": parsed["item_delay_ms"],
                        "source": source_tag,
                    }
                )
            else:
                name = ""
                for f in fields[:5]:
                    s = _extract_str(f)
                    if s:
                        name = s
                        break
                if not name:
                    continue
                rows.append(
                    {
                        "item_id": int(rec_id),
                        "name": name,
                        "quality": 1,
                        "item_level": 0,
                        "required_level": 0,
                        "class_id": int(cls_id),
                        "subclass_id": int(sub_id),
                        "inventory_type": int(basic_inv),
                        "sell_price_copper": 0,
                        "buy_price_copper": 0,
                        "max_stack": 1,
                        "source": source_tag,
                    }
                )
    return rows


def map_area_table(table: DB2Table, source_tag: str = "db2:AreaTable") -> List[Dict[str, Any]]:
    """Map parsed AreaTable.db2 rows into canonical `areas` records."""
    rows: List[Dict[str, Any]] = []
    for rec_id, fields in table.records:
        str_candidates = [_extract_str(f) for f in fields[:4] if _extract_str(f)]
        if not str_candidates:
            continue
        name = str_candidates[1] if len(str_candidates) >= 2 else str_candidates[0]
        zone_name_en = str_candidates[0] if len(str_candidates) >= 2 else ""
        continent_id = _extract_int(fields[2]) if len(fields) > 2 else 0
        parent_area_id = _extract_int(fields[3]) if len(fields) > 3 else 0
        exploration_level = _extract_int(fields[5]) if len(fields) > 5 else 0
        faction_group = _extract_int(fields[7]) if len(fields) > 7 else 0
        if exploration_level > 120 or exploration_level < 0:
            exploration_level = 0
        if faction_group > 64 or faction_group < 0:
            faction_group = 0

        rows.append(
            {
                "area_id": int(rec_id),
                "name": name,
                "zone_name_en": zone_name_en,
                "parent_area_id": int(parent_area_id),
                "continent_id": int(continent_id),
                "exploration_level": int(exploration_level),
                "faction_group": int(faction_group),
                "source": source_tag,
            }
        )
    return rows


def map_faction_table(table: DB2Table, source_tag: str = "db2:Faction") -> List[Dict[str, Any]]:
    """Map parsed Faction.db2 rows into canonical `factions` records."""
    rows: List[Dict[str, Any]] = []
    for rec_id, fields in table.records:
        str_fields = [_extract_str(f) for f in fields[:5] if _extract_str(f)]
        if not str_fields:
            continue
        name = str_fields[0]
        description = str_fields[1] if len(str_fields) > 1 else ""
        parent_id = 0
        for f in fields[3:10]:
            iv = _extract_int(f, -1)
            if 0 < iv < 3000 and iv != rec_id:
                parent_id = iv
                break

        rows.append(
            {
                "faction_id": int(rec_id),
                "name": name,
                "description": description,
                "parent_faction_id": int(parent_id),
                "can_interact": 1,
                "source": source_tag,
            }
        )
    return rows


def map_item_set_table(table: DB2Table, source_tag: str = "db2:ItemSet") -> List[Dict[str, Any]]:
    """Map parsed ItemSet.db2 rows into canonical `item_sets` records."""
    rows: List[Dict[str, Any]] = []
    for rec_id, fields in table.records:
        name = ""
        for f in fields[:3]:
            s = _extract_str(f)
            if s:
                name = s
                break
        if not name:
            continue

        item_ids: List[int] = []
        for f in fields[1:]:
            if isinstance(f, list):
                item_ids.extend(int(x) for x in f if isinstance(x, int) and x > 0)
        rows.append(
            {
                "set_id": int(rec_id),
                "name": name,
                "item_ids_json": json.dumps(item_ids[:17]),
                "bonus_spells_json": json.dumps([]),
                "source": source_tag,
            }
        )
    return rows


def map_creature_table(table: DB2Table, source_tag: str = "db2:Creature") -> List[Dict[str, Any]]:
    """Map parsed Creature.db2 rows into canonical `npcs` records."""
    rows: List[Dict[str, Any]] = []
    for rec_id, fields in table.records:
        str_fields = [_extract_str(f) for f in fields[:4] if _extract_str(f)]
        if not str_fields:
            continue
        name = str_fields[0]
        subname = str_fields[1] if len(str_fields) > 1 else ""
        creature_type = _extract_int(fields[1]) if len(fields) > 1 else 0
        classification = _extract_int(fields[2]) if len(fields) > 2 else 0
        rows.append(
            {
                "creature_id": int(rec_id),
                "name": name,
                "subname": subname,
                "creature_type": creature_type if 0 <= creature_type <= 20 else 0,
                "classification": classification if 0 <= classification <= 5 else 0,
                "min_level": 0,
                "max_level": 0,
                "faction_template_id": 0,
                "source": source_tag,
            }
        )
    return rows


def map_game_objects_table(table: DB2Table, source_tag: str = "db2:GameObjects") -> List[Dict[str, Any]]:
    """Map parsed GameObjects.db2 rows into canonical `game_objects` records."""
    rows: List[Dict[str, Any]] = []
    for rec_id, fields in table.records:
        name = ""
        for f in fields[:4]:
            s = _extract_str(f)
            if s:
                name = s
                break
        if not name:
            continue
        obj_type = _extract_int(fields[2]) if len(fields) > 2 else 0
        display_id = _extract_int(fields[1]) if len(fields) > 1 else 0
        rows.append(
            {
                "object_id": int(rec_id),
                "name": name,
                "object_type": obj_type if 0 <= obj_type <= 64 else 0,
                "display_id": max(0, display_id),
                "source": source_tag,
            }
        )
    return rows


def map_quest_v2_table(table: DB2Table, source_tag: str = "db2:QuestV2") -> List[Dict[str, Any]]:
    """Map parsed QuestV2.db2 rows into canonical `quests` records."""
    rows: List[Dict[str, Any]] = []
    for rec_id, fields in table.records:
        title = ""
        for f in fields[:4]:
            s = _extract_str(f)
            if s:
                title = s
                break
        if not title:
            continue
        rows.append(
            {
                "quest_id": int(rec_id),
                "title": title,
                "min_level": 0,
                "quest_level": 0,
                "area_id": 0,
                "reward_money_copper": 0,
                "reward_items_json": "[]",
                "source": source_tag,
            }
        )
    return rows


def map_spells_and_recipes(
    spell_name: Optional[DB2Table],
    spell_effect: Optional[DB2Table],
    spell_reagents: Optional[DB2Table],
    skill_line_ability: Optional[DB2Table],
    spell_info: Optional[DB2Table] = None,
    source_tag: str = "db2:SpellName+SpellEffect+SpellReagents",
) -> List[Dict[str, Any]]:
    """Join SpellName + SpellEffect + SpellReagents + SkillLineAbility + Spell descriptions."""
    if not spell_name:
        return []

    subtext_by_spell: Dict[int, str] = {}
    desc_by_spell: Dict[int, str] = {}
    if spell_info:
        for rec_id, fields in spell_info.records:
            if len(fields) >= 2 and isinstance(fields[1], (bytes, bytearray)):
                parts = [p.decode("utf-8", errors="replace").strip() for p in bytes(fields[1]).split(b"\x00")]
                if len(parts) >= 1 and parts[0]:
                    subtext_by_spell[int(rec_id)] = parts[0]
                if len(parts) >= 2 and parts[1]:
                    desc_by_spell[int(rec_id)] = parts[1]

    prof_by_spell: Dict[int, int] = {}
    if skill_line_ability:
        for rec_id, fields in skill_line_ability.records:
            # Prefer WDC relationship_data parent SkillLine or inline fields
            if len(fields) >= 2:
                skill_line = skill_line_ability.relationships.get(rec_id, _extract_int(fields[0]))
                spell_id = _extract_int(fields[1])
                if spell_id > 0 and 0 < skill_line < 2000:
                    prof_by_spell[spell_id] = skill_line

    crafted_by_spell: Dict[int, Tuple[int, int, int]] = {}
    if spell_effect:
        # Layout differs slightly between Classic/Infinite 1.60.x (29 fields) and Wrath/Titan 3.80.x (30 fields):
        #   30 fields (3.80.x): Effect == flds[2] == 24, CraftedItemID == flds[12], BaseQty == flds[11], DieSides == flds[7]
        #   29 fields (1.60.x): Effect == flds[3] == 24, CraftedItemID == flds[10], BaseQty == flds[9] (or 1), DieSides == flds[6]
        is_classic_29 = spell_effect.field_count == 29
        for rec_id, fields in spell_effect.records:
            if is_classic_29:
                if len(fields) >= 11 and _extract_int(fields[3]) == 24:
                    spell_id = spell_effect.relationships.get(rec_id, 0)
                    crafted_item_id = _extract_int(fields[10])
                    qty_base = max(1, _extract_int(fields[9], 0) + 1)
                    if qty_base > 100:
                        qty_base = 1
                    qty_die = max(0, _extract_int(fields[6], 0))
                    if spell_id > 0 and crafted_item_id > 0:
                        crafted_by_spell[spell_id] = (
                            crafted_item_id,
                            qty_base,
                            qty_base + qty_die if qty_die <= 20 else qty_base,
                        )
            else:
                if len(fields) >= 13 and _extract_int(fields[2]) == 24:
                    spell_id = spell_effect.relationships.get(rec_id, 0)
                    crafted_item_id = _extract_int(fields[12])
                    qty_base = max(1, _extract_int(fields[11], 1))
                    qty_die = max(0, _extract_int(fields[7], 0))
                    if spell_id > 0 and crafted_item_id > 0:
                        crafted_by_spell[spell_id] = (
                            crafted_item_id,
                            qty_base,
                            qty_base + qty_die if qty_die <= 20 else qty_base,
                        )

    reagents_by_spell: Dict[int, List[Dict[str, int]]] = {}
    if spell_reagents:
        for rec_id, fields in spell_reagents.records:
            # SpellReagents.db2 (FID 841946): flds[0] = SpellID, flds[1] = Reagent[8], flds[2] = ReagentCount[8]
            spell_id = spell_reagents.relationships.get(rec_id, 0)
            if spell_id <= 0 and fields:
                spell_id = _extract_int(fields[0], 0)
            ids: List[int] = []
            qtys: List[int] = []
            for f in fields:
                if isinstance(f, list) and len(f) == 8:
                    if not ids:
                        ids = f
                    elif not qtys:
                        qtys = f
                        break
            pairs = [
                {"item_id": int(iid), "qty": int(qty)}
                for iid, qty in zip(ids, qtys)
                if isinstance(iid, int) and iid > 0 and isinstance(qty, int) and qty > 0
            ]
            if spell_id > 0 and pairs:
                reagents_by_spell[spell_id] = pairs

    rows: List[Dict[str, Any]] = []
    for rec_id, fields in spell_name.records:
        name = _extract_str(fields[0]) if fields else ""
        if not name:
            continue
        subtext = (_extract_str(fields[1]) if len(fields) > 1 else "") or subtext_by_spell.get(int(rec_id), "")
        description = desc_by_spell.get(int(rec_id), "")
        crafted_item_id, qty_min, qty_max = crafted_by_spell.get(int(rec_id), (0, 0, 0))
        reagents = reagents_by_spell.get(int(rec_id), [])
        rows.append(
            {
                "spell_id": int(rec_id),
                "name": name,
                "subtext": subtext,
                "description": description,
                "profession_id": prof_by_spell.get(int(rec_id), 0),
                "crafted_item_id": crafted_item_id,
                "crafted_qty_min": qty_min,
                "crafted_qty_max": qty_max,
                "reagents_json": json.dumps(reagents),
                "source": source_tag,
            }
        )
    return rows
