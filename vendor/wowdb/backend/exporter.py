"""Multi-format exporter (SQLite with indexes, UTF-8 JSON, UTF-8 BOM CSV, and manifest)."""

from __future__ import annotations

import csv
import json
import platform
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from .schema import (
    ALL_SECTIONS,
    JSON_OBJECT_COLUMNS,
    SQLITE_INDEX_DDL,
    SQLITE_TABLE_DDL,
    TABLE_COLUMNS,
    TEXT_COLUMNS,
)


def _normalize_row(section: str, row: Dict[str, Any]) -> Dict[str, Any]:
    cols = TABLE_COLUMNS[section]
    normalized: Dict[str, Any] = {}
    for col in cols:
        val = row.get(col)
        if val is None:
            if col in JSON_OBJECT_COLUMNS:
                val = "{}"
            elif col.endswith("_json"):
                val = "[]"
            elif col in TEXT_COLUMNS:
                val = ""
            else:
                val = 0
        normalized[col] = val
    return normalized


def _platform_display_name() -> str:
    sys_name = platform.system()
    if sys_name == "Darwin":
        return f"macOS ({platform.machine()})"
    if sys_name == "Windows":
        return f"Windows ({platform.machine()})"
    return f"{sys_name} ({platform.machine()})"


def export_sqlite(
    output_dir: Path,
    datasets: Dict[str, List[Dict[str, Any]]],
    selected_sections: Sequence[str],
    create_indexes: bool = True,
    logger: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, Any]:
    """Write wow_full_database.db with canonical 8-table schema, foreign keys, and indexes."""
    db_path = output_dir / "wow_full_database.db"
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    indexes_created = 0
    try:
        conn.execute("PRAGMA journal_mode = MEMORY;")
        conn.execute("PRAGMA synchronous = OFF;")
        # Defer strict FK enforcement during batch load so live WDB partial records never fail insert
        conn.execute("PRAGMA foreign_keys = OFF;")

        # Always create tables in parent-before-child order for clean schema inspection
        creation_order = [
            "areas",
            "items",
            "item_sets",
            "npcs",
            "game_objects",
            "quests",
            "spells",
            "factions",
        ]
        for sec in creation_order:
            if sec in selected_sections:
                conn.execute(SQLITE_TABLE_DDL[sec])

        for sec in creation_order:
            if sec not in selected_sections:
                continue
            rows = datasets.get(sec, [])
            cols = TABLE_COLUMNS[sec]
            placeholders = ", ".join("?" for _ in cols)
            col_list = ", ".join(cols)
            sql = f"INSERT OR REPLACE INTO {sec} ({col_list}) VALUES ({placeholders})"
            batch = [tuple(_normalize_row(sec, r)[c] for c in cols) for r in rows]
            if batch:
                conn.executemany(sql, batch)

        if create_indexes:
            for sec in creation_order:
                if sec not in selected_sections:
                    continue
                for idx_sql in SQLITE_INDEX_DDL.get(sec, []):
                    conn.execute(idx_sql)
                    indexes_created += 1

        conn.commit()
    finally:
        conn.close()

    if logger:
        logger(
            "SUCCESS",
            f"SQLite 数据库写入完成: {db_path.name}（{len(selected_sections)} 张表，索引 {indexes_created} 个）",
        )
    return {
        "db_path": str(db_path),
        "indexes_created": indexes_created,
    }


def export_json_files(
    output_dir: Path,
    datasets: Dict[str, List[Dict[str, Any]]],
    selected_sections: Sequence[str],
    logger: Optional[Callable[[str, str], None]] = None,
) -> List[str]:
    """Export one UTF-8 JSON file per selected section."""
    written: List[str] = []
    for sec in selected_sections:
        rows = [_normalize_row(sec, r) for r in datasets.get(sec, [])]
        out_path = output_dir / f"{sec}.json"
        out_path.write_text(
            json.dumps(rows, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        written.append(str(out_path))
    if logger:
        logger("SUCCESS", f"JSON 分表导出完成：共生成 {len(written)} 个 .json 文件")
    return written


def export_csv_files(
    output_dir: Path,
    datasets: Dict[str, List[Dict[str, Any]]],
    selected_sections: Sequence[str],
    logger: Optional[Callable[[str, str], None]] = None,
) -> List[str]:
    """Export one UTF-8 with BOM (utf-8-sig) CSV file per selected section for Windows Excel compatibility."""
    written: List[str] = []
    for sec in selected_sections:
        cols = TABLE_COLUMNS[sec]
        rows = [_normalize_row(sec, r) for r in datasets.get(sec, [])]
        out_path = output_dir / f"{sec}.csv"
        with out_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=cols)
            writer.writeheader()
            writer.writerows(rows)
        written.append(str(out_path))
    if logger:
        logger("SUCCESS", f"CSV (UTF-8 BOM) 分表导出完成：共生成 {len(written)} 个 .csv 文件")
    return written


def export_manifest(
    output_dir: Path,
    source_path: str,
    cache_path: str,
    export_mode: str,
    selected_sections: Sequence[str],
    formats: Sequence[str],
    counts: Dict[str, int],
    indexes_enabled: bool,
    indexes_created: int,
    files_written: List[str],
    elapsed_seconds: float,
    product: str = "",
) -> Path:
    """Write export_manifest.json summarizing export metadata, counts, and index status."""
    manifest = {
        "tool": "WoW DataForge",
        "schema_version": "1.0.0",
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "exported_at_local": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "platform": _platform_display_name(),
        "os_system": platform.system(),
        "source_path": source_path,
        "cache_path": cache_path,
        "product": product,
        "export_mode": export_mode,
        "selected_sections": list(selected_sections),
        "formats": list(formats),
        "record_counts": {sec: int(counts.get(sec, 0)) for sec in ALL_SECTIONS},
        "total_records": sum(int(counts.get(sec, 0)) for sec in selected_sections),
        "sqlite_indexes_enabled": bool(indexes_enabled),
        "sqlite_indexes_created": int(indexes_created),
        "elapsed_seconds": round(elapsed_seconds, 3),
        "files": [Path(p).name for p in files_written],
    }
    manifest_path = output_dir / "export_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest_path
