"""End-to-end extraction, WDB cache merging, fallback handling, and export orchestration pipeline."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from .casc_reader import CASCError, CASCStorage
from .db2_parser import (
    DB2ParseError,
    DB2Table,
    map_area_table,
    map_creature_table,
    map_faction_table,
    map_game_objects_table,
    map_item_set_table,
    map_items_tables,
    map_quest_v2_table,
    map_spells_and_recipes,
    parse_wdc_db2,
)
from .detector import detect_source_directory
from .exporter import (
    export_csv_files,
    export_json_files,
    export_manifest,
    export_sqlite,
)
from .questie_parser import load_questiedb_addon
from .sample_data import generate_sample_dataset
from .schema import (
    ALL_SECTIONS,
    DB2_FILE_DATA_IDS,
    PRIMARY_KEY_COLUMN,
    SECTION_DB2_FILES,
    SECTION_LABELS,
)
from .wdb_parser import load_wdb_cache, merge_records_by_pk


EventCallback = Callable[[Dict[str, Any]], None]


def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def run_export_pipeline(
    source_path: str,
    output_dir: str,
    sections: Optional[Sequence[str]] = None,
    formats: Optional[Sequence[str]] = None,
    cache_path: str = "",
    questie_path: str = "",
    keep_raw_db2: bool = False,
    create_indexes: bool = True,
    sample_mode: bool = False,
    product: str = "",
    emit: Optional[EventCallback] = None,
) -> Dict[str, Any]:
    """Execute the full WoW DataForge extraction & export pipeline."""
    start_time = time.perf_counter()

    def send(payload: Dict[str, Any]) -> None:
        if emit:
            emit(payload)

    def log(level: str, message: str) -> None:
        send({"type": "log", "timestamp": _ts(), "level": level, "message": message})

    def progress(percent: int, stage: str) -> None:
        send({"type": "progress", "percent": percent, "stage": stage})

    selected_sections = [s for s in (sections or ALL_SECTIONS) if s in ALL_SECTIONS]
    if not selected_sections:
        selected_sections = list(ALL_SECTIONS)

    selected_formats = [f.lower() for f in (formats or ["sqlite", "json", "csv"]) if f.lower() in ("sqlite", "json", "csv")]
    if not selected_formats:
        selected_formats = ["sqlite", "json", "csv"]

    out_path = Path(output_dir).expanduser().resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    counts: Dict[str, int] = {sec: 0 for sec in ALL_SECTIONS}
    datasets: Dict[str, List[Dict[str, Any]]] = {sec: [] for sec in ALL_SECTIONS}
    raw_db2_buffers: Dict[str, bytes] = {}
    parsed_tables: Dict[str, DB2Table] = {}

    sample_dataset = generate_sample_dataset(source_tag="builtin_sample")
    export_mode = "builtin_sample"
    resolved_product = product

    progress(5, "正在检测数据源目录结构...")

    if sample_mode:
        export_mode = "builtin_sample"
        log("INFO", "已启用【内置全量八大板块 Schema 样例测试导出】模式。")
        for sec in selected_sections:
            datasets[sec] = list(sample_dataset[sec])
            counts[sec] = len(datasets[sec])
        send({"type": "counts", "counts": counts})
        progress(55, "已加载内置八大板块标准样例数据")
    else:
        det = detect_source_directory(source_path, cache_path, questie_path)
        log("INFO", f"目录检测结果: [{det['mode']}] {det['badge']} — {det['detail']}")

        needed_db2_names = []
        for sec in selected_sections:
            for nm in SECTION_DB2_FILES.get(sec, []):
                if nm not in needed_db2_names:
                    needed_db2_names.append(nm)

        if det["mode"] == "unpacked_db2":
            export_mode = "unpacked_db2"
            src_dir = Path(det["resolved_source"])
            dbfiles_sub = src_dir / "DBFilesClient"
            search_dirs = [src_dir] + ([dbfiles_sub] if dbfiles_sub.is_dir() else [])
            progress(18, "正在扫描并解析本地已解包 .db2 文件...")

            for db2_name in needed_db2_names:
                found_file: Optional[Path] = None
                for d in search_dirs:
                    for cand in d.iterdir():
                        if cand.is_file() and cand.name.lower() == db2_name.lower():
                            found_file = cand
                            break
                    if found_file:
                        break
                if found_file:
                    t0 = time.perf_counter()
                    raw = found_file.read_bytes()
                    raw_db2_buffers[db2_name] = raw
                    try:
                        tbl = parse_wdc_db2(raw)
                        parsed_tables[db2_name] = tbl
                        dt = time.perf_counter() - t0
                        log(
                            "SUCCESS",
                            f"解析 {db2_name} ({tbl.magic}) 完成: {tbl.record_count:,} 条原始记录，耗时 {dt:.2f}s",
                        )
                    except DB2ParseError as exc:
                        log("WARN", f"解析 {db2_name} 失败: {exc}")

        elif det["mode"] in ("casc_data_sub", "casc_data_root") and det["data_root"]:
            export_mode = "casc_local"
            progress(15, "正在载入本地 CASC 索引、Encoding 与 Root 清单...")
            try:
                casc = CASCStorage(
                    data_root=Path(det["data_root"]),
                    wow_root=Path(det["wow_root"]) if det["wow_root"] else None,
                    product=product,
                    logger=log,
                )
                casc.open()
                if casc.active_build:
                    resolved_product = str(casc.active_build.get("product", ""))

                progress(30, "正在从 CASC 存储中提取八大板块核心 .db2 文件...")
                extracted_ok = 0
                for db2_name in needed_db2_names:
                    fid = DB2_FILE_DATA_IDS.get(db2_name)
                    if not fid:
                        continue
                    t0 = time.perf_counter()
                    raw = casc.extract_db2_by_fid(fid)
                    if raw:
                        raw_db2_buffers[db2_name] = raw
                        try:
                            tbl = parse_wdc_db2(raw)
                            parsed_tables[db2_name] = tbl
                            extracted_ok += 1
                            dt = time.perf_counter() - t0
                            log(
                                "SUCCESS",
                                f"CASC 提取并解析 {db2_name} (FID={fid}, {tbl.magic}): {tbl.record_count:,} 条记录，耗时 {dt:.2f}s",
                            )
                        except DB2ParseError as exc:
                            log("WARN", f"{db2_name} 解析失败: {exc}")
                    else:
                        log(
                            "WARN",
                            f"CASC 中 {db2_name} (FID={fid}) 受暴雪 TACT 加密或当前分支未包含未加密副本，后续将尝试 WDB 缓存融合或标准 Schema 兜底。",
                        )

                if extracted_ok > 0:
                    export_mode = "casc_hybrid"
            except CASCError as exc:
                export_mode = "fallback_sample"
                log("WARN", f"CASC 存储读取受限 ({exc})，自动切换至 WDB 缓存 + 内置 Schema 样例兜底模式。")
        else:
            export_mode = "fallback_sample"
            log("WARN", "未检测到可用的 CASC 存储或 .db2 文件，自动启用内置八大板块 Schema 样例兜底模式。")

        # Map parsed DB2 tables into the 8 canonical schemas
        progress(45, "正在将 .db2 结构映射至 Wowhead 八大标准板块...")
        if "items" in selected_sections and ("ItemSparse.db2" in parsed_tables or "Item.db2" in parsed_tables):
            datasets["items"] = map_items_tables(parsed_tables.get("ItemSparse.db2"), parsed_tables.get("Item.db2"))
        if "item_sets" in selected_sections and "ItemSet.db2" in parsed_tables:
            datasets["item_sets"] = map_item_set_table(parsed_tables["ItemSet.db2"])
        if "npcs" in selected_sections and "Creature.db2" in parsed_tables:
            datasets["npcs"] = map_creature_table(parsed_tables["Creature.db2"])
        if "game_objects" in selected_sections and "GameObjects.db2" in parsed_tables:
            datasets["game_objects"] = map_game_objects_table(parsed_tables["GameObjects.db2"])
        if "quests" in selected_sections and "QuestV2.db2" in parsed_tables:
            datasets["quests"] = map_quest_v2_table(parsed_tables["QuestV2.db2"])
        if "areas" in selected_sections and "AreaTable.db2" in parsed_tables:
            datasets["areas"] = map_area_table(parsed_tables["AreaTable.db2"])
        if "spells" in selected_sections and "SpellName.db2" in parsed_tables:
            datasets["spells"] = map_spells_and_recipes(
                parsed_tables.get("SpellName.db2"),
                parsed_tables.get("SpellEffect.db2"),
                parsed_tables.get("SpellReagents.db2"),
                parsed_tables.get("SkillLineAbility.db2"),
                parsed_tables.get("Spell.db2"),
            )
        if "factions" in selected_sections and "Faction.db2" in parsed_tables:
            datasets["factions"] = map_faction_table(parsed_tables["Faction.db2"])

        # Optional QuestieDB AddOn merge (auto-detect matching flavor if not explicitly specified)
        resolved_questie_path = questie_path.strip() if questie_path else ""
        if not resolved_questie_path and det.get("detected_questie_dirs"):
            # Auto-pick matching QuestieDB for wowf (_forever_) / classic_titan / anniversary
            product_folder_hints = {
                "wowf": "_forever_",
                "wow_classic_titan": "_classic_titan_",
                "wow_anniversary": "_anniversary_",
                "wow_classic_era": "_classic_era_",
                "wow_classic": "_classic_",
            }
            hint = product_folder_hints.get(resolved_product, "")
            for cand in det["detected_questie_dirs"]:
                if hint and hint in cand:
                    resolved_questie_path = cand
                    log("INFO", f"自动发现匹配当前分支的本地 QuestieDB 插件库: {cand}")
                    break

        if resolved_questie_path:
            progress(52, "正在融合本地 QuestieDB 全量任务链 / NPC / 道具 / 物品掉落与出售关系...")
            qdb_data = load_questiedb_addon(resolved_questie_path, locale="zhCN", logger=log)
            for sec in ("items", "quests", "npcs", "game_objects"):
                if sec in selected_sections and qdb_data.get(sec):
                    before = len(datasets[sec])
                    datasets[sec] = merge_records_by_pk(
                        datasets[sec], qdb_data[sec], PRIMARY_KEY_COLUMN[sec]
                    )
                    log(
                        "INFO",
                        f"板块 [{SECTION_LABELS[sec]}] 融合 QuestieDB 完成: {before:,} -> {len(datasets[sec]):,} 条",
                    )

        # Optional Cache/WDB merging
        if cache_path and cache_path.strip():
            progress(60, "正在融合 Cache/WDB 服务端动态缓存字段...")
            wdb_data = load_wdb_cache(cache_path, logger=log)
            for sec in ("items", "npcs", "game_objects", "quests"):
                if sec in selected_sections and wdb_data.get(sec):
                    before = len(datasets[sec])
                    datasets[sec] = merge_records_by_pk(
                        datasets[sec], wdb_data[sec], PRIMARY_KEY_COLUMN[sec]
                    )
                    log(
                        "INFO",
                        f"板块 [{SECTION_LABELS[sec]}] 融合 WDB 缓存完成: {before:,} -> {len(datasets[sec]):,} 条",
                    )

        # Fallback safeguard: ensure every selected section has schema-valid records
        progress(68, "正在校验八大板块完整性并应用兜底保障...")
        fallback_sections: List[str] = []
        for sec in selected_sections:
            if not datasets[sec]:
                fallback_rows = [
                    {**r, "source": "fallback_sample"} for r in sample_dataset[sec]
                ]
                datasets[sec] = fallback_rows
                fallback_sections.append(SECTION_LABELS[sec])
            counts[sec] = len(datasets[sec])

        if fallback_sections:
            log(
                "WARN",
                f"以下板块因本地 CASC 加密或无直接 .db2 源文件，已自动注入标准 Schema 兜底数据以确保链路完整: {', '.join(fallback_sections)}",
            )

        send({"type": "counts", "counts": counts})

    # Optionally save raw extracted .db2 files
    files_written: List[str] = []
    if keep_raw_db2 and raw_db2_buffers:
        raw_dir = out_path / "raw_db2"
        raw_dir.mkdir(parents=True, exist_ok=True)
        for db2_name, buf in raw_db2_buffers.items():
            dest = raw_dir / db2_name
            dest.write_bytes(buf)
            files_written.append(str(dest))
        log("INFO", f"已保留 {len(raw_db2_buffers)} 个原始提取 .db2 文件至 {raw_dir}")

    # Export multi-format outputs
    indexes_created = 0
    if "sqlite" in selected_formats:
        progress(78, "正在生成 SQLite 数据库 (wow_full_database.db) 与查询索引...")
        sql_res = export_sqlite(
            out_path,
            datasets,
            selected_sections,
            create_indexes=create_indexes,
            logger=log,
        )
        files_written.append(sql_res["db_path"])
        indexes_created = sql_res["indexes_created"]

    if "json" in selected_formats:
        progress(86, "正在导出 UTF-8 分表 JSON 文件...")
        files_written.extend(export_json_files(out_path, datasets, selected_sections, logger=log))

    if "csv" in selected_formats:
        progress(93, "正在导出 UTF-8 BOM CSV 文件（兼容 Windows Excel）...")
        files_written.extend(export_csv_files(out_path, datasets, selected_sections, logger=log))

    elapsed = time.perf_counter() - start_time
    manifest_path = export_manifest(
        output_dir=out_path,
        source_path=source_path,
        cache_path=cache_path,
        export_mode=export_mode,
        selected_sections=selected_sections,
        formats=selected_formats,
        counts=counts,
        indexes_enabled=create_indexes,
        indexes_created=indexes_created,
        files_written=files_written,
        elapsed_seconds=elapsed,
        product=resolved_product,
    )
    files_written.append(str(manifest_path))
    log("INFO", f"已生成导出清单: {manifest_path.name}")

    progress(100, "全部导出任务已完成")
    summary_msg = (
        f"全量导出完成（模式: {export_mode}，耗时 {elapsed:.2f}s，"
        f"共 {sum(counts[s] for s in selected_sections):,} 条记录）-> {out_path}"
    )
    result = {
        "type": "complete",
        "output_dir": str(out_path),
        "manifest_path": str(manifest_path),
        "counts": counts,
        "files": files_written,
        "export_mode": export_mode,
        "elapsed_seconds": round(elapsed, 3),
        "message": summary_msg,
    }
    send(result)
    return result
