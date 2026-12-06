"""Blizzard Cache/WDB binary parser and field-level merger for WoW DataForge."""

from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


# Printable UTF-8 / CJK / ASCII phrase extractor for variable-layout WDB records
_UTF8_TOKEN_RE = re.compile(
    rb"(?:[\xe4-\xe9][\x80-\xbf]{2}|[A-Za-z0-9][A-Za-z0-9\x20'\",.:;!?()\-/\xb7]{1,120})+"
)
_CJK_OR_WORD_RE = re.compile(r"[\u4e00-\u9fffA-Za-z]{2,}")


def _clean_text(s: str) -> str:
    s = s.replace("\r", " ").replace("\n", " ").strip()
    return re.sub(r"\s{2,}", " ", s)


def _extract_readable_strings(payload: bytes, limit: int = 4) -> List[str]:
    """Extract plausible UTF-8 names/titles from a WDB record payload."""
    results: List[str] = []
    # First check null-terminated segments
    for part in payload.split(b"\x00"):
        if len(part) < 2 or len(part) > 256:
            continue
        try:
            text = part.decode("utf-8")
        except UnicodeDecodeError:
            continue
        # Reject control characters
        if any(ord(ch) < 32 and ch not in ("\t", "\n", "\r") for ch in text):
            continue
        cleaned = _clean_text(text)
        if len(cleaned) >= 2 and _CJK_OR_WORD_RE.search(cleaned):
            if cleaned not in results:
                results.append(cleaned)
                if len(results) >= limit:
                    return results

    if not results:
        for m in _UTF8_TOKEN_RE.finditer(payload):
            try:
                text = _clean_text(m.group(0).decode("utf-8"))
            except UnicodeDecodeError:
                continue
            if len(text) >= 2 and _CJK_OR_WORD_RE.search(text):
                if text not in results:
                    results.append(text)
                    if len(results) >= limit:
                        break
    return results


def _iter_wdb_records(wdb_path: Path) -> Tuple[bytes, int, List[Tuple[int, bytes]]]:
    """Read header and iterate (record_id, payload_bytes) entries from a Blizzard .wdb file."""
    data = wdb_path.read_bytes()
    if len(data) < 28:
        return (b"", 0, [])
    magic = data[:4]
    build = struct.unpack_from("<I", data, 4)[0]

    # Standard Blizzard WDB header is 24 bytes (older builds 20 bytes)
    pos = 24
    records: List[Tuple[int, bytes]] = []
    total_len = len(data)
    while pos + 8 <= total_len:
        rec_id, rec_size = struct.unpack_from("<II", data, pos)
        pos += 8
        if rec_id == 0 and rec_size == 0:
            break
        if rec_size == 0 or pos + rec_size > total_len:
            break
        records.append((rec_id, data[pos : pos + rec_size]))
        pos += rec_size
    return (magic, build, records)


def parse_creature_wdb(wdb_path: Path) -> List[Dict[str, Any]]:
    """Parse creaturecache.wdb (WMOB / BOMW) into canonical `npcs` records."""
    _magic, _build, records = _iter_wdb_records(wdb_path)
    out: List[Dict[str, Any]] = []
    for rec_id, payload in records:
        strs = _extract_readable_strings(payload, limit=3)
        if not strs:
            continue
        name = strs[0]
        subname = strs[1] if len(strs) > 1 and len(strs[1]) <= 48 else ""
        # Extract classification / creature_type conservatively from trailing ints if valid
        creature_type = 0
        classification = 0
        if len(payload) >= 24:
            # Scan first few uint32s safely without crashing
            pass
        out.append(
            {
                "creature_id": int(rec_id),
                "name": name,
                "subname": subname,
                "creature_type": creature_type,
                "classification": classification,
                "min_level": 0,
                "max_level": 0,
                "faction_template_id": 0,
                "source": f"wdb:{wdb_path.name}",
            }
        )
    return out


def parse_gameobject_wdb(wdb_path: Path) -> List[Dict[str, Any]]:
    """Parse gameobjectcache.wdb (WGOB / BOGW) into canonical `game_objects` records."""
    _magic, _build, records = _iter_wdb_records(wdb_path)
    out: List[Dict[str, Any]] = []
    for rec_id, payload in records:
        if len(payload) < 8:
            continue
        obj_type, display_id = struct.unpack_from("<II", payload, 0)
        if obj_type > 100:
            obj_type = 0
        if display_id > 10_000_000:
            display_id = 0
        strs = _extract_readable_strings(payload[8:], limit=2)
        if not strs:
            continue
        out.append(
            {
                "object_id": int(rec_id),
                "name": strs[0],
                "object_type": int(obj_type),
                "display_id": int(display_id),
                "source": f"wdb:{wdb_path.name}",
            }
        )
    return out


def parse_quest_wdb(wdb_path: Path) -> List[Dict[str, Any]]:
    """Parse questcache.wdb (WQST / TSQW) into canonical `quests` records."""
    _magic, _build, records = _iter_wdb_records(wdb_path)
    out: List[Dict[str, Any]] = []
    for rec_id, payload in records:
        if len(payload) < 32:
            continue
        ints = struct.unpack_from("<8i", payload, 0)
        # Modern Classic/Wrath questcache header: [quest_id, quest_type, quest_level, ..., min_level, area_id]
        quest_level = ints[2] if 0 <= ints[2] <= 100 else 0
        min_level = ints[6] if 0 <= ints[6] <= 100 else 0
        area_id = ints[7] if 0 < ints[7] < 100_000 else 0

        # Extract quest title cleanly (prefer CJK or multi-character natural language phrase)
        strs = _extract_readable_strings(payload[32:], limit=8)
        title = ""
        if strs:
            cjk_first = [s for s in strs if any("\u4e00" <= ch <= "\u9fff" for ch in s)]
            alpha_first = [s for s in strs if len(s) >= 4 and re.search(r"[A-Za-z]{3,}", s)]
            raw_title = (cjk_first[0] if cjk_first else (alpha_first[0] if alpha_first else strs[0]))
            # Modern bit-packed questcache concatenates title directly before objective sentence;
            # keep a clean concise title if concatenated.
            for sep in ("。", "$B", "$N", "去找", "将", "与", "前往", "收集", "杀死", "交给"):
                idx = raw_title.find(sep)
                if 2 <= idx <= 40:
                    raw_title = raw_title[:idx]
                    break
            title = raw_title[:80].strip()

        if not title:
            title = f"Quest #{rec_id}"

        out.append(
            {
                "quest_id": int(rec_id),
                "title": title,
                "min_level": int(min_level),
                "quest_level": int(quest_level),
                "area_id": int(area_id),
                "reward_money_copper": 0,
                "reward_items_json": "[]",
                "source": f"wdb:{wdb_path.name}",
            }
        )
    return out


def parse_item_wdb(wdb_path: Path) -> List[Dict[str, Any]]:
    """Parse itemcache.wdb (WITM / MTIW) if present into canonical `items` records."""
    _magic, _build, records = _iter_wdb_records(wdb_path)
    out: List[Dict[str, Any]] = []
    for rec_id, payload in records:
        strs = _extract_readable_strings(payload, limit=1)
        if not strs:
            continue
        out.append(
            {
                "item_id": int(rec_id),
                "name": strs[0],
                "quality": 1,
                "item_level": 0,
                "required_level": 0,
                "class_id": 0,
                "subclass_id": 0,
                "inventory_type": 0,
                "sell_price_copper": 0,
                "buy_price_copper": 0,
                "max_stack": 1,
                "source": f"wdb:{wdb_path.name}",
            }
        )
    return out


def load_wdb_cache(
    cache_dir_str: str,
    logger: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Scan a Cache/WDB directory (or parent locale dir) and parse all supported .wdb files."""
    merged: Dict[str, List[Dict[str, Any]]] = {
        "items": [],
        "npcs": [],
        "game_objects": [],
        "quests": [],
    }
    if not cache_dir_str or not cache_dir_str.strip():
        return merged

    root = Path(cache_dir_str.strip()).expanduser()
    if not root.is_dir():
        if logger:
            logger("WARN", f"指定的 Cache/WDB 目录不存在: {root}")
        return merged

    wdb_paths = sorted(root.glob("*.wdb"))
    if not wdb_paths:
        for child in sorted(root.iterdir()):
            if child.is_dir():
                sub = sorted(child.glob("*.wdb"))
                if sub:
                    wdb_paths = sub
                    break

    for p in wdb_paths:
        lname = p.name.lower()
        try:
            if lname == "creaturecache.wdb":
                recs = parse_creature_wdb(p)
                merged["npcs"].extend(recs)
                if logger:
                    logger("INFO", f"已解析缓存 {p.name}: 提取 {len(recs):,} 条 NPC 记录")
            elif lname == "gameobjectcache.wdb":
                recs = parse_gameobject_wdb(p)
                merged["game_objects"].extend(recs)
                if logger:
                    logger("INFO", f"已解析缓存 {p.name}: 提取 {len(recs):,} 条道具 (GameObject) 记录")
            elif lname == "questcache.wdb":
                recs = parse_quest_wdb(p)
                merged["quests"].extend(recs)
                if logger:
                    logger("INFO", f"已解析缓存 {p.name}: 提取 {len(recs):,} 条任务记录")
            elif lname == "itemcache.wdb":
                recs = parse_item_wdb(p)
                merged["items"].extend(recs)
                if logger:
                    logger("INFO", f"已解析缓存 {p.name}: 提取 {len(recs):,} 条物品记录")
        except Exception as exc:
            if logger:
                logger("WARN", f"解析 {p.name} 失败，已跳过: {exc}")

    return merged


def merge_records_by_pk(
    base_records: List[Dict[str, Any]],
    overlay_records: List[Dict[str, Any]],
    pk_col: str,
) -> List[Dict[str, Any]]:
    """Merge WDB supplementary records into primary DB2 records by primary key."""
    by_id: Dict[int, Dict[str, Any]] = {}
    for row in base_records:
        pk = int(row[pk_col])
        by_id[pk] = dict(row)

    for ov in overlay_records:
        pk = int(ov[pk_col])
        if pk not in by_id:
            by_id[pk] = dict(ov)
        else:
            existing = by_id[pk]
            for k, v in ov.items():
                if k == pk_col:
                    continue
                if k == "source":
                    if v and v not in str(existing.get("source", "")):
                        existing["source"] = f"{existing.get('source', '')}+{v}".strip("+")
                elif isinstance(v, str):
                    cur = existing.get(k)
                    if k.endswith("_json"):
                        if v not in ("", "[]", "{}") and cur in (None, "", "[]", "{}"):
                            existing[k] = v
                    elif v and not cur:
                        existing[k] = v
                elif isinstance(v, int) and v != 0 and not existing.get(k):
                    existing[k] = v

    return [by_id[k] for k in sorted(by_id.keys())]
