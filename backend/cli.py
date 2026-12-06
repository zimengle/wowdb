#!/usr/bin/env python3
"""WoW DataForge Python CLI entry point (invoked by Electron IPC or standalone CLI)."""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

# Ensure project root is importable even when executed as `python3 backend/cli.py`
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from backend.detector import detect_source_directory
from backend.pipeline import run_export_pipeline
from backend.schema import ALL_SECTIONS


def _default_output_dir() -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return str(_PROJECT_ROOT / "exports" / f"wow_export_{stamp}")


def open_folder_cross_platform(target_path: str) -> None:
    """Open output folder in native macOS Finder, Windows Explorer, or Linux file manager."""
    resolved = Path(target_path).expanduser().resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    sys_name = platform.system()
    if sys_name == "Darwin":
        subprocess.Popen(["open", str(resolved)])
    elif sys_name == "Windows":
        os.startfile(str(resolved))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(resolved)])


def _cmd_detect(args: argparse.Namespace) -> int:
    if args.config_stdin:
        payload: Dict[str, Any] = json.loads(sys.stdin.read() or "{}")
        source_path = str(payload.get("source_path", ""))
        cache_path = str(payload.get("cache_path", ""))
        questie_path = str(payload.get("questie_path", ""))
    else:
        source_path = args.source or ""
        cache_path = args.cache or ""
        questie_path = args.questie or ""

    res = detect_source_directory(source_path, cache_path, questie_path)
    print(json.dumps(res, ensure_ascii=False))
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    if args.config_stdin:
        cfg: Dict[str, Any] = json.loads(sys.stdin.read() or "{}")
        source_path = str(cfg.get("source_path", ""))
        cache_path = str(cfg.get("cache_path", ""))
        questie_path = str(cfg.get("questie_path", ""))
        output_dir = str(cfg.get("output_dir") or _default_output_dir())
        sections = cfg.get("sections") or list(ALL_SECTIONS)
        formats = cfg.get("formats") or ["sqlite", "json", "csv"]
        keep_raw_db2 = bool(cfg.get("keep_raw_db2", False))
        create_indexes = bool(cfg.get("create_indexes", True))
        sample_mode = bool(cfg.get("sample_mode", False))
        product = str(cfg.get("product", ""))
    else:
        source_path = args.source or ""
        cache_path = args.cache or ""
        questie_path = args.questie or ""
        output_dir = args.output or _default_output_dir()
        sections = [s.strip() for s in args.sections.split(",") if s.strip()] if args.sections else list(ALL_SECTIONS)
        formats = [f.strip() for f in args.formats.split(",") if f.strip()] if args.formats else ["sqlite", "json", "csv"]
        keep_raw_db2 = bool(args.keep_raw_db2)
        create_indexes = not bool(args.no_indexes)
        sample_mode = bool(args.sample)
        product = args.product or ""

    def emit_ndjson(event: Dict[str, Any]) -> None:
        sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    run_export_pipeline(
        source_path=source_path,
        output_dir=output_dir,
        sections=sections,
        formats=formats,
        cache_path=cache_path,
        questie_path=questie_path,
        keep_raw_db2=keep_raw_db2,
        create_indexes=create_indexes,
        sample_mode=sample_mode,
        product=product,
        emit=emit_ndjson,
    )
    return 0


def _cmd_open_folder(args: argparse.Namespace) -> int:
    open_folder_cross_platform(args.path)
    print(json.dumps({"ok": True, "path": str(Path(args.path).expanduser().resolve())}, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="WoW DataForge local extraction backend CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_det = sub.add_parser("detect", help="Detect WoW Data/data, DB2, and Cache/WDB directories")
    p_det.add_argument("--source", default="", help="Primary WoW Data/data or .db2 directory")
    p_det.add_argument("--cache", default="", help="Optional Cache/WDB directory")
    p_det.add_argument("--questie", default="", help="Optional QuestieDB AddOn directory")
    p_det.add_argument("--config-stdin", action="store_true", help="Read JSON config from stdin")
    p_det.set_defaults(func=_cmd_detect)

    p_exp = sub.add_parser("export", help="Run full 8-section extraction and export pipeline")
    p_exp.add_argument("--source", default="", help="Primary WoW Data/data or .db2 directory")
    p_exp.add_argument("--cache", default="", help="Optional Cache/WDB directory")
    p_exp.add_argument("--questie", default="", help="Optional QuestieDB AddOn directory")
    p_exp.add_argument("--output", default="", help="Output directory path")
    p_exp.add_argument("--sections", default="", help="Comma-separated section keys")
    p_exp.add_argument("--formats", default="sqlite,json,csv", help="Comma-separated formats")
    p_exp.add_argument("--product", default="", help="Preferred WoW product from .build.info")
    p_exp.add_argument("--keep-raw-db2", action="store_true", help="Preserve extracted raw .db2 files")
    p_exp.add_argument("--no-indexes", action="store_true", help="Skip creating SQLite query indexes")
    p_exp.add_argument("--sample", action="store_true", help="Export built-in 8-section schema sample package")
    p_exp.add_argument("--config-stdin", action="store_true", help="Read JSON config from stdin")
    p_exp.set_defaults(func=_cmd_export)

    p_open = sub.add_parser("open-folder", help="Open target folder in native OS file explorer")
    p_open.add_argument("path", help="Directory path to open")
    p_open.set_defaults(func=_cmd_open_folder)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
