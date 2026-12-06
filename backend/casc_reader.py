"""Pure Python 3 Blizzard CASC storage reader (index, BLTE, encoding, root MFST, DB2 extraction)."""

from __future__ import annotations

import bisect
import struct
import zlib
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .detector import parse_build_info
from .schema import DB2_FILE_DATA_IDS


# Locale flags in Blizzard CASC root blocks
LOCALE_ALL = 0xFFFFFFFF
LOCALE_ENUS = 0x02
LOCALE_ZHCN = 0x40
LOCALE_ZHTW = 0x100
LOCALE_PREFERENCE = (LOCALE_ZHCN, LOCALE_ENUS, LOCALE_ZHTW, LOCALE_ALL)


class CASCError(Exception):
    """Raised when CASC structures cannot be parsed."""


def decompress_blte(raw: bytes) -> bytes:
    """Decode a Blizzard BLTE container (N=raw, Z=zlib, F=recursive frame)."""
    if len(raw) < 8 or raw[:4] != b"BLTE":
        return raw

    header_size = struct.unpack_from(">I", raw, 4)[0]
    if header_size == 0:
        return _decode_blte_chunk(raw[8:])

    if header_size > len(raw) or header_size < 12:
        raise CASCError(f"Invalid BLTE header_size={header_size}")

    flags = raw[8]
    chunk_count = (raw[9] << 16) | (raw[10] << 8) | raw[11]
    if flags != 0x0F or chunk_count == 0:
        raise CASCError(f"Unsupported BLTE flags=0x{flags:02x} chunks={chunk_count}")

    chunk_infos: List[Tuple[int, int]] = []
    pos = 12
    for _ in range(chunk_count):
        comp_size, decomp_size = struct.unpack_from(">II", raw, pos)
        pos += 24  # comp_size(4) + decomp_size(4) + md5(16)
        chunk_infos.append((comp_size, decomp_size))

    data_pos = header_size
    out = bytearray()
    for comp_size, decomp_size in chunk_infos:
        chunk = raw[data_pos : data_pos + comp_size]
        data_pos += comp_size
        out.extend(_decode_blte_chunk(chunk, expected_decomp_size=decomp_size))
    return bytes(out)


def _decode_blte_chunk(chunk: bytes, expected_decomp_size: int = 0) -> bytes:
    if not chunk:
        return b""
    mode = chunk[0]
    payload = chunk[1:]
    if mode == ord("N"):
        return payload
    if mode == ord("Z"):
        return zlib.decompress(payload)
    if mode == ord("F"):
        return decompress_blte(payload)
    if mode == ord("E"):
        # Standard Blizzard CASC behavior: zero-fill encrypted TACT chunks so
        # unencrypted WDC sections (tact_key_hash == 0) in the same file remain readable.
        if expected_decomp_size > 0:
            return b"\x00" * expected_decomp_size
        raise CASCError("BLTE single chunk is encrypted (TACT key required)")
    raise CASCError(f"Unsupported BLTE chunk mode: 0x{mode:02x}")


class CASCStorage:
    """Read-only CASC storage reader rooted at WoW's Data directory."""

    def __init__(
        self,
        data_root: Path,
        wow_root: Optional[Path] = None,
        product: str = "",
        logger: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.data_root = data_root
        self.data_dir = data_root / "data"
        self.config_dir = data_root / "config"
        self.wow_root = wow_root or data_root.parent
        self.product = product
        self.logger = logger

        self.active_build: Optional[Dict[str, object]] = None
        self.build_config: Dict[str, List[str]] = {}
        # 9-byte ekey prefix -> (archive_idx, offset, encoded_size)
        self.local_index: Dict[bytes, Tuple[int, int, int]] = {}
        # Encoding CKey->EKey lookup pages
        self._enc_ckey_pages: List[bytes] = []
        self._enc_ckey_first_keys: List[bytes] = []
        self._enc_key_size: int = 16
        self._enc_ekey_size: int = 16
        # Root mapping: file_data_id -> list of (locale_flags, ckey)
        self.root_fid_map: Dict[int, List[Tuple[int, bytes]]] = {}

    def _log(self, level: str, msg: str) -> None:
        if self.logger:
            self.logger(level, msg)

    def open(self) -> None:
        """Load build config, local .idx tables, encoding table, and root manifest."""
        self._load_build_config()
        self._load_local_indices()
        self._load_encoding()
        self._load_root()

    def _load_build_config(self) -> None:
        builds = parse_build_info(self.wow_root / ".build.info")
        if not builds:
            raise CASCError(f"未找到或无法解析 .build.info: {self.wow_root / '.build.info'}")

        chosen = None
        if self.product:
            for b in builds:
                if b["product"] == self.product:
                    chosen = b
                    break
        if chosen is None:
            for b in builds:
                if b["active"]:
                    chosen = b
                    break
        if chosen is None:
            chosen = builds[0]

        self.active_build = chosen
        build_key = str(chosen["build_key"])
        if len(build_key) < 4:
            raise CASCError(f"无效的 Build Key: {build_key}")

        cfg_path = self.config_dir / build_key[:2] / build_key[2:4] / build_key
        if not cfg_path.is_file():
            raise CASCError(f"未找到 Build 配置文件: {cfg_path}")

        cfg: Dict[str, List[str]] = {}
        for line in cfg_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().split()
        self.build_config = cfg
        self._log(
            "INFO",
            f"已加载 CASC 分支配置: {chosen['product']} (版本 {chosen['version']}, BuildKey={build_key[:12]}...)",
        )

    def _load_local_indices(self) -> None:
        if not self.data_dir.is_dir():
            raise CASCError(f"缺少 Data/data 目录: {self.data_dir}")

        # Each bucket 00..0f may have multiple versions; choose highest version filename
        bucket_latest: Dict[str, Path] = {}
        for idx_file in sorted(self.data_dir.glob("*.idx")):
            stem = idx_file.stem.lower()
            if len(stem) >= 2:
                bucket = stem[:2]
                if bucket not in bucket_latest or idx_file.name > bucket_latest[bucket].name:
                    bucket_latest[bucket] = idx_file

        if not bucket_latest:
            raise CASCError(f"在 {self.data_dir} 中未发现 *.idx 索引文件")

        total_entries = 0
        for _bucket, idx_path in sorted(bucket_latest.items()):
            raw = idx_path.read_bytes()
            if len(raw) < 40:
                continue
            hdr_size, _hdr_hash = struct.unpack_from("<II", raw, 0)
            ver, _bkt, _extra, size_len, off_len, key_len, off_bits = struct.unpack_from(
                "<HBBBBBB", raw, 8
            )
            if ver != 7:
                continue
            # Entries block starts at aligned offset after header (hdr_size + 8, padded to 16)
            entries_hdr_off = ((8 + hdr_size + 15) // 16) * 16
            if entries_hdr_off + 8 > len(raw):
                continue
            entries_size, _entries_hash = struct.unpack_from("<II", raw, entries_hdr_off)
            pos = entries_hdr_off + 8
            end = min(len(raw), pos + entries_size)
            entry_len = key_len + off_len + size_len
            off_mask = (1 << off_bits) - 1

            while pos + entry_len <= end:
                ekey = raw[pos : pos + key_len]
                # Big-endian 5-byte packed archive+offset
                packed_off = int.from_bytes(raw[pos + key_len : pos + key_len + off_len], "big")
                enc_size = int.from_bytes(
                    raw[pos + key_len + off_len : pos + entry_len], "little"
                )
                archive_idx = packed_off >> off_bits
                archive_off = packed_off & off_mask
                if ekey not in self.local_index:
                    self.local_index[ekey] = (archive_idx, archive_off, enc_size)
                    total_entries += 1
                pos += entry_len

        self._log(
            "INFO",
            f"已载入 {len(bucket_latest)} 个 CASC .idx 桶索引，共 {total_entries:,} 条本地存储记录",
        )

    def read_by_ekey(self, ekey: bytes) -> Optional[bytes]:
        """Read and BLTE-decompress a file from Data/data/data.XXX by its EKey."""
        entry = self.local_index.get(ekey[:9])
        if entry is None:
            return None
        archive_idx, archive_off, enc_size = entry
        archive_path = self.data_dir / f"data.{archive_idx:03d}"
        if not archive_path.is_file():
            return None

        # Each data.XXX record has a 30-byte local header before the BLTE payload
        with archive_path.open("rb") as f:
            f.seek(archive_off)
            local_hdr = f.read(30)
            if len(local_hdr) < 30:
                return None
            payload_len = max(0, enc_size - 30)
            blte_raw = f.read(payload_len)
        return decompress_blte(blte_raw)

    def _load_encoding(self) -> None:
        enc_vals = self.build_config.get("encoding", [])
        if len(enc_vals) < 2:
            raise CASCError("Build 配置中缺少 encoding EKey")
        enc_ekey = bytes.fromhex(enc_vals[1])
        data = self.read_by_ekey(enc_ekey)
        if not data or data[:2] != b"EN":
            raise CASCError("无法读取或解压 CASC encoding 表")

        ver, ckey_len, ekey_len, ckey_page_kb, _ekey_page_kb, ckey_page_cnt, _ekey_page_cnt, _unk, espec_size = (
            struct.unpack_from(">BBBHHIIBI", data, 2)
        )
        if ver != 1:
            raise CASCError(f"不支持的 encoding 版本: {ver}")

        self._enc_key_size = ckey_len
        self._enc_ekey_size = ekey_len
        page_size = ckey_page_kb * 1024

        idx_start = 22 + espec_size
        index_entry_size = ckey_len + 16  # first_ckey + md5(16)
        first_keys: List[bytes] = []
        pos = idx_start
        for _ in range(ckey_page_cnt):
            first_keys.append(data[pos : pos + ckey_len])
            pos += index_entry_size

        pages_start = idx_start + ckey_page_cnt * index_entry_size
        pages: List[bytes] = []
        for i in range(ckey_page_cnt):
            p_off = pages_start + i * page_size
            pages.append(data[p_off : p_off + page_size])

        self._enc_ckey_first_keys = first_keys
        self._enc_ckey_pages = pages
        self._log("INFO", f"已解析 CASC encoding 表（{ckey_page_cnt:,} 个 CKey 索引页）")

    def find_ekey_for_ckey(self, ckey: bytes) -> Optional[bytes]:
        """Binary-search encoding pages to map ContentKey -> EncodingKey."""
        if not self._enc_ckey_first_keys:
            return None
        page_idx = bisect.bisect_right(self._enc_ckey_first_keys, ckey) - 1
        if page_idx < 0:
            return None
        page = self._enc_ckey_pages[page_idx]
        pos = 0
        limit = len(page)
        ckey_len = self._enc_key_size
        ekey_len = self._enc_ekey_size

        while pos + 6 <= limit:
            key_count = page[pos]
            if key_count == 0:
                break
            pos += 6  # key_count(1) + file_size(5, big-endian)
            if pos + ckey_len + key_count * ekey_len > limit:
                break
            entry_ckey = page[pos : pos + ckey_len]
            pos += ckey_len
            if entry_ckey == ckey:
                return page[pos : pos + ekey_len]
            if entry_ckey > ckey:
                return None
            pos += key_count * ekey_len
        return None

    def read_by_ckey(self, ckey: bytes) -> Optional[bytes]:
        ekey = self.find_ekey_for_ckey(ckey)
        if ekey is None:
            return None
        return self.read_by_ekey(ekey)

    def _load_root(self) -> None:
        root_vals = self.build_config.get("root", [])
        if not root_vals:
            raise CASCError("Build 配置中缺少 root CKey")
        root_ckey = bytes.fromhex(root_vals[0])
        data = self.read_by_ckey(root_ckey)
        if not data:
            raise CASCError("无法读取或解压 CASC root 清单")

        target_fids = set(DB2_FILE_DATA_IDS.values())
        pos = 0
        total_len = len(data)
        version = 1

        if data[:4] in (b"TSFM", b"MFST"):
            # Modern WoW TSFM/MFST root header (v1/v2/v3)
            hdr_or_total, v_or_named = struct.unpack_from("<II", data, 4)
            if hdr_or_total in (24, 28, 32) and v_or_named <= 4:
                # v2+ extended header: magic(4), headerSize(4), version(4), totalFiles(4), namedFiles(4), padding(4)
                pos = hdr_or_total
                version = v_or_named
            else:
                # Classic MFST header: magic(4), totalFiles(4), namedFiles(4)
                pos = 12
                version = 1

        matched_entries = 0
        blocks_parsed = 0

        while pos + 12 <= total_len:
            if version >= 2:
                if pos + 17 > total_len:
                    break
                num_records, locale_flags, c1, c2, c3 = struct.unpack_from("<IIIIB", data, pos)
                content_flags = c1 | c2 | (c3 << 17)
                pos += 17
            else:
                num_records, content_flags, locale_flags = struct.unpack_from("<III", data, pos)
                pos += 12

            if num_records == 0 or num_records > 2_000_000:
                break

            has_name_hash = (content_flags & 0x10000000) == 0
            deltas_bytes = num_records * 4
            ckeys_bytes = num_records * 16
            hashes_bytes = (num_records * 8) if has_name_hash else 0
            block_bytes = deltas_bytes + ckeys_bytes + hashes_bytes
            if pos + block_bytes > total_len:
                break

            # Decode FileDataIDs (stored as delta - 1)
            deltas = struct.unpack_from(f"<{num_records}i", data, pos)
            ckeys_off = pos + deltas_bytes

            fid = -1
            for i, d in enumerate(deltas):
                fid += 1 + d
                if fid in target_fids:
                    ck_start = ckeys_off + i * 16
                    ck = data[ck_start : ck_start + 16]
                    self.root_fid_map.setdefault(fid, []).append((locale_flags, ck))
                    matched_entries += 1

            pos += block_bytes
            blocks_parsed += 1

        self._log(
            "INFO",
            f"已解析 CASC root 清单（v{version}, {blocks_parsed} 块），定位到 {len(self.root_fid_map)}/{len(target_fids)} 张核心 DB2 文件索引",
        )

    def extract_db2_by_fid(self, file_data_id: int) -> Optional[bytes]:
        """Extract a .db2 file by its WoW FileDataID, preferring zhCN then enUS."""
        candidates = self.root_fid_map.get(file_data_id)
        if not candidates:
            return None

        # Order candidates by preferred locale
        ordered: List[bytes] = []
        seen: set = set()
        for pref in LOCALE_PREFERENCE:
            for loc_flags, ck in candidates:
                if ck in seen:
                    continue
                if pref == LOCALE_ALL or (loc_flags & pref):
                    ordered.append(ck)
                    seen.add(ck)
        for _loc_flags, ck in candidates:
            if ck not in seen:
                ordered.append(ck)
                seen.add(ck)

        for ck in ordered:
            try:
                raw = self.read_by_ckey(ck)
                if raw and raw[:3] in (b"WDC", b"WDB"):
                    return raw
            except CASCError:
                continue
        return None
