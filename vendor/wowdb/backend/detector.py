"""Cross-platform WoW directory, CASC storage, unpacked DB2, and Cache/WDB detector."""

from pathlib import Path
from typing import Any, Dict, List, Optional


def parse_build_info(build_info_path: Path) -> List[Dict[str, Any]]:
    """Parse Blizzard .build.info pipe-delimited table."""
    builds: List[Dict[str, Any]] = []
    if not build_info_path.is_file():
        return builds

    try:
        lines = build_info_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return builds

    if len(lines) < 2:
        return builds

    headers = [col.split("!")[0].strip() for col in lines[0].split("|")]
    for line in lines[1:]:
        if not line.strip():
            continue
        values = line.split("|")
        row = {headers[i]: values[i].strip() if i < len(values) else "" for i in range(len(headers))}
        product = row.get("Product", "") or row.get("Branch", "wow")
        builds.append(
            {
                "product": product,
                "version": row.get("Version", ""),
                "branch": row.get("Branch", ""),
                "build_key": row.get("Build Key", ""),
                "active": row.get("Active", "0") == "1",
            }
        )
    return builds


def discover_cache_wdb_dirs(wow_root: Optional[Path]) -> List[str]:
    """Find candidate Cache/WDB/<locale> folders under a WoW installation root."""
    if not wow_root or not wow_root.is_dir():
        return []

    found: List[str] = []
    try:
        for child in sorted(wow_root.iterdir()):
            if not child.is_dir():
                continue
            wdb_root = child / "Cache" / "WDB"
            if not wdb_root.is_dir():
                continue
            locale_dirs = [d for d in sorted(wdb_root.iterdir()) if d.is_dir()]
            if locale_dirs:
                for loc in locale_dirs:
                    if any(loc.glob("*.wdb")):
                        found.append(str(loc))
            elif any(wdb_root.glob("*.wdb")):
                found.append(str(wdb_root))
    except OSError:
        pass
    return found


def detect_cache_directory(cache_path_str: str) -> Dict[str, Any]:
    """Inspect optional Cache/WDB directory for .wdb files."""
    if not cache_path_str or not cache_path_str.strip():
        return {
            "cache_valid": False,
            "cache_wdb_files": [],
            "cache_badge": "",
        }

    p = Path(cache_path_str.strip()).expanduser()
    if not p.exists() or not p.is_dir():
        return {
            "cache_valid": False,
            "cache_wdb_files": [],
            "cache_badge": "缓存目录不存在",
        }

    wdb_files = sorted(f.name for f in p.glob("*.wdb"))
    # If user picked Cache/WDB instead of Cache/WDB/zhCN, check immediate child locale folders
    if not wdb_files:
        for child in sorted(p.iterdir()):
            if child.is_dir():
                sub_wdbs = sorted(f.name for f in child.glob("*.wdb"))
                if sub_wdbs:
                    wdb_files = [str(Path(child.name) / name) for name in sub_wdbs]
                    break

    if wdb_files:
        return {
            "cache_valid": True,
            "cache_wdb_files": wdb_files,
            "cache_badge": f"已关联 WDB 缓存（{len(wdb_files)} 个 .wdb）",
        }

    return {
        "cache_valid": False,
        "cache_wdb_files": [],
        "cache_badge": "缓存目录中未发现 .wdb 文件",
    }


def discover_questiedb_dirs(wow_root: Optional[Path]) -> List[str]:
    """Find candidate Interface/AddOns/QuestieDB folders under a WoW installation root."""
    if not wow_root or not wow_root.is_dir():
        return []

    found: List[str] = []
    try:
        for child in sorted(wow_root.iterdir()):
            if not child.is_dir():
                continue
            qdb_dir = child / "Interface" / "AddOns" / "QuestieDB"
            if qdb_dir.is_dir() and any(qdb_dir.glob("QuestieDB*.toc")):
                found.append(str(qdb_dir))
    except OSError:
        pass
    return found


def detect_questie_directory(questie_path_str: str) -> Dict[str, Any]:
    """Inspect optional QuestieDB AddOn directory."""
    if not questie_path_str or not questie_path_str.strip():
        return {
            "questie_valid": False,
            "questie_badge": "",
        }
    p = Path(questie_path_str.strip()).expanduser()
    if p.is_file() and p.suffix.lower() == ".toc":
        return {"questie_valid": True, "questie_badge": f"已关联 QuestieDB ({p.name})"}
    if not p.is_dir():
        return {"questie_valid": False, "questie_badge": "QuestieDB 目录不存在"}
    tocs = sorted(p.glob("QuestieDB*.toc"))
    if not tocs and (p / "QuestieDB").is_dir():
        tocs = sorted((p / "QuestieDB").glob("QuestieDB*.toc"))
    if tocs:
        return {"questie_valid": True, "questie_badge": f"已关联 QuestieDB ({tocs[0].name})"}
    return {"questie_valid": False, "questie_badge": "目录中未找到 QuestieDB*.toc"}


def detect_source_directory(
    source_path_str: str,
    cache_path_str: str = "",
    questie_path_str: str = "",
) -> Dict[str, Any]:
    """Detect whether the selected path is Data/data CASC storage, Data root, or unpacked .db2 folder."""
    cache_info = detect_cache_directory(cache_path_str)
    questie_info = detect_questie_directory(questie_path_str)

    if not source_path_str or not source_path_str.strip():
        return {
            "valid": False,
            "mode": "empty",
            "badge": "未选择数据源目录",
            "detail": "请选择魔兽世界 Data/data 目录或已解包 .db2 文件夹",
            "resolved_source": "",
            "data_root": None,
            "wow_root": None,
            "idx_count": 0,
            "data_archive_count": 0,
            "db2_count": 0,
            "builds": [],
            "detected_cache_dirs": [],
            "detected_questie_dirs": [],
            **cache_info,
            **questie_info,
        }

    src = Path(source_path_str.strip()).expanduser()
    if not src.exists() or not src.is_dir():
        return {
            "valid": False,
            "mode": "not_found",
            "badge": "目录不存在或无访问权限",
            "detail": f"路径未找到: {src}（可点击“生成样例测试包”进行兜底验证）",
            "resolved_source": str(src),
            "data_root": None,
            "wow_root": None,
            "idx_count": 0,
            "data_archive_count": 0,
            "db2_count": 0,
            "builds": [],
            "detected_cache_dirs": [],
            "detected_questie_dirs": [],
            **cache_info,
            **questie_info,
        }

    # 1. Check direct unpacked .db2 files (including DBFilesClient subfolder)
    direct_db2 = list(src.glob("*.db2")) + list(src.glob("*.DB2"))
    dbfiles_sub = src / "DBFilesClient"
    if not direct_db2 and dbfiles_sub.is_dir():
        direct_db2 = list(dbfiles_sub.glob("*.db2")) + list(dbfiles_sub.glob("*.DB2"))

    if direct_db2:
        return {
            "valid": True,
            "mode": "unpacked_db2",
            "badge": f"已检测到 {len(direct_db2)} 个 .db2 文件",
            "detail": f"直接解包 DB2 模式：{src}",
            "resolved_source": str(src),
            "data_root": None,
            "wow_root": None,
            "idx_count": 0,
            "data_archive_count": 0,
            "db2_count": len(direct_db2),
            "builds": [],
            "detected_cache_dirs": [],
            "detected_questie_dirs": [],
            **cache_info,
            **questie_info,
        }

    # 2. Check Data/data CASC chunk folder (contains *.idx and data.XXX)
    idx_files = list(src.glob("*.idx"))
    data_archives = [f for f in src.iterdir() if f.is_file() and f.name.startswith("data.")]
    if idx_files or data_archives:
        parent_data = src.parent
        wow_root = parent_data.parent if parent_data.name.lower() == "data" else parent_data
        builds = parse_build_info(wow_root / ".build.info")
        detected_caches = discover_cache_wdb_dirs(wow_root)
        detected_questies = discover_questiedb_dirs(wow_root)
        has_config = (parent_data / "config").is_dir()
        detail_parts = [
            f"索引 {len(idx_files)} 个",
            f"分块 {len(data_archives)} 个",
            f"配置目录{'就绪' if has_config else '缺失'}",
        ]
        if builds:
            detail_parts.append(f"分支 {len(builds)} 个 ({', '.join(b['product'] for b in builds[:3])})")
        return {
            "valid": True,
            "mode": "casc_data_sub",
            "badge": "已识别 Data/data 分块目录（关联父级 Data 索引）",
            "detail": " · ".join(detail_parts),
            "resolved_source": str(src),
            "data_root": str(parent_data),
            "wow_root": str(wow_root),
            "idx_count": len(idx_files),
            "data_archive_count": len(data_archives),
            "db2_count": 0,
            "builds": builds,
            "detected_cache_dirs": detected_caches,
            "detected_questie_dirs": detected_questies,
            **cache_info,
            **questie_info,
        }

    # 3. Check if user selected parent Data folder (containing data/*.idx) or WoW root (containing Data/data)
    candidate_data_sub = src / "data"
    candidate_wow_data_sub = src / "Data" / "data"
    target_sub: Optional[Path] = None
    if candidate_data_sub.is_dir() and (list(candidate_data_sub.glob("*.idx")) or (src / "config").is_dir()):
        target_sub = candidate_data_sub
    elif candidate_wow_data_sub.is_dir():
        target_sub = candidate_wow_data_sub

    if target_sub is not None:
        idx_sub = list(target_sub.glob("*.idx"))
        archives_sub = [f for f in target_sub.iterdir() if f.is_file() and f.name.startswith("data.")]
        data_root = target_sub.parent
        wow_root = data_root.parent
        builds = parse_build_info(wow_root / ".build.info")
        detected_caches = discover_cache_wdb_dirs(wow_root)
        detected_questies = discover_questiedb_dirs(wow_root)
        return {
            "valid": True,
            "mode": "casc_data_root",
            "badge": "已识别 WoW Data 目录（自动定位 Data/data 分块）",
            "detail": f"索引 {len(idx_sub)} 个 · 分块 {len(archives_sub)} 个 · 分支 {len(builds)} 个",
            "resolved_source": str(target_sub),
            "data_root": str(data_root),
            "wow_root": str(wow_root),
            "idx_count": len(idx_sub),
            "data_archive_count": len(archives_sub),
            "db2_count": 0,
            "builds": builds,
            "detected_cache_dirs": detected_caches,
            "detected_questie_dirs": detected_questies,
            **cache_info,
            **questie_info,
        }

    return {
        "valid": False,
        "mode": "unknown",
        "badge": "未检测到 CASC 分块或 .db2 文件",
        "detail": f"目录 {src} 不包含 *.idx / data.* 或 *.db2（导出时将启用内置 Schema 样例兜底或请重新选择）",
        "resolved_source": str(src),
        "data_root": None,
        "wow_root": None,
        "idx_count": 0,
        "data_archive_count": 0,
        "db2_count": 0,
        "builds": [],
        "detected_cache_dirs": [],
        "detected_questie_dirs": [],
        **cache_info,
        **questie_info,
    }
