"""Local WoW Infinite 1.60.1 CASC 3D Character & Equipment M2/Skin/Texture Engine.

Reads real .m2 character meshes, Stand-pose bone matrices, item .m2 attachments
(helms, shoulders, weapons, shields), geoset overrides, and component .blp2 armor
textures directly from the local WoW CASC installation (strictly read-only).
"""

from __future__ import annotations

import math
import struct
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from paths import BASE, ROOT
TEX_CACHE_DIR = BASE / 'data' / 'tex3d'

# Verified WoW Infinite 1.60.1 DB2 FileDataIDs
FID_ITEM_MOD_APPEARANCE = 982457     # ItemModifiedAppearance.db2
FID_ITEM_APPEARANCE = 982462         # ItemAppearance.db2
FID_ITEM_DISPLAY_INFO = 1266429      # ItemDisplayInfo.db2
FID_ITEM_DISPLAY_MAT_RES = 1280614   # ItemDisplayInfoMaterialRes.db2
FID_MODEL_FILE_DATA = 1337833        # ModelFileData.db2
FID_TEXTURE_FILE_DATA = 982459       # TextureFileData.db2 (zhCN localized)

# Classic 16 Playable Race x Gender M2 models + verified 512x512 skin & hair textures
# helmIdx matches WoW's alphabetical 22-entry race/gender ordering:
#   0:BeF 1:BeM 2:DrF 3:DrM 4:DwF 5:DwM 6:GnF 7:GnM 8:GoF 9:GoM
#  10:HuF 11:HuM 12:NiF 13:NiM 14:OrF 15:OrM 16:ScF 17:ScM 18:TaF 19:TaM 20:TrF 21:TrM
RACES: list[dict[str, Any]] = [
    dict(id='human_m',    name='人类男',   m2=119940, skin=120192, hair=119897, gender=0, helmIdx=11, hairSub=1, scale=1.0),
    dict(id='human_f',    name='人类女',   m2=119563, skin=119889, hair=119897, gender=1, helmIdx=10, hairSub=2, scale=1.0),
    dict(id='orc_m',      name='兽人男',   m2=121287, skin=121460, hair=121468, gender=0, helmIdx=15, hairSub=1, scale=1.0),
    dict(id='orc_f',      name='兽人女',   m2=121087, skin=121269, hair=121277, gender=1, helmIdx=14, hairSub=2, scale=1.0),
    dict(id='nightelf_f', name='暗夜精灵女', m2=120590, skin=120773, hair=120781, gender=1, helmIdx=12, hairSub=2, scale=0.95),
    dict(id='nightelf_m', name='暗夜精灵男', m2=120791, skin=120965, hair=120781, gender=0, helmIdx=13, hairSub=1, scale=0.92),
    dict(id='undead_m',   name='亡灵男',   m2=121768, skin=121896, hair=121468, gender=0, helmIdx=17, hairSub=1, scale=1.0),
    dict(id='undead_f',   name='亡灵女',   m2=121608, skin=121742, hair=121468, gender=1, helmIdx=16, hairSub=2, scale=1.0),
    dict(id='dwarf_m',    name='矮人男',   m2=117721, skin=118019, hair=118017, gender=0, helmIdx=5,  hairSub=1, scale=1.18),
    dict(id='dwarf_f',    name='矮人女',   m2=117437, skin=117703, hair=117714, gender=1, helmIdx=4,  hairSub=2, scale=1.18),
    dict(id='tauren_m',   name='牛头人男', m2=122055, skin=122267, hair=122266, gender=0, helmIdx=19, hairSub=1, scale=0.82),
    dict(id='tauren_f',   name='牛头人女', m2=121961, skin=122034, hair=122033, gender=1, helmIdx=18, hairSub=1, scale=0.86),
    dict(id='troll_m',    name='巨魔男',   m2=122560, skin=122655, hair=122660, gender=0, helmIdx=21, hairSub=1, scale=0.92),
    dict(id='troll_f',    name='巨魔女',   m2=122414, skin=122536, hair=122541, gender=1, helmIdx=20, hairSub=1, scale=0.95),
    dict(id='gnome_m',    name='侏儒男',   m2=118355, skin=118552, hair=118345, gender=0, helmIdx=7,  hairSub=1, scale=1.42),
    dict(id='gnome_f',    name='侏儒女',   m2=118135, skin=118335, hair=118345, gender=1, helmIdx=6,  hairSub=2, scale=1.42),
]
RACE_BY_ID = {r['id']: r for r in RACES}

DEFAULT_CLASS_RACE = {
    'WARRIOR': 'human_m',
    'PALADIN': 'human_m',
    'HUNTER': 'nightelf_f',
    'ROGUE': 'undead_m',
    'PRIEST': 'human_f',
    'SHAMAN': 'orc_m',
    'MAGE': 'human_f',
    'WARLOCK': 'undead_m',
    'DRUID': 'nightelf_f',
}

# Pure-Python BLP2 -> PNG decoder (duplicated cleanly so wow3d has zero circular import with server)
def blp2_rgba(raw: bytes) -> tuple[int, int, bytearray] | None:
    if not raw or len(raw) < 148 or raw[:4] != b'BLP2':
        return None
    _typ, comp, a_depth, a_type, _mips, w, h = struct.unpack_from('<IBBBBII', raw, 4)
    if not (0 < w <= 1024 and 0 < h <= 1024):
        return None
    mip_off = struct.unpack_from('<I', raw, 20)[0]
    if mip_off >= len(raw):
        return None
    rgba = bytearray(w * h * 4)

    def _rgb565(c: int) -> tuple[int, int, int]:
        return (((c >> 11) & 31) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31)

    if comp == 1:
        pal = raw[148:1172]
        n_px = w * h
        idx_end = mip_off + n_px
        if idx_end > len(raw):
            return None
        for i in range(n_px):
            pi = raw[mip_off + i] * 4
            if a_depth == 8 and idx_end + i < len(raw):
                a = raw[idx_end + i]
            elif a_depth == 4 and idx_end + (i >> 1) < len(raw):
                a = ((raw[idx_end + (i >> 1)] >> ((i & 1) * 4)) & 0xF) * 17
            elif a_depth == 1 and idx_end + (i >> 3) < len(raw):
                a = 255 if ((raw[idx_end + (i >> 3)] >> (i & 7)) & 1) else 0
            else:
                a = 255
            o = i * 4
            rgba[o] = pal[pi + 2]
            rgba[o + 1] = pal[pi + 1]
            rgba[o + 2] = pal[pi]
            rgba[o + 3] = a
    elif comp == 2:
        bx_cnt = (w + 3) // 4
        by_cnt = (h + 3) // 4
        blk_sz = 8 if a_type == 0 else 16
        pos = mip_off
        for by in range(by_cnt):
            for bx in range(bx_cnt):
                if pos + blk_sz > len(raw):
                    break
                alphas = None
                if a_type == 1:
                    a64 = struct.unpack_from('<Q', raw, pos)[0]
                    alphas = [((a64 >> (k * 4)) & 0xF) * 17 for k in range(16)]
                    c_off = pos + 8
                elif a_type == 7:
                    a0, a1 = raw[pos], raw[pos + 1]
                    abits = int.from_bytes(raw[pos + 2 : pos + 8], 'little')
                    if a0 > a1:
                        apal = (a0, a1, (6 * a0 + a1) // 7, (5 * a0 + 2 * a1) // 7, (4 * a0 + 3 * a1) // 7,
                                (3 * a0 + 4 * a1) // 7, (2 * a0 + 5 * a1) // 7, (a0 + 6 * a1) // 7)
                    else:
                        apal = (a0, a1, (4 * a0 + a1) // 5, (3 * a0 + 2 * a1) // 5,
                                (2 * a0 + 3 * a1) // 5, (a0 + 4 * a1) // 5, 0, 255)
                    alphas = [apal[(abits >> (k * 3)) & 7] for k in range(16)]
                    c_off = pos + 8
                else:
                    c_off = pos
                c0, c1, cbits = struct.unpack_from('<HHI', raw, c_off)
                r0, g0, b0 = _rgb565(c0)
                r1, g1, b1 = _rgb565(c1)
                if a_type != 0 or c0 > c1 or a_depth == 0:
                    cols = (
                        (r0, g0, b0, 255),
                        (r1, g1, b1, 255),
                        ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3, 255),
                        ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3, 255),
                    )
                else:
                    cols = (
                        (r0, g0, b0, 255),
                        (r1, g1, b1, 255),
                        ((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2, 255),
                        (0, 0, 0, 0),
                    )
                for py in range(4):
                    yy = by * 4 + py
                    if yy >= h:
                        continue
                    for px in range(4):
                        xx = bx * 4 + px
                        if xx >= w:
                            continue
                        k = py * 4 + px
                        r, g, b, a = cols[(cbits >> (k * 2)) & 3]
                        if alphas is not None:
                            a = alphas[k]
                        o = (yy * w + xx) * 4
                        rgba[o] = r
                        rgba[o + 1] = g
                        rgba[o + 2] = b
                        rgba[o + 3] = a
                pos += blk_sz
    elif comp == 3:
        n_px = w * h
        if mip_off + n_px * 4 > len(raw):
            return None
        for i in range(n_px):
            s = mip_off + i * 4
            o = i * 4
            rgba[o] = raw[s + 2]
            rgba[o + 1] = raw[s + 1]
            rgba[o + 2] = raw[s]
            rgba[o + 3] = raw[s + 3]
    else:
        return None

    return w, h, rgba


def blp2_to_png(raw: bytes) -> bytes | None:
    decoded = blp2_rgba(raw)
    return rgba_png(*decoded) if decoded else None


def rgba_png(w: int, h: int, rgba: bytearray) -> bytes:
    import zlib

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack('>I', len(payload)) + tag + payload + struct.pack('>I', zlib.crc32(tag + payload) & 0xFFFFFFFF)

    stride = w * 4
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        rows.extend(rgba[y * stride : (y + 1) * stride])
    ihdr = struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', ihdr) + _chunk(b'IDAT', zlib.compress(bytes(rows), 6)) + _chunk(b'IEND', b'')


# ---------- 4x4 Column-Major Matrix & Quaternion Math ----------
def _mat_identity() -> list[float]:
    return [1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            0.0, 0.0, 0.0, 1.0]


def _mat_mul(a: list[float], b: list[float]) -> list[float]:
    """Column-major 4x4 matrix multiply: out = a * b."""
    out = [0.0] * 16
    for c in range(4):
        b0, b1, b2, b3 = b[c * 4], b[c * 4 + 1], b[c * 4 + 2], b[c * 4 + 3]
        for r in range(4):
            out[c * 4 + r] = a[r] * b0 + a[4 + r] * b1 + a[8 + r] * b2 + a[12 + r] * b3
    return out


def _mat_trs_pivot(pivot: tuple[float, float, float],
                   trans: tuple[float, float, float],
                   quat: tuple[float, float, float, float],
                   scale: tuple[float, float, float]) -> list[float]:
    """Build M = T(pivot) * T(trans) * R(quat) * S(scale) * T(-pivot) in column-major order."""
    qx, qy, qz, qw = quat
    sx, sy, sz = scale
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz

    m00 = (1.0 - 2.0 * (yy + zz)) * sx
    m10 = (2.0 * (xy + wz)) * sx
    m20 = (2.0 * (xz - wy)) * sx

    m01 = (2.0 * (xy - wz)) * sy
    m11 = (1.0 - 2.0 * (xx + zz)) * sy
    m21 = (2.0 * (yz + wx)) * sy

    m02 = (2.0 * (xz + wy)) * sz
    m12 = (2.0 * (yz - wx)) * sz
    m22 = (1.0 - 2.0 * (xx + yy)) * sz

    px, py, pz = pivot
    tx = px + trans[0] - (m00 * px + m01 * py + m02 * pz)
    ty = py + trans[1] - (m10 * px + m11 * py + m12 * pz)
    tz = pz + trans[2] - (m20 * px + m21 * py + m22 * pz)

    return [m00, m10, m20, 0.0,
            m01, m11, m21, 0.0,
            m02, m12, m22, 0.0,
            tx,  ty,  tz,  1.0]


def _comp_quat(x: int, y: int, z: int, w: int) -> tuple[float, float, float, float]:
    fx = (x + 32768) / 32767.0 if x < 0 else (x - 32767) / 32767.0
    fy = (y + 32768) / 32767.0 if y < 0 else (y - 32767) / 32767.0
    fz = (z + 32768) / 32767.0 if z < 0 else (z - 32767) / 32767.0
    fw = (w + 32768) / 32767.0 if w < 0 else (w - 32767) / 32767.0
    ln = math.sqrt(fx * fx + fy * fy + fz * fz + fw * fw)
    return (fx / ln, fy / ln, fz / ln, fw / ln) if ln > 1e-6 else (0.0, 0.0, 0.0, 1.0)


def _parse_m2_chunks(raw: bytes) -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    p = 0
    n = len(raw)
    while p + 8 <= n:
        tag = raw[p : p + 4].decode('ascii', errors='replace')
        sz = struct.unpack_from('<I', raw, p + 4)[0]
        out[tag] = (p + 8, sz)
        p += 8 + sz
    return out


def _read_track_frame0(raw: bytes, md_off: int, track_off: int, seq_idx: int,
                       fmt: str, elem_sz: int, default: tuple) -> tuple:
    """Read frame 0 of an M2Track for seq_idx (falling back to global seq 0 or default)."""
    _interp, gseq, _nts, _ots, nval, oval = struct.unpack_from('<HhIIII', raw, track_off)
    if nval == 0:
        return default
    t_idx = 0 if gseq >= 0 else seq_idx
    if t_idx >= nval:
        t_idx = 0
    arr_off = md_off + oval + t_idx * 8
    if arr_off + 8 > len(raw):
        return default
    cnt, data_off = struct.unpack_from('<II', raw, arr_off)
    if cnt == 0:
        return default
    abs_off = md_off + data_off
    if abs_off + elem_sz > len(raw):
        return default
    return struct.unpack_from(fmt, raw, abs_off)


class Wow3DEngine:
    """Read-only CASC 3D character & equipment asset resolver."""

    def __init__(self):
        self._lock = threading.RLock()
        self._ready = False
        self._failed = False
        self._casc = None
        self._creatures = None
        self._fid_ckeys: dict[int, list[bytes]] = {}
        # Appearance tables
        self._item_to_did: dict[int, int] = {}
        self._did_info: dict[int, dict[str, Any]] = {}
        self._did_comp_mats: dict[int, list[tuple[int, int]]] = {}
        self._mres_to_fids: dict[int, list[int]] = {}
        self._matres_to_fids: dict[int, list[int]] = {}

    @property
    def available(self) -> bool:
        return (ROOT / 'Data').is_dir() and (BASE / 'vendor' / 'wowdb').is_dir()

    def ensure_ready(self) -> bool:
        if self._ready:
            return True
        if self._failed or not self.available:
            return False
        with self._lock:
            if self._ready:
                return True
            if self._failed:
                return False
            try:
                self._init_casc_and_tables()
                self._ready = True
                return True
            except Exception:
                self._failed = True
                return False

    def _init_casc_and_tables(self) -> None:
        wowdb_dir = BASE / 'vendor' / 'wowdb'
        if str(wowdb_dir) not in sys.path:
            sys.path.insert(0, str(wowdb_dir))
        from backend.casc_reader import CASCStorage
        from backend.db2_parser import parse_wdc_db2

        c = CASCStorage(ROOT / 'Data', ROOT, product='wowf', logger=lambda *a: None)
        c.open()
        self._casc = c

        # Index ALL CKey candidates per FileDataID from root manifest (takes ~0.25s)
        root_vals = c.build_config.get('root', [])
        data = c.read_by_ckey(bytes.fromhex(root_vals[0]))
        hdr_or_total, ver = struct.unpack_from('<II', data, 4)
        pos, version = (hdr_or_total, ver) if (hdr_or_total in (24, 28, 32) and ver <= 4) else (12, 1)
        fmap: dict[int, list[bytes]] = {}
        total_len = len(data)
        while pos + 12 <= total_len:
            if version >= 2:
                if pos + 17 > total_len:
                    break
                num, loc, c1, c2, c3 = struct.unpack_from('<IIIIB', data, pos)
                cf = c1 | c2 | (c3 << 17)
                pos += 17
            else:
                num, cf, loc = struct.unpack_from('<III', data, pos)
                pos += 12
            if num == 0 or num > 2_000_000:
                break
            has_hash = (cf & 0x10000000) == 0
            deltas_b = num * 4
            ckeys_b = num * 16
            blk_b = deltas_b + ckeys_b + (num * 8 if has_hash else 0)
            if pos + blk_b > total_len:
                break
            # Prefer zhCN (0x40) or All (0x173f6 / 0xFFFFFFFF) blocks
            if loc in (0x40, 0x173f6, 0xFFFFFFFF) or (loc & 0x40):
                deltas = struct.unpack_from(f'<{num}i', data, pos)
                ck_off = pos + deltas_b
                fid = -1
                for idx, d in enumerate(deltas):
                    fid += 1 + d
                    ck = data[ck_off + idx * 16 : ck_off + (idx + 1) * 16]
                    lst = fmap.get(fid)
                    if lst is None:
                        fmap[fid] = [ck]
                    elif ck not in lst:
                        lst.append(ck)
            pos += blk_b
        self._fid_ckeys = fmap

        # Parse the 6 appearance DB2 tables
        ima = parse_wdc_db2(self.read_fid(FID_ITEM_MOD_APPEARANCE))
        ia = parse_wdc_db2(self.read_fid(FID_ITEM_APPEARANCE))
        idi = parse_wdc_db2(self.read_fid(FID_ITEM_DISPLAY_INFO))
        idimr = parse_wdc_db2(self.read_fid(FID_ITEM_DISPLAY_MAT_RES))
        mfd = parse_wdc_db2(self.read_fid(FID_MODEL_FILE_DATA))
        tfd = parse_wdc_db2(self.read_fid(FID_TEXTURE_FILE_DATA))

        ia_to_did: dict[int, int] = {}
        for rid, f in ia.records:
            if len(f) > 1 and isinstance(f[1], int) and f[1] > 0:
                ia_to_did[rid] = f[1]

        # ItemID -> DisplayInfoID (prefer mod 0 default appearance)
        best_mod: dict[int, int] = {}
        for _rid, f in ima.records:
            if len(f) < 4:
                continue
            iid, mod_id, app_id = int(f[1]), int(f[2]), int(f[3])
            did = ia_to_did.get(app_id, 0)
            if did > 0 and (iid not in best_mod or mod_id < best_mod[iid]):
                best_mod[iid] = mod_id
                self._item_to_did[iid] = did

        for rid, f in idi.records:
            if len(f) < 16:
                continue
            mres = list(f[10]) if isinstance(f[10], list) else [0, 0]
            mmres = list(f[11]) if isinstance(f[11], list) else [0, 0]
            geo = list(f[13]) if isinstance(f[13], list) else [0, 0, 0, 0, 0, 0]
            hvis = list(f[15]) if isinstance(f[15], list) else [0, 0]
            self._did_info[rid] = dict(
                mres=[int(x) for x in mres[:2]],
                mmres=[int(x) for x in mmres[:2]],
                geo=[int(x) for x in geo[:6]],
                hvis=[int(x) for x in hvis[:2]],
            )

        for rid, f in idimr.records:
            did = idimr.relationships.get(rid)
            if did and len(f) >= 2:
                self._did_comp_mats.setdefault(did, []).append((int(f[0]), int(f[1])))

        for rid, f in mfd.records:
            mres = mfd.relationships.get(rid) or (int(f[4]) if len(f) > 4 else 0)
            fid = int(f[1]) if len(f) > 1 else rid
            if mres > 0 and fid > 0:
                self._mres_to_fids.setdefault(mres, []).append(fid)
        for k in self._mres_to_fids:
            self._mres_to_fids[k].sort()

        for rid, f in tfd.records:
            matres = tfd.relationships.get(rid) or (int(f[2]) if len(f) > 2 else 0)
            fid = int(f[0]) if f else rid
            usage = int(f[1]) if len(f) > 1 else 0
            if matres > 0 and fid > 0 and usage in (0, 1):
                self._matres_to_fids.setdefault(matres, []).append(fid)
        for k in self._matres_to_fids:
            self._matres_to_fids[k].sort()

    def read_fid(self, fid: int) -> bytes | None:
        if not fid or fid <= 0:
            return None
        for ck in self._fid_ckeys.get(fid, ()):
            try:
                raw = self._casc.read_by_ckey(ck)
                if raw:
                    return raw
            except Exception:
                continue
        return None

    def table(self, fid: int):
        """Optional client tables are independent from the gear catalogue."""
        from backend.db2_parser import parse_wdc_db2
        raw = self.read_fid(fid)
        return parse_wdc_db2(raw) if raw else None

    def npc_scene(self, npc_id: int) -> dict:
        from creatures import CreatureCatalog
        if not self.ensure_ready():
            return dict(available=False, reason='未找到本机游戏资源')
        with self._lock:
            if self._creatures is None:
                self._creatures = CreatureCatalog(self)
        return self._creatures.scene(npc_id)

    def ensure_tex_png(self, fid: int) -> Path | None:
        if not fid or fid <= 0:
            return None
        target = TEX_CACHE_DIR / f'{fid}.png'
        if target.is_file():
            return target
        if not self.ensure_ready():
            return None
        with self._lock:
            if target.is_file():
                return target
            raw = self.read_fid(fid)
            png = blp2_to_png(raw) if raw else None
            if not png:
                return None
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix('.tmp')
            tmp.write_bytes(png)
            tmp.replace(target)
            return target

    def _pick_tex_fid(self, matres_id: int, gender: int = 0) -> int:
        fids = self._matres_to_fids.get(matres_id) or []
        if not fids:
            return 0
        # For gendered armor components (2 files: Male/Female or Female/Male),
        # WoW stores alphabetical _F then _M or _M then _F; test readable FID
        pref = fids[1] if (len(fids) == 2 and gender == 0) else fids[0]
        if pref in self._fid_ckeys:
            return pref
        for f in fids:
            if f in self._fid_ckeys:
                return f
        return fids[0]

    def _pick_model_fid(self, mres_id: int, race: dict | None = None,
                        is_helm: bool = False, side: int = -1) -> int:
        fids = self._mres_to_fids.get(mres_id) or []
        if not fids:
            return 0
        if len(fids) == 1:
            return fids[0]
        if side in (0, 1) and len(fids) >= 2:
            # Shoulders: alphabetical LShoulder (0, +Y) then RShoulder (1, -Y)
            classic = [f for f in fids if f < 300000] or fids
            if len(classic) >= 2:
                return classic[side]
        if is_helm and race:
            # Classic 22-entry alphabetical helm block (140493..140514 etc.)
            # Filter to primary Classic block (first contiguous cluster of >=16 FIDs)
            classic = [f for f in fids if f < 300000]
            if len(classic) >= 22:
                idx = min(race['helmIdx'], len(classic) - 1)
                return classic[idx]
            if len(classic) >= 16:
                # 16-entry classic 8-race block: DwF,DwM,GnF,GnM,HuF,HuM,NiF,NiM,OrF,OrM,ScF,ScM,TaF,TaM,TrF,TrM
                m16 = {4:0, 5:1, 6:2, 7:3, 10:4, 11:5, 12:6, 13:7, 14:8, 15:9, 16:10, 17:11, 18:12, 19:13, 20:14, 21:15}
                idx = m16.get(race['helmIdx'], 5)
                return classic[min(idx, len(classic) - 1)]
        for f in fids:
            if f in self._fid_ckeys:
                return f
        return fids[0]

    def _parse_m2_mesh(self, fid: int, pose_stand: bool = False) -> dict[str, Any] | None:
        raw = self.read_fid(fid)
        if not raw or raw[:4] != b'MD21':
            return None
        chunks = _parse_m2_chunks(raw)
        if 'MD21' not in chunks or 'SFID' not in chunks:
            return None
        md_off, _ = chunks['MD21']
        sf_off, sf_sz = chunks['SFID']
        if sf_sz < 4:
            return None
        skin_fid = struct.unpack_from('<I', raw, sf_off)[0]
        skin = self.read_fid(skin_fid)
        if not skin or skin[:4] != b'SKIN':
            return None

        txids: list[int] = []
        if 'TXID' in chunks:
            tx_off, tx_sz = chunks['TXID']
            txids = list(struct.unpack_from(f'<{tx_sz // 4}I', raw, tx_off))

        # Textures & texture lookup table
        n_tex, o_tex = struct.unpack_from('<II', raw, md_off + 80)
        tex_types: list[int] = []
        for i in range(n_tex):
            tt = struct.unpack_from('<I', raw, md_off + o_tex + i * 16)[0]
            tex_types.append(tt)

        n_tlk, o_tlk = struct.unpack_from('<II', raw, md_off + 128)
        tex_lookup = (
            list(struct.unpack_from(f'<{n_tlk}H', raw, md_off + o_tlk))
            if (n_tlk and md_off + o_tlk + n_tlk * 2 <= len(raw)) else []
        )

        # Vertices (48B each)
        n_verts, o_verts = struct.unpack_from('<II', raw, md_off + 60)

        # Evaluate bone matrices at Stand frame 0 if requested
        bone_mats: list[list[float]] | None = None
        attachments: dict[int, list[float]] = {}
        if pose_stand:
            # Some races (notably the Forsaken) keep pose data in a separate
            # .skel. Array offsets are relative to their respective chunks.
            rig = raw
            seq_base = bone_base = att_base = md_off
            seq_header, bone_header, att_header = md_off + 28, md_off + 44, md_off + 240
            if 'SKID' in chunks:
                skeleton = self.read_fid(struct.unpack_from('<I', raw, chunks['SKID'][0])[0])
                parts = _parse_m2_chunks(skeleton) if skeleton else {}
                if all(tag in parts for tag in ('SKS1', 'SKB1', 'SKA1')):
                    rig = skeleton
                    seq_base, bone_base, att_base = (parts[tag][0] for tag in ('SKS1', 'SKB1', 'SKA1'))
                    seq_header, bone_header, att_header = seq_base + 8, bone_base, att_base
            n_seq, o_seq = struct.unpack_from('<II', rig, seq_header)
            stand_seq = 0
            for i in range(n_seq):
                aid, var = struct.unpack_from('<HH', rig, seq_base + o_seq + i * 64)
                if aid == 0 and var == 0:
                    stand_seq = i
                    break
            n_bones, o_bones = struct.unpack_from('<II', rig, bone_header)
            parents: list[int] = []
            locals_m: list[list[float]] = []
            for bi in range(n_bones):
                bo = bone_base + o_bones + bi * 88
                parent = struct.unpack_from('<h', rig, bo + 8)[0]
                parents.append(parent)
                tr = _read_track_frame0(rig, bone_base, bo + 16, stand_seq, '<3f', 12, (0.0, 0.0, 0.0))
                rq = _read_track_frame0(rig, bone_base, bo + 36, stand_seq, '<4h', 8, (32767, 32767, 32767, -1))
                sc = _read_track_frame0(rig, bone_base, bo + 56, stand_seq, '<3f', 12, (1.0, 1.0, 1.0))
                piv = struct.unpack_from('<3f', rig, bo + 76)
                quat = _comp_quat(*rq)
                locals_m.append(_mat_trs_pivot(piv, tr, quat, sc))

            bone_mats = [None] * n_bones  # type: ignore
            def resolve_bone(bi: int) -> list[float]:
                if bone_mats[bi] is not None:
                    return bone_mats[bi]
                p = parents[bi]
                if 0 <= p < n_bones and p != bi:
                    m = _mat_mul(resolve_bone(p), locals_m[bi])
                else:
                    m = locals_m[bi]
                bone_mats[bi] = m
                return m
            for bi in range(n_bones):
                resolve_bone(bi)

            # Resolve attachment 4x4 world matrices
            n_att, o_att = struct.unpack_from('<II', rig, att_header)
            for i in range(n_att):
                aid, bidx, _u, ax, ay, az = struct.unpack_from('<IHH3f', rig, att_base + o_att + i * 40)
                if aid in (0, 1, 2, 5, 6, 11) and 0 <= bidx < n_bones:
                    bm = bone_mats[bidx]
                    tmat = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, ax, ay, az, 1.0]
                    attachments[aid] = [round(v, 5) for v in _mat_mul(bm, tmat)]

        # Parse SKIN
        _mg, s_nv, s_ov, s_nt, s_ot, _nb, _ob, s_ns, s_os, s_nba, s_oba = struct.unpack_from('<4s10I', skin, 0)
        v_lut = struct.unpack_from(f'<{s_nv}H', skin, s_ov)
        tris_all = struct.unpack_from(f'<{s_nt}H', skin, s_ot)

        # Map submesh index -> texture type & hardcoded txid via M2Batch
        sub_tex: dict[int, tuple[int, int]] = {}
        for bi in range(s_nba):
            b_off = s_oba + bi * 24
            _fl, _pr, _sh, sub_i, _gi, _ci, _mi, layer, _tc, tcombo = struct.unpack_from('<BbHHHHhHHH', skin, b_off)
            if sub_i in sub_tex and layer > 0:
                continue
            tidx = tex_lookup[tcombo] if tcombo < len(tex_lookup) else 0
            ttype = tex_types[tidx] if tidx < len(tex_types) else 0
            tfid = txids[tidx] if tidx < len(txids) else 0
            sub_tex[sub_i] = (ttype, tfid)

        # Build vertex array indexed by skin vertex index (0..s_nv-1)
        pos_arr: list[float] = []
        nrm_arr: list[float] = []
        uv_arr: list[float] = []
        min_z, max_z = 999.0, -999.0
        for gi in v_lut:
            vo = md_off + o_verts + gi * 48
            px, py, pz, w0, w1, w2, w3, b0, b1, b2, b3, nx, ny, nz, u, v = struct.unpack_from('<3f4B4B3f2f', raw, vo)
            if bone_mats:
                ws = (w0, w1, w2, w3)
                bs = (b0, b1, b2, b3)
                tw = w0 + w1 + w2 + w3
                if tw > 0:
                    rx = ry = rz = rnx = rny = rnz = 0.0
                    for w, b in zip(ws, bs):
                        if w == 0 or b >= len(bone_mats):
                            continue
                        fw = w / tw
                        m = bone_mats[b]
                        rx += fw * (m[0] * px + m[4] * py + m[8] * pz + m[12])
                        ry += fw * (m[1] * px + m[5] * py + m[9] * pz + m[13])
                        rz += fw * (m[2] * px + m[6] * py + m[10] * pz + m[14])
                        rnx += fw * (m[0] * nx + m[4] * ny + m[8] * nz)
                        rny += fw * (m[1] * nx + m[5] * ny + m[9] * nz)
                        rnz += fw * (m[2] * nx + m[6] * ny + m[10] * nz)
                    px, py, pz = rx, ry, rz
                    nln = math.sqrt(rnx * rnx + rny * rny + rnz * rnz)
                    if nln > 1e-6:
                        nx, ny, nz = rnx / nln, rny / nln, rnz / nln
            if pz < min_z:
                min_z = pz
            if pz > max_z:
                max_z = pz
            pos_arr.extend((round(px, 4), round(py, 4), round(pz, 4)))
            nrm_arr.extend((round(nx, 3), round(ny, 3), round(nz, 3)))
            uv_arr.extend((round(u, 4), round(v, 4)))

        submeshes: list[dict[str, Any]] = []
        for si in range(s_ns):
            sid, lvl, _vs, _vc, ts, tc = struct.unpack_from('<HHHHHH', skin, s_os + si * 48)
            if tc == 0:
                continue
            t_start = ts + (lvl << 16)
            if t_start + tc > len(tris_all):
                continue
            ttype, tfid = sub_tex.get(si, (0, 0))
            submeshes.append(dict(
                id=int(sid),
                tt=int(ttype),
                tfid=int(tfid),
                idx=list(tris_all[t_start : t_start + tc]),
            ))

        return dict(
            fid=fid,
            pos=pos_arr,
            nrm=nrm_arr,
            uv=uv_arr,
            subs=submeshes,
            att=attachments,
            bounds=[round(min_z, 3), round(max_z, 3)],
        )

    @lru_cache(maxsize=24)
    def character_mesh(self, race_id: str) -> dict[str, Any]:
        if not self.ensure_ready():
            return dict(available=False)
        race = RACE_BY_ID.get(race_id) or RACES[0]
        mesh = self._parse_m2_mesh(race['m2'], pose_stand=True)
        if not mesh:
            return dict(available=False)
        return dict(
            available=True,
            race=race['id'],
            raceName=race['name'],
            gender=race['gender'],
            scale=race['scale'],
            skinFid=race['skin'],
            hairFid=race['hair'],
            hairSub=race['hairSub'],
            **mesh,
        )

    @lru_cache(maxsize=256)
    def item_mesh(self, fid: int) -> dict[str, Any]:
        if not self.ensure_ready():
            return dict(available=False)
        mesh = self._parse_m2_mesh(fid, pose_stand=False)
        if not mesh:
            return dict(available=False)
        return dict(available=True, **mesh)

    def resolve_loadout_visuals(self, race_id: str, slot_items: dict[str, tuple[int, int]], *, display_ids=False) -> dict[str, Any]:
        """Resolve all 3D visual directives (geosets, skin layers, 3D attachments) for a loadout.

        slot_items: {slot_key: (item_id, inv_type)}
        """
        if not self.ensure_ready():
            return dict(available=False)
        race = RACE_BY_ID.get(race_id) or RACES[0]
        gender = race['gender']

        # Geoset overrides by WoW geoset group (group -> variant >= 1)
        geosets: dict[int, int] = {
            4: 1,   # gloves
            5: 1,   # boots
            7: 2,   # ears
            8: 1,   # sleeves
            9: 1,   # kneepads
            10: 1,  # shirt/chest
            11: 1,  # pants
            13: 1,  # trousers/robe
            15: 0,  # cloak (0 = hidden unless back equipped)
            18: 1,  # belt
        }
        hide_hair = False
        cloak_tex = 0
        # Ordered skin texture layers: [(section_0..7, tex_fid)]
        # Layer priority matches WoW: shirt -> chest -> legs -> feet -> wrist -> hands -> waist -> tabard
        skin_layers: list[list[int]] = []
        attachments: list[dict[str, Any]] = []

        layer_order = ('shirt', 'chest', 'legs', 'feet', 'wrist', 'hands', 'waist', 'tabard')
        for sk in layer_order:
            pair = slot_items.get(sk)
            if not pair:
                continue
            iid, inv = pair
            did = iid if display_ids else self._item_to_did.get(iid, 0)
            if not did:
                continue
            info = self._did_info.get(did)
            for sec, matres in self._did_comp_mats.get(did, ()):
                if 0 <= sec <= 7:
                    tfid = self._pick_tex_fid(matres, gender)
                    if tfid:
                        skin_layers.append([sec, tfid])
            if info:
                g = info['geo']
                if sk == 'chest':
                    if g[0] > 0:
                        geosets[8] = 1 + g[0]
                    if g[1] > 0:
                        geosets[10] = 1 + g[1]
                    if g[2] > 0 or inv == 20:
                        geosets[13] = 1 + (g[2] or 1)
                elif sk == 'hands':
                    if g[0] > 0:
                        geosets[4] = 1 + g[0]
                elif sk == 'feet':
                    if g[0] > 0:
                        geosets[5] = 1 + g[0]
                    if g[1] > 0:
                        geosets[9] = 1 + g[1]
                elif sk == 'legs':
                    if g[0] > 0:
                        geosets[11] = 1 + g[0]
                    if g[1] > 0:
                        geosets[9] = 1 + g[1]
                    if g[2] > 0 and geosets[13] <= 1:
                        geosets[13] = 1 + g[2]
                elif sk == 'waist':
                    if g[0] > 0:
                        geosets[18] = 1 + g[0]

        # Back / Cloak
        if 'back' in slot_items:
            iid, _inv = slot_items['back']
            did = iid if display_ids else self._item_to_did.get(iid, 0)
            info = self._did_info.get(did)
            if info:
                geosets[15] = 1 + (info['geo'][0] or 1)
                if info['mmres'][0] > 0:
                    cloak_tex = self._pick_tex_fid(info['mmres'][0], gender)

        # 3D Attached Models: Helm, Shoulders, MainHand, OffHand/Shield
        # Helm -> attachment 11
        if 'head' in slot_items:
            iid, _inv = slot_items['head']
            did = iid if display_ids else self._item_to_did.get(iid, 0)
            info = self._did_info.get(did)
            if info and info['mres'][0] > 0:
                mfid = self._pick_model_fid(info['mres'][0], race, is_helm=True)
                tfid = self._pick_tex_fid(info['mmres'][0], gender) if info['mmres'][0] > 0 else 0
                if mfid:
                    attachments.append(dict(slot='head', att=11, modelFid=mfid, texFid=tfid))
                    if info['hvis'][gender] > 0:
                        hide_hair = True

        # Shoulders -> Left (att 6, mres[0], side 0) & Right (att 5, mres[1], side 1)
        if 'shoulder' in slot_items:
            iid, _inv = slot_items['shoulder']
            did = iid if display_ids else self._item_to_did.get(iid, 0)
            info = self._did_info.get(did)
            if info:
                for idx, att_id in ((0, 6), (1, 5)):
                    mr = info['mres'][idx]
                    mmr = info['mmres'][idx] or info['mmres'][0]
                    if mr > 0:
                        mfid = self._pick_model_fid(mr, side=idx)
                        tfid = self._pick_tex_fid(mmr, gender) if mmr > 0 else 0
                        if mfid:
                            attachments.append(dict(slot='shoulder', att=att_id, modelFid=mfid, texFid=tfid))

        # Main-Hand Weapon -> attachment 1 (RightHand)
        if 'main' in slot_items:
            iid, inv = slot_items['main']
            did = iid if display_ids else self._item_to_did.get(iid, 0)
            info = self._did_info.get(did)
            if info and info['mres'][0] > 0:
                mfid = self._pick_model_fid(info['mres'][0])
                tfid = self._pick_tex_fid(info['mmres'][0], gender) if info['mmres'][0] > 0 else 0
                if mfid:
                    attachments.append(dict(slot='main', att=1, modelFid=mfid, texFid=tfid, invType=inv))

        # Off-Hand Weapon / Shield -> Shield (invType==14 -> att 0), else Off-Hand Weapon (att 2)
        if 'off' in slot_items:
            iid, inv = slot_items['off']
            did = iid if display_ids else self._item_to_did.get(iid, 0)
            info = self._did_info.get(did)
            if info and info['mres'][0] > 0:
                mfid = self._pick_model_fid(info['mres'][0])
                tfid = self._pick_tex_fid(info['mmres'][0], gender) if info['mmres'][0] > 0 else 0
                if mfid:
                    attachments.append(dict(slot='off', att=(0 if inv == 14 else 2), modelFid=mfid, texFid=tfid, invType=inv))

        return dict(
            available=True,
            race=race['id'],
            geosets={str(k): v for k, v in geosets.items()},
            hideHair=hide_hair,
            cloakTex=cloak_tex,
            skinLayers=skin_layers,
            attachments=attachments,
        )

    def races_meta(self) -> list[dict[str, Any]]:
        return [dict(id=r['id'], name=r['name'], gender=r['gender']) for r in RACES]
