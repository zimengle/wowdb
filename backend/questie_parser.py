"""Pure-Python full-fidelity parser for QuestieDB baked TOC + drop rates + QuestXP support files."""

from __future__ import annotations

import base64
import json
import re
import struct
import zlib
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


_CHUNK_HEADER_RE = re.compile(r"^~(\d+)~$")
_DROP_ITEM_RE = re.compile(r"^\s*\[(\d+)\]\s*=\s*\{")
_DROP_RATE_RE = re.compile(r"^\s*\[(\d+)\]\s*=\s*([0-9]+(?:\.[0-9]+)?)")
_XP_LINE_RE = re.compile(r"^\s*\[(\d+)\]\s*=\s*\{\s*(-?\d+)\s*,\s*(\d+)\s*\}")


class CBORDecodeError(Exception):
    """Raised when CBOR payload cannot be decoded."""


def _cbor_read_arg(buf: bytes, pos: int, ai: int) -> Tuple[int, int]:
    if ai < 24:
        return ai, pos
    if ai == 24:
        return buf[pos], pos + 1
    if ai == 25:
        return struct.unpack_from(">H", buf, pos)[0], pos + 2
    if ai == 26:
        return struct.unpack_from(">I", buf, pos)[0], pos + 4
    if ai == 27:
        return struct.unpack_from(">Q", buf, pos)[0], pos + 8
    raise CBORDecodeError(f"Unsupported CBOR additional info: {ai}")


def _cbor_decode_item(buf: bytes, pos: int) -> Tuple[Any, int]:
    if pos >= len(buf):
        raise CBORDecodeError("Unexpected EOF in CBOR stream")
    ib = buf[pos]
    pos += 1
    major = ib >> 5
    ai = ib & 0x1F

    if major == 0:
        return _cbor_read_arg(buf, pos, ai)
    if major == 1:
        val, pos = _cbor_read_arg(buf, pos, ai)
        return -1 - val, pos
    if major == 2:
        if ai == 31:
            chunks = bytearray()
            while buf[pos] != 0xFF:
                c, pos = _cbor_decode_item(buf, pos)
                chunks.extend(c)
            return bytes(chunks), pos + 1
        length, pos = _cbor_read_arg(buf, pos, ai)
        return buf[pos : pos + length], pos + length
    if major == 3:
        if ai == 31:
            parts: List[str] = []
            while buf[pos] != 0xFF:
                c, pos = _cbor_decode_item(buf, pos)
                parts.append(c)
            return "".join(parts), pos + 1
        length, pos = _cbor_read_arg(buf, pos, ai)
        return buf[pos : pos + length].decode("utf-8", errors="replace"), pos + length
    if major == 4:
        arr: List[Any] = []
        if ai == 31:
            while buf[pos] != 0xFF:
                item, pos = _cbor_decode_item(buf, pos)
                arr.append(item)
            return arr, pos + 1
        length, pos = _cbor_read_arg(buf, pos, ai)
        for _ in range(length):
            item, pos = _cbor_decode_item(buf, pos)
            arr.append(item)
        return arr, pos
    if major == 5:
        obj: Dict[Any, Any] = {}
        if ai == 31:
            while buf[pos] != 0xFF:
                k, pos = _cbor_decode_item(buf, pos)
                v, pos = _cbor_decode_item(buf, pos)
                obj[k] = v
            return obj, pos + 1
        length, pos = _cbor_read_arg(buf, pos, ai)
        for _ in range(length):
            k, pos = _cbor_decode_item(buf, pos)
            v, pos = _cbor_decode_item(buf, pos)
            obj[k] = v
        return obj, pos
    if major == 6:
        _tag, pos = _cbor_read_arg(buf, pos, ai)
        return _cbor_decode_item(buf, pos)
    if major == 7:
        if ai == 20:
            return False, pos
        if ai == 21:
            return True, pos
        if ai in (22, 23):
            return None, pos
        if ai == 24:
            return buf[pos], pos + 1
        if ai == 25:
            return struct.unpack_from(">e", buf, pos)[0], pos + 2
        if ai == 26:
            return struct.unpack_from(">f", buf, pos)[0], pos + 4
        if ai == 27:
            return struct.unpack_from(">d", buf, pos)[0], pos + 8
        return None, pos

    raise CBORDecodeError(f"Unsupported CBOR major type: {major}")


def decode_cbor(buf: bytes) -> Any:
    val, _pos = _cbor_decode_item(buf, 0)
    return val


def _decompress_questie_bytes(raw: bytes) -> bytes:
    for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS, zlib.MAX_WBITS | 32):
        try:
            return zlib.decompress(raw, wbits)
        except zlib.error:
            continue
    return raw


def _as_text(val: Any) -> str:
    if isinstance(val, bytes):
        return val.decode("utf-8", errors="replace").strip()
    if isinstance(val, str):
        return val.strip()
    return ""


def _to_json_safe(obj: Any) -> Any:
    """Recursively convert CBOR bytes/keys into JSON-serializable Python types."""
    if isinstance(obj, bytes):
        return obj.decode("utf-8", errors="replace")
    if isinstance(obj, dict):
        return {
            (k.decode("utf-8", errors="replace") if isinstance(k, bytes) else str(k)): _to_json_safe(v)
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_to_json_safe(v) for v in obj]
    return obj


def _to_int_list(val: Any) -> List[int]:
    if not isinstance(val, list):
        return []
    out: List[int] = []
    for x in val:
        if isinstance(x, int):
            out.append(x)
    return out


def _find_questiedb_toc(addon_dir: Path) -> Optional[Path]:
    if addon_dir.is_file() and addon_dir.suffix.lower() == ".toc":
        return addon_dir
    search_roots = [addon_dir]
    if (addon_dir / "QuestieDB").is_dir():
        search_roots.insert(0, addon_dir / "QuestieDB")
    for root in search_roots:
        if not root.is_dir():
            continue
        tocs = sorted(root.glob("QuestieDB*.toc"))
        if tocs:
            for pref in ("forever", "classic", "era", "tbc", "wrath", "titan"):
                for c in tocs:
                    if pref in c.name.lower():
                        return c
            return tocs[0]
    return None


def _get_stored(meta: Dict[str, str], key: str) -> Optional[str]:
    val = meta.get(key)
    if val is None:
        return None
    if val.startswith("~"):
        m = _CHUNK_HEADER_RE.match(val)
        if m:
            parts = int(m.group(1))
            return "".join(meta.get(f"{key}-{i}", "") for i in range(1, parts + 1))
    return val


def _decode_compressed_cbor(meta: Dict[str, str], key: str) -> Any:
    stored = _get_stored(meta, key)
    if not stored:
        return None
    raw = base64.b64decode(stored)
    return decode_cbor(_decompress_questie_bytes(raw))


def _decode_table_field(meta: Dict[str, str], key: str) -> Any:
    stored = _get_stored(meta, key)
    if not stored:
        return None
    try:
        return decode_cbor(base64.b64decode(stored))
    except Exception:
        return None


def _decode_l10n_column(block: Any, col_idx_1based: int, id_list: List[int]) -> Dict[int, Any]:
    """Decode a QuestieDB l10n column (scalar string or list of strings) aligned with id_list."""
    out: Dict[int, Any] = {}
    if not block:
        return out

    col = None
    if isinstance(block, dict):
        col = (
            block.get(col_idx_1based)
            or block.get(str(col_idx_1based))
            or block.get(str(col_idx_1based).encode("ascii"))
        )
    elif isinstance(block, list) and len(block) >= col_idx_1based:
        col = block[col_idx_1based - 1]

    def _conv(v: Any) -> Any:
        if isinstance(v, list):
            return [_as_text(x) for x in v if _as_text(x)]
        return _as_text(v)

    if isinstance(col, list):
        for i, val in enumerate(col):
            if i < len(id_list) and val is not None:
                c = _conv(val)
                if c:
                    out[int(id_list[i])] = c
    elif isinstance(col, dict):
        for k, val in col.items():
            if val is None:
                continue
            try:
                pos = int(k.decode("ascii") if isinstance(k, bytes) else k)
            except (TypeError, ValueError):
                continue
            if 1 <= pos <= len(id_list):
                c = _conv(val)
                if c:
                    out[int(id_list[pos - 1])] = c
    return out


def _load_classic_drop_rates(addon_root: Path) -> Dict[int, Dict[int, float]]:
    """Parse support/Forever/DropTables/classicItemDrops.lua -> {item_id: {npc_id: pct}}."""
    rates: Dict[int, Dict[int, float]] = {}
    candidates = list(addon_root.glob("support/*/DropTables/*ItemDrops*.lua"))
    if not candidates:
        return rates
    current_item: Optional[int] = None
    try:
        with candidates[0].open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                m_item = _DROP_ITEM_RE.match(line)
                if m_item:
                    current_item = int(m_item.group(1))
                    rates.setdefault(current_item, {})
                    continue
                if current_item is not None:
                    m_rate = _DROP_RATE_RE.match(line)
                    if m_rate:
                        rates[current_item][int(m_rate.group(1))] = round(float(m_rate.group(2)), 2)
                    elif line.strip().startswith("}"):
                        current_item = None
    except OSError:
        pass
    return rates


def _load_quest_xp(addon_root: Path) -> Dict[int, int]:
    """Parse support/Forever/QuestXP/xpDB-classic.lua -> {quest_id: xp}."""
    xp_map: Dict[int, int] = {}
    candidates = list(addon_root.glob("support/*/QuestXP/xpDB-*.lua"))
    for p in sorted(candidates):
        try:
            with p.open("r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    m = _XP_LINE_RE.match(line)
                    if m:
                        qid = int(m.group(1))
                        xp = int(m.group(3))
                        if xp > 0 and qid not in xp_map:
                            xp_map[qid] = xp
        except OSError:
            continue
    return xp_map


def _normalize_questgivers(raw: Any) -> Dict[str, List[int]]:
    """Convert Questie questgivers table { [1]=npcIds, [2]=objectIds, [3]=itemIds } into clean JSON dict."""
    if not raw:
        return {}
    out: Dict[str, List[int]] = {}
    if isinstance(raw, list):
        if len(raw) >= 1 and isinstance(raw[0], list) and raw[0]:
            out["npcs"] = _to_int_list(raw[0])
        if len(raw) >= 2 and isinstance(raw[1], list) and raw[1]:
            out["objects"] = _to_int_list(raw[1])
        if len(raw) >= 3 and isinstance(raw[2], list) and raw[2]:
            out["items"] = _to_int_list(raw[2])
    elif isinstance(raw, dict):
        for idx, key in ((1, "npcs"), (2, "objects"), (3, "items")):
            val = raw.get(idx) or raw.get(str(idx))
            if isinstance(val, list) and val:
                out[key] = _to_int_list(val)
    return out


def _normalize_objectives(raw: Any) -> Dict[str, Any]:
    """Convert Questie 6-slot objectives table into named dict (creatures, objects, items, rep, kill_credits, spells)."""
    if not raw:
        return {}
    slot_names = ("creatures", "objects", "items", "reputation", "kill_credits", "spells")
    out: Dict[str, Any] = {}
    if isinstance(raw, list):
        for i, name in enumerate(slot_names):
            if i < len(raw) and raw[i]:
                out[name] = _to_json_safe(raw[i])
    elif isinstance(raw, dict):
        for i, name in enumerate(slot_names, start=1):
            val = raw.get(i) or raw.get(str(i))
            if val:
                out[name] = _to_json_safe(val)
    return out


def _normalize_spawns(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    return _to_json_safe(raw)


def _normalize_rep_rewards(raw: Any) -> List[Dict[str, int]]:
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, int]] = []
    for pair in raw:
        if isinstance(pair, list) and len(pair) >= 2 and isinstance(pair[0], int) and isinstance(pair[1], int):
            out.append({"faction_id": pair[0], "value": pair[1]})
    return out


def _normalize_pair(raw: Any, k1: str, k2: str) -> Dict[str, int]:
    if isinstance(raw, list) and len(raw) >= 2 and isinstance(raw[0], int) and isinstance(raw[1], int):
        return {k1: raw[0], k2: raw[1]}
    return {}


def load_questiedb_addon(
    addon_path_str: str,
    locale: str = "zhCN",
    logger: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """Load full enriched Quests, NPCs, GameObjects, and Item relations from QuestieDB baked TOC."""
    result: Dict[str, List[Dict[str, Any]]] = {
        "quests": [],
        "npcs": [],
        "game_objects": [],
        "items": [],
    }
    if not addon_path_str or not addon_path_str.strip():
        return result

    addon_path = Path(addon_path_str.strip()).expanduser()
    toc_path = _find_questiedb_toc(addon_path)
    if toc_path is None or not toc_path.is_file():
        if logger:
            logger("WARN", f"未在 {addon_path} 中发现 QuestieDB_*.toc 文件，已跳过插件数据融合。")
        return result

    addon_root = toc_path.parent
    drop_rates = _load_classic_drop_rates(addon_root)
    quest_xp_map = _load_quest_xp(addon_root)

    # Stream-load needed metadata keys (skipping other locales like deDE/frFR/ruRU/etc. to stay fast!)
    l10n_prefixes = (
        f"X-l10n-{locale}-Quest",
        f"X-l10n-{locale}-Npc",
        f"X-l10n-{locale}-Object",
        f"X-l10n-{locale}-Item",
    )
    meta: Dict[str, str] = {}
    with toc_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.startswith("## X-"):
                continue
            colon = line.find(":", 3)
            if colon == -1:
                continue
            key = line[3:colon].strip()
            if key.startswith("X-l10n-") and not key.startswith(l10n_prefixes):
                continue
            meta[key] = line[colon + 1 :].strip()

    flavor = meta.get("X-Flavor", "QuestieDB")
    source_tag = f"questiedb:{flavor}"
    if logger:
        logger(
            "INFO",
            f"正在全量解析 QuestieDB: {toc_path.name} (Flavor={flavor}, 语言={locale}, 掉率表 {len(drop_rates):,} 件, 任务经验表 {len(quest_xp_map):,} 条)",
        )

    # 1. Items (parse first so we can invert Item.questRewards -> quests.reward_items_json!)
    quest_reward_items_map: Dict[int, List[Dict[str, int]]] = {}
    item_ids = _decode_compressed_cbor(meta, "X-Item-IDS") or []
    if isinstance(item_ids, list) and item_ids:
        i_l10n = _decode_compressed_cbor(meta, f"X-l10n-{locale}-Item")
        i_zh_names = _decode_l10n_column(i_l10n, 1, item_ids)
        items_out: List[Dict[str, Any]] = []
        for iid_raw in item_ids:
            iid = int(iid_raw)
            stored = _get_stored(meta, f"X-Item-{iid}-S")
            row = decode_cbor(base64.b64decode(stored)) if stored else {}
            if not isinstance(row, dict):
                row = {}

            name_en = _as_text(row.get(1) or row.get("1"))
            name_zh = str(i_zh_names.get(iid) or "").strip() or name_en
            if not name_zh:
                continue

            npc_drops_ids = _to_int_list(_decode_table_field(meta, f"X-Item-{iid}-2"))
            item_drop_rates = drop_rates.get(iid, {})
            # Merge npcDrops IDs with classicItemDrops exact % rates
            seen_npcs = set()
            dropped_by_npcs: List[Dict[str, Any]] = []
            for nid in npc_drops_ids:
                seen_npcs.add(nid)
                entry: Dict[str, Any] = {"npc_id": nid}
                if nid in item_drop_rates:
                    entry["drop_rate"] = item_drop_rates[nid]
                dropped_by_npcs.append(entry)
            for nid, pct in item_drop_rates.items():
                if nid not in seen_npcs:
                    dropped_by_npcs.append({"npc_id": nid, "drop_rate": pct})

            obj_drops = _to_int_list(_decode_table_field(meta, f"X-Item-{iid}-3"))
            item_drops = _to_int_list(_decode_table_field(meta, f"X-Item-{iid}-4"))
            quest_rewards = _to_int_list(_decode_table_field(meta, f"X-Item-{iid}-6"))
            vendors = _to_int_list(_decode_table_field(meta, f"X-Item-{iid}-14"))
            related_quests = _to_int_list(_decode_table_field(meta, f"X-Item-{iid}-15"))

            for qid in quest_rewards:
                quest_reward_items_map.setdefault(qid, []).append({"item_id": iid, "qty": 1})

            items_out.append(
                {
                    "item_id": iid,
                    "name": name_zh,
                    "name_en": name_en,
                    "item_level": max(0, int(row.get(9) or row.get("9") or 0)),
                    "required_level": max(0, int(row.get(10) or row.get("10") or 0)),
                    "class_id": max(0, int(row.get(12) or row.get("12") or 0)),
                    "subclass_id": max(0, int(row.get(13) or row.get("13") or 0)),
                    "flags": max(0, int(row.get(7) or row.get("7") or 0)),
                    "start_quest_id": max(0, int(row.get(5) or row.get("5") or 0)),
                    "teaches_spell_id": max(0, int(row.get(16) or row.get("16") or 0)),
                    "dropped_by_npcs_json": json.dumps(dropped_by_npcs),
                    "dropped_by_objects_json": json.dumps(obj_drops),
                    "contained_in_items_json": json.dumps(item_drops),
                    "sold_by_npcs_json": json.dumps(vendors),
                    "reward_from_quests_json": json.dumps(quest_rewards),
                    "related_quests_json": json.dumps(related_quests),
                    "source": source_tag,
                }
            )
        result["items"] = items_out
        if logger:
            logger(
                "SUCCESS",
                f"QuestieDB 物品关系解析完成: {len(items_out):,} 件（含掉落/掉率/出售NPC/任务奖励反查/配方学习）",
            )

    # 2. Quests (full quest chains, objectives, starters/finishers, XP, rewards)
    quest_ids = _decode_compressed_cbor(meta, "X-Quest-IDS") or []
    if isinstance(quest_ids, list) and quest_ids:
        q_l10n_block = _decode_compressed_cbor(meta, f"X-l10n-{locale}-Quest")
        q_zh_names = _decode_l10n_column(q_l10n_block, 1, quest_ids)
        q_zh_obj_texts = _decode_l10n_column(q_l10n_block, 2, quest_ids)
        quests_out: List[Dict[str, Any]] = []
        for qid_raw in quest_ids:
            qid = int(qid_raw)
            stored = _get_stored(meta, f"X-Quest-{qid}-S")
            row = decode_cbor(base64.b64decode(stored)) if stored else {}
            if not isinstance(row, dict):
                row = {}

            title_en = _as_text(row.get(1) or row.get("1"))
            title = str(q_zh_names.get(qid) or "").strip() or title_en
            if not title:
                continue

            req_lvl = int(row.get(4) or row.get("4") or 0)
            q_lvl = int(row.get(5) or row.get("5") or 0)
            req_races = int(row.get(6) or row.get("6") or 0)
            req_classes = int(row.get(7) or row.get("7") or 0)
            source_item_id = int(row.get(11) or row.get("11") or 0)
            zone_or_sort = int(row.get(17) or row.get("17") or 0)
            next_quest_id = int(row.get(22) or row.get("22") or 0)
            quest_flags = int(row.get(23) or row.get("23") or 0)
            special_flags = int(row.get(24) or row.get("24") or 0)
            parent_quest_id = int(row.get(25) or row.get("25") or 0)
            breadcrumb_for = int(row.get(27) or row.get("27") or 0)

            started_by = _normalize_questgivers(_decode_table_field(meta, f"X-Quest-{qid}-2"))
            finished_by = _normalize_questgivers(_decode_table_field(meta, f"X-Quest-{qid}-3"))

            obj_texts = q_zh_obj_texts.get(qid)
            if not obj_texts:
                raw_obj_txt = _decode_table_field(meta, f"X-Quest-{qid}-8")
                obj_texts = [_as_text(x) for x in raw_obj_txt if _as_text(x)] if isinstance(raw_obj_txt, list) else []

            objectives = _normalize_objectives(_decode_table_field(meta, f"X-Quest-{qid}-10"))
            pre_group = _to_int_list(_decode_table_field(meta, f"X-Quest-{qid}-12"))
            pre_single = _to_int_list(_decode_table_field(meta, f"X-Quest-{qid}-13"))
            child_quests = _to_int_list(_decode_table_field(meta, f"X-Quest-{qid}-14"))
            exclusive_to = _to_int_list(_decode_table_field(meta, f"X-Quest-{qid}-16"))
            req_skill = _normalize_pair(_decode_table_field(meta, f"X-Quest-{qid}-18"), "skill_id", "value")
            req_min_rep = _normalize_pair(_decode_table_field(meta, f"X-Quest-{qid}-19"), "faction_id", "value")
            rep_reward = _normalize_rep_rewards(_decode_table_field(meta, f"X-Quest-{qid}-26"))
            breadcrumbs = _to_int_list(_decode_table_field(meta, f"X-Quest-{qid}-28"))

            reward_items = quest_reward_items_map.get(qid, [])

            quests_out.append(
                {
                    "quest_id": qid,
                    "title": title,
                    "title_en": title_en,
                    "min_level": max(0, req_lvl),
                    "quest_level": max(0, q_lvl),
                    "area_id": zone_or_sort if zone_or_sort > 0 else 0,
                    "zone_or_sort": zone_or_sort,
                    "required_races": max(0, req_races),
                    "required_classes": max(0, req_classes),
                    "quest_flags": max(0, quest_flags),
                    "special_flags": max(0, special_flags),
                    "reward_xp": quest_xp_map.get(qid, 0),
                    "reward_money_copper": 0,
                    "reward_items_json": json.dumps(reward_items),
                    "source_item_id": max(0, source_item_id),
                    "objectives_text_json": json.dumps(obj_texts, ensure_ascii=False),
                    "objectives_json": json.dumps(objectives, ensure_ascii=False),
                    "started_by_json": json.dumps(started_by),
                    "finished_by_json": json.dumps(finished_by),
                    "pre_quest_single_json": json.dumps(pre_single),
                    "pre_quest_group_json": json.dumps(pre_group),
                    "next_quest_id": max(0, next_quest_id),
                    "parent_quest_id": max(0, parent_quest_id),
                    "child_quests_json": json.dumps(child_quests),
                    "exclusive_to_json": json.dumps(exclusive_to),
                    "breadcrumbs_json": json.dumps(breadcrumbs),
                    "breadcrumb_for_quest_id": max(0, breadcrumb_for),
                    "reputation_reward_json": json.dumps(rep_reward),
                    "required_skill_json": json.dumps(req_skill),
                    "required_min_rep_json": json.dumps(req_min_rep),
                    "source": source_tag,
                }
            )
        result["quests"] = quests_out

        # Invert quest item objectives & source_item_id -> items.related_quests_json so any item
        # (e.g. Thorium Bar 12359, Wrathtail Head 5490) can directly query which quests require it!
        item_to_quests: Dict[int, set] = {}
        for q in quests_out:
            qid = int(q["quest_id"])
            if q["source_item_id"] > 0:
                item_to_quests.setdefault(int(q["source_item_id"]), set()).add(qid)
            try:
                obj_dict = json.loads(q["objectives_json"])
            except Exception:
                obj_dict = {}
            for entry in obj_dict.get("items", []) if isinstance(obj_dict, dict) else []:
                if isinstance(entry, list) and entry and isinstance(entry[0], int) and entry[0] > 0:
                    item_to_quests.setdefault(entry[0], set()).add(qid)
                elif isinstance(entry, int) and entry > 0:
                    item_to_quests.setdefault(entry, set()).add(qid)
            try:
                sb = json.loads(q["started_by_json"])
            except Exception:
                sb = {}
            for iid in sb.get("items", []) if isinstance(sb, dict) else []:
                if isinstance(iid, int) and iid > 0:
                    item_to_quests.setdefault(iid, set()).add(qid)

        if item_to_quests and result["items"]:
            for it in result["items"]:
                iid = int(it["item_id"])
                extra_q = item_to_quests.get(iid)
                if extra_q:
                    cur = set(json.loads(it.get("related_quests_json") or "[]"))
                    cur.update(extra_q)
                    it["related_quests_json"] = json.dumps(sorted(cur))

        if logger:
            logger(
                "SUCCESS",
                f"QuestieDB 任务解析完成: {len(quests_out):,} 条（中文译名 {len(q_zh_names):,} 条，含任务链/目标/接交NPC/经验/奖励物品，反查关联 {len(item_to_quests):,} 件物品）",
            )

    # 3. NPCs (full spawns, quest starts/ends, faction reaction, flags)
    npc_ids = _decode_compressed_cbor(meta, "X-Npc-IDS") or []
    if isinstance(npc_ids, list) and npc_ids:
        n_l10n_block = _decode_compressed_cbor(meta, f"X-l10n-{locale}-Npc")
        n_zh_names = _decode_l10n_column(n_l10n_block, 1, npc_ids)
        n_zh_subnames = _decode_l10n_column(n_l10n_block, 2, npc_ids)
        npcs_out: List[Dict[str, Any]] = []
        for nid_raw in npc_ids:
            nid = int(nid_raw)
            stored = _get_stored(meta, f"X-Npc-{nid}-S")
            row = decode_cbor(base64.b64decode(stored)) if stored else {}
            if not isinstance(row, dict):
                row = {}

            name_en = _as_text(row.get(1) or row.get("1"))
            name = str(n_zh_names.get(nid) or "").strip() or name_en
            if not name:
                continue
            subname_en = _as_text(row.get(14) or row.get("14"))
            subname = str(n_zh_subnames.get(nid) or "").strip() or subname_en

            min_lvl = int(row.get(4) or row.get("4") or 0)
            max_lvl = int(row.get(5) or row.get("5") or min_lvl)
            rank = int(row.get(6) or row.get("6") or 0)
            zone_id = int(row.get(9) or row.get("9") or 0)
            faction_id = int(row.get(12) or row.get("12") or 0)
            friendly = _as_text(row.get(13) or row.get("13"))
            npc_flags = int(row.get(15) or row.get("15") or 0)

            spawns = _normalize_spawns(_decode_table_field(meta, f"X-Npc-{nid}-7"))
            quest_starts = _to_int_list(_decode_table_field(meta, f"X-Npc-{nid}-10"))
            quest_ends = _to_int_list(_decode_table_field(meta, f"X-Npc-{nid}-11"))

            npcs_out.append(
                {
                    "creature_id": nid,
                    "name": name,
                    "name_en": name_en,
                    "subname": subname,
                    "subname_en": subname_en,
                    "creature_type": 0,
                    "classification": max(0, rank),
                    "min_level": max(0, min_lvl),
                    "max_level": max(0, max_lvl),
                    "faction_template_id": max(0, faction_id),
                    "zone_id": max(0, zone_id),
                    "friendly_to_faction": friendly,
                    "npc_flags": max(0, npc_flags),
                    "spawns_json": json.dumps(spawns),
                    "quest_starts_json": json.dumps(quest_starts),
                    "quest_ends_json": json.dumps(quest_ends),
                    "source": source_tag,
                }
            )
        result["npcs"] = npcs_out
        if logger:
            logger(
                "SUCCESS",
                f"QuestieDB NPC 解析完成: {len(npcs_out):,} 条（含刷新坐标/地区/阵营反应/接交任务）",
            )

    # 4. GameObjects (spawns, zone, quest starts/ends)
    obj_ids = _decode_compressed_cbor(meta, "X-Object-IDS") or []
    if isinstance(obj_ids, list) and obj_ids:
        o_l10n_block = _decode_compressed_cbor(meta, f"X-l10n-{locale}-Object")
        o_zh_names = _decode_l10n_column(o_l10n_block, 1, obj_ids)
        objs_out: List[Dict[str, Any]] = []
        for oid_raw in obj_ids:
            oid = int(oid_raw)
            stored = _get_stored(meta, f"X-Object-{oid}-S")
            row = decode_cbor(base64.b64decode(stored)) if stored else {}
            if not isinstance(row, dict):
                row = {}

            name_en = _as_text(row.get(1) or row.get("1"))
            name = str(o_zh_names.get(oid) or "").strip() or name_en
            if not name:
                continue

            zone_id = int(row.get(5) or row.get("5") or 0)
            faction_id = int(row.get(6) or row.get("6") or 0)
            quest_starts = _to_int_list(_decode_table_field(meta, f"X-Object-{oid}-2"))
            quest_ends = _to_int_list(_decode_table_field(meta, f"X-Object-{oid}-3"))
            spawns = _normalize_spawns(_decode_table_field(meta, f"X-Object-{oid}-4"))

            objs_out.append(
                {
                    "object_id": oid,
                    "name": name,
                    "name_en": name_en,
                    "object_type": 0,
                    "display_id": 0,
                    "zone_id": max(0, zone_id),
                    "faction_id": max(0, faction_id),
                    "spawns_json": json.dumps(spawns),
                    "quest_starts_json": json.dumps(quest_starts),
                    "quest_ends_json": json.dumps(quest_ends),
                    "source": source_tag,
                }
            )
        result["game_objects"] = objs_out
        if logger:
            logger(
                "SUCCESS",
                f"QuestieDB 道具 (GameObjects) 解析完成: {len(objs_out):,} 条（含刷新坐标/接交任务）",
            )

    return result
