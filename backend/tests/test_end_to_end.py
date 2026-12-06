"""Comprehensive unit & end-to-end tests for WoW DataForge (PRD Section 5 verification)."""

from __future__ import annotations

import csv
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.detector import detect_source_directory
from backend.pipeline import run_export_pipeline
from backend.schema import ALL_SECTIONS, TABLE_COLUMNS
from backend.wdb_parser import merge_records_by_pk


DEFAULT_LOCAL_WOW_DATA = Path("/Applications/World of Warcraft/Data/data")
DEFAULT_LOCAL_WDB_CACHE = Path("/Applications/World of Warcraft/_classic_titan_/Cache/WDB/zhCN")
DEFAULT_LOCAL_WOWF_CACHE = Path("/Applications/World of Warcraft/_forever_/Cache/WDB/zhCN")
DEFAULT_LOCAL_WOWF_QUESTIEDB = Path("/Applications/World of Warcraft/_forever_/Interface/AddOns/QuestieDB")


class TestWoWDataForge(unittest.TestCase):
    def test_detector_handles_spaces_and_windows_paths(self) -> None:
        # Windows-style non-existent path should fail cleanly without raising
        win_res = detect_source_directory(r"C:\Program Files (x86)\World of Warcraft\Data\data")
        self.assertFalse(win_res["valid"])
        self.assertEqual(win_res["mode"], "not_found")

        # Default macOS self-test path with spaces
        if DEFAULT_LOCAL_WOW_DATA.is_dir():
            mac_res = detect_source_directory(str(DEFAULT_LOCAL_WOW_DATA))
            self.assertTrue(mac_res["valid"])
            self.assertEqual(mac_res["mode"], "casc_data_sub")
            self.assertGreater(mac_res["idx_count"], 0)
            self.assertGreater(mac_res["data_archive_count"], 0)
            self.assertIn("Data/data", mac_res["badge"])

    def test_wdb_merge_preserves_and_enriches_records(self) -> None:
        base = [
            {"creature_id": 100, "name": "BaseNPC", "subname": "", "source": "db2:Creature"},
        ]
        overlay = [
            {"creature_id": 100, "name": "BaseNPC", "subname": "拍卖师", "source": "wdb:creaturecache.wdb"},
            {"creature_id": 200, "name": "CachedOnlyNPC", "subname": "卫兵", "source": "wdb:creaturecache.wdb"},
        ]
        merged = merge_records_by_pk(base, overlay, "creature_id")
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["subname"], "拍卖师")
        self.assertIn("wdb:creaturecache.wdb", merged[0]["source"])
        self.assertEqual(merged[1]["creature_id"], 200)

    def test_sample_mode_export_all_formats_and_arbitrage_query(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "sample export with spaces"
            events = []
            res = run_export_pipeline(
                source_path=str(DEFAULT_LOCAL_WOW_DATA),
                output_dir=str(out_dir),
                sections=list(ALL_SECTIONS),
                formats=["sqlite", "json", "csv"],
                create_indexes=True,
                sample_mode=True,
                emit=events.append,
            )
            self.assertEqual(res["type"], "complete")
            self._verify_export_artifacts(out_dir, check_arbitrage=True)

    def test_live_wow_data_and_wdb_export(self) -> None:
        if not DEFAULT_LOCAL_WOW_DATA.is_dir():
            self.skipTest("Local /Applications/World of Warcraft/Data/data not present on this host")

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "live_wow_export"
            cache_str = str(DEFAULT_LOCAL_WDB_CACHE) if DEFAULT_LOCAL_WDB_CACHE.is_dir() else ""
            res = run_export_pipeline(
                source_path=str(DEFAULT_LOCAL_WOW_DATA),
                cache_path=cache_str,
                output_dir=str(out_dir),
                sections=list(ALL_SECTIONS),
                formats=["sqlite", "json", "csv"],
                keep_raw_db2=True,
                create_indexes=True,
                sample_mode=False,
            )
            self.assertEqual(res["type"], "complete")
            self._verify_export_artifacts(out_dir, check_arbitrage=True, require_reagents=False)

            # Verify full live CASC WDC5 extraction counts
            self.assertGreater(res["counts"]["items"], 30000)
            self.assertGreater(res["counts"]["item_sets"], 400)
            self.assertGreater(res["counts"]["spells"], 20000)
            self.assertGreater(res["counts"]["areas"], 1000)
            self.assertGreater(res["counts"]["factions"], 200)
            raw_db2_dir = out_dir / "raw_db2"
            self.assertTrue((raw_db2_dir / "ItemSparse.db2").is_file())
            self.assertTrue((raw_db2_dir / "Item.db2").is_file())
            self.assertTrue((raw_db2_dir / "ItemSet.db2").is_file())
            self.assertTrue((raw_db2_dir / "SpellName.db2").is_file())
            self.assertTrue((raw_db2_dir / "SpellEffect.db2").is_file())
            self.assertTrue((raw_db2_dir / "AreaTable.db2").is_file())
            self.assertTrue((raw_db2_dir / "Faction.db2").is_file())

            if cache_str:
                self.assertGreater(res["counts"]["npcs"], 50)
                self.assertGreater(res["counts"]["game_objects"], 50)
                self.assertGreater(res["counts"]["quests"], 50)

    def test_live_wowf_with_questiedb_full_8_domains(self) -> None:
        if not (DEFAULT_LOCAL_WOW_DATA.is_dir() and DEFAULT_LOCAL_WOWF_QUESTIEDB.is_dir()):
            self.skipTest("Local wowf CASC or QuestieDB not present on this host")

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "wowf_full_questiedb"
            cache_str = str(DEFAULT_LOCAL_WOWF_CACHE) if DEFAULT_LOCAL_WOWF_CACHE.is_dir() else ""
            res = run_export_pipeline(
                source_path=str(DEFAULT_LOCAL_WOW_DATA),
                cache_path=cache_str,
                questie_path=str(DEFAULT_LOCAL_WOWF_QUESTIEDB),
                product="wowf",
                output_dir=str(out_dir),
                sections=list(ALL_SECTIONS),
                formats=["sqlite", "json", "csv"],
                create_indexes=True,
                sample_mode=False,
            )
            self.assertEqual(res["type"], "complete")
            self._verify_export_artifacts(out_dir, check_arbitrage=True, require_reagents=False)
            self.assertGreater(res["counts"]["items"], 15000)
            self.assertGreater(res["counts"]["item_sets"], 400)
            self.assertGreater(res["counts"]["npcs"], 10000)
            self.assertGreater(res["counts"]["game_objects"], 5000)
            self.assertGreater(res["counts"]["quests"], 5000)
            self.assertGreater(res["counts"]["areas"], 1000)
            self.assertGreater(res["counts"]["spells"], 25000)
            self.assertGreater(res["counts"]["factions"], 200)

    def _verify_export_artifacts(
        self,
        out_dir: Path,
        check_arbitrage: bool = False,
        require_reagents: bool = True,
    ) -> None:
        db_path = out_dir / "wow_full_database.db"
        manifest_path = out_dir / "export_manifest.json"
        self.assertTrue(db_path.is_file(), "wow_full_database.db missing")
        self.assertTrue(manifest_path.is_file(), "export_manifest.json missing")

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertTrue(manifest["sqlite_indexes_enabled"])
        self.assertGreater(manifest["sqlite_indexes_created"], 0)

        conn = sqlite3.connect(str(db_path))
        try:
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            for sec in ALL_SECTIONS:
                self.assertIn(sec, tables, f"SQLite table missing: {sec}")
                cols = [r[1] for r in conn.execute(f"PRAGMA table_info({sec})").fetchall()]
                self.assertEqual(cols, TABLE_COLUMNS[sec], f"Columns mismatch for {sec}")
                cnt = conn.execute(f"SELECT COUNT(*) FROM {sec}").fetchone()[0]
                self.assertGreater(cnt, 0, f"Table {sec} should not be empty")
                self.assertEqual(cnt, manifest["record_counts"][sec])

            indexes = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'"
                ).fetchall()
            ]
            self.assertGreaterEqual(len(indexes), 10)

            if check_arbitrage:
                # Verify crafting spells join cleanly to items + valid reagents_json
                rows = conn.execute(
                    """
                    SELECT s.spell_id, s.name, s.crafted_item_id, i.name, s.reagents_json
                    FROM spells s
                    JOIN items i ON s.crafted_item_id = i.item_id
                    WHERE s.crafted_item_id > 0
                    """
                ).fetchall()
                self.assertGreater(len(rows), 0, "Expected crafting recipes linked to items")
                for _sid, _sname, _cid, _iname, reagents_str in rows:
                    reagents = json.loads(reagents_str)
                    self.assertIsInstance(reagents, list)
                    if require_reagents:
                        self.assertGreater(len(reagents), 0)
                    for r in reagents:
                        self.assertIn("item_id", r)
                        self.assertIn("qty", r)
        finally:
            conn.close()

        # Verify all 8 JSON and UTF-8 BOM CSV files
        for sec in ALL_SECTIONS:
            json_path = out_dir / f"{sec}.json"
            csv_path = out_dir / f"{sec}.csv"
            self.assertTrue(json_path.is_file(), f"{sec}.json missing")
            self.assertTrue(csv_path.is_file(), f"{sec}.csv missing")

            parsed_json = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertIsInstance(parsed_json, list)
            self.assertGreater(len(parsed_json), 0)

            raw_csv = csv_path.read_bytes()
            self.assertTrue(raw_csv.startswith(b"\xef\xbb\xbf"), f"{sec}.csv must have UTF-8 BOM")
            with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                self.assertEqual(reader.fieldnames, TABLE_COLUMNS[sec])
                csv_rows = list(reader)
                self.assertEqual(len(csv_rows), len(parsed_json))


if __name__ == "__main__":
    unittest.main()
