"""Local-only Goldvein UI, archive ingestion and market watcher."""
from __future__ import annotations

import argparse
from contextlib import closing
from functools import lru_cache
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
from statistics import median
import tempfile
import threading
import traceback
from urllib.parse import urlsplit, parse_qsl, unquote
import webbrowser
import zipfile

import ah_prices
import assistant
import build_db
import character
import encyclopedia
import raid_guides
import raid_prices
import sync_tips
import update_raid_prices
import voice_chat
import engine
import halls
import importer
import item_prices
import keybinds
import leveling
import market
import wow3d
import atlas
from paths import BASE, CLIENT, ROOT, DB, WTF, PROF

WEB = BASE/'web'
TS_NETS = (ipaddress.ip_network('100.64.0.0/10'), ipaddress.ip_network('fd7a:115c:a1e0::/48'))
ASSETS = {'/':('index.html','text/html'),'/style.css':('style.css','text/css'),
          '/voice.js':('voice.js','text/javascript'),'/voice.css':('voice.css','text/css'),
          '/history.js':('history.js','text/javascript'),'/history.css':('history.css','text/css'),
          '/leveling.js':('leveling.js','text/javascript'),'/leveling.css':('leveling.css','text/css'),
          '/atlas.js':('atlas.js','text/javascript'),'/atlas.css':('atlas.css','text/css'),
          '/db.js':('db.js','text/javascript'),'/db.css':('db.css','text/css'),
          '/raids.js':('raids.js','text/javascript'),'/raids.css':('raids.css','text/css'),
          '/gear.js':('gear.js','text/javascript'),'/gear.css':('gear.css','text/css'),
          '/wow3d.js':('wow3d.js','text/javascript'),
          '/talents.js':('talents.js','text/javascript'),'/talents.css':('talents.css','text/css'),
          '/keybinds.js':('keybinds.js','text/javascript'),'/keybinds.css':('keybinds.css','text/css'),
          '/char.js':('char.js','text/javascript'),'/char.css':('char.css','text/css'),
          '/tooltip.js':('tooltip.js','text/javascript'),'/tooltip.css':('tooltip.css','text/css'),
          '/app.js':('app.js','text/javascript'),'/logo.svg':('logo.svg','image/svg+xml')}


def _blp2_to_png(raw: bytes) -> bytes | None:
    """Pure-Python WoW BLP2 (Paletted / DXT1 / DXT3 / DXT5 / Raw BGRA) -> RGBA PNG encoder."""
    import struct as _st
    import zlib as _zl
    if len(raw) < 148 or raw[:4] != b'BLP2':
        return None
    _typ, comp, a_depth, a_type, _mips, w, h = _st.unpack_from('<IBBBBII', raw, 4)
    if not (0 < w <= 1024 and 0 < h <= 1024):
        return None
    mip_off = _st.unpack_from('<I', raw, 20)[0]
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
                if a_type == 1:  # DXT3
                    a64 = _st.unpack_from('<Q', raw, pos)[0]
                    alphas = [((a64 >> (k * 4)) & 0xF) * 17 for k in range(16)]
                    c_off = pos + 8
                elif a_type == 7:  # DXT5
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
                else:  # DXT1
                    c_off = pos

                c0, c1, cbits = _st.unpack_from('<HHI', raw, c_off)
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

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        return _st.pack('>I', len(payload)) + tag + payload + _st.pack('>I', _zl.crc32(tag + payload) & 0xFFFFFFFF)

    stride = w * 4
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        rows.extend(rgba[y * stride : (y + 1) * stride])
    ihdr = _st.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', ihdr) + _chunk(b'IDAT', _zl.compress(bytes(rows), 6)) + _chunk(b'IEND', b'')


class Terminal:
    def __init__(self,refresh=True,db_path=DB):
        market.initialize()
        self.items, self.spells, self.origin = market.game_catalog(db_path)
        self.db_revision = str(db_path.stat().st_mtime_ns)
        self.recipes, self.vendors = market.recipes_and_vendors(self.items,self.spells)
        self._subcrafts_by_out = engine._index_subcrafts(self.recipes)
        self._recipes_by_spell = {r['spell']: r for r in self.recipes}
        self.watchlists, self.watchlist_meta = market.watchlist()
        self._level_cat = None
        self._encyclopedia = None
        self._halls = None
        self._wow3d = None
        self._casc = None
        self._icon_ckeys = None
        self._casc_failed = False
        self._icon_lock = threading.Lock()
        self._missing_icons = set()
        self.lock = threading.RLock()
        self._init_lock = threading.RLock()
        self.monitor = importer.Monitor()
        self.raid_prices = raid_prices.RaidPrices()
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self.watch,daemon=True)
        self.version = None
        self.local_notes = []
        self.ah_notes = []
        self.on_local_scan = None
        if refresh:
            self.refresh(True,log_duplicate=False)
        else:
            self.invalidate()

    @property
    def notes(self):
        return [*self.local_notes, *self.ah_notes]

    @notes.setter
    def notes(self, value):
        self.local_notes = list(value or ())

    def watch(self):
        while not self.stop.wait(importer.INTERVAL):
            try:
                self.refresh()
            except Exception:
                self.local_notes = ['自动导入遇到错误，将继续重试']
                traceback.print_exc()

    def invalidate(self):
        with closing(market.connect()) as db:
            version = db.execute('SELECT count(*), coalesce(max(ts), 0) FROM scans').fetchone()
        if self.version != version:
            self.version = version
            self.book.cache_clear()
            self.analyze.cache_clear()
            self.portfolio.cache_clear()
            self.level_overview.cache_clear()
            self.level_plan.cache_clear()

    def refresh(self,force=False,log_duplicate=None):
        with self.lock:
            events = self.monitor.poll(force,log_duplicate=log_duplicate)
            self.local_notes = self.monitor.notes
            try:
                self.raid_prices.refresh()
            except (OSError, sqlite3.Error):
                traceback.print_exc()
            self.invalidate()
            added = importer.summary(events)[0]
        if added and self.on_local_scan:
            try:
                self.on_local_scan()
            except Exception:
                traceback.print_exc()
        return added

    def upload(self,path,name):
        with self.lock:
            events = importer.ingest(path,'网页',name)
            self.invalidate()
        added,notes = importer.summary(events)
        if added and self.on_local_scan:
            try:
                self.on_local_scan()
            except Exception:
                traceback.print_exc()
        return dict(added=added,notes=notes,logs=events)

    @lru_cache(maxsize=3)
    def book(self,key,ts):
        book = market.load(key,ts,self.items)
        if key.startswith('qd/'):
            cat = self.level_catalog()
            for iid, row in book.items():
                row['icon'] = cat.item_icon(iid)
        return book

    @lru_cache(maxsize=6)
    def analyze(self,key,ts,cfg_items):
        cfg = dict(cfg_items)
        book = self.book(key,ts)
        plans = engine.analyze(book,self.items,self.recipes,self.vendors,cfg,
                               watchlist=market.watchlist_for(key,self.watchlists))
        cat = self.level_catalog()
        if cat and cat.available:
            fac = leveling.faction_from_key(key)
            for p in plans:
                if p['kind'] == 'craft':
                    src = leveling.recipe_source(cat, p['spell'], fac, book, full=False)
                    if src:
                        p['learn'] = src
        return tuple(plans)

    @lru_cache(maxsize=8)
    def portfolio(self,key,ts,cfg_items,prof='',include_gear=True):
        cfg = dict(cfg_items)
        result = self.analyze(key,ts,cfg_items)
        port = engine.portfolio(result,self.book(key,ts),self.recipes,self.vendors,cfg,self.items,
                                prof=prof,include_gear=include_gear)
        learn_by_spell = {p['spell']: p['learn'] for p in result if p['kind'] == 'craft' and p.get('learn')}
        for a in port.get('actions', ()):
            if a.get('kind') == 'craft' and a.get('spell') in learn_by_spell:
                a['learn'] = learn_by_spell[a['spell']]
        return port

    def level_catalog(self):
        if self._level_cat is None:
            with self._init_lock:
                if self._level_cat is None:
                    self._level_cat = leveling.Catalog(self.items)
        return self._level_cat

    def encyclopedia(self):
        if self._encyclopedia is None:
            cat = self.level_catalog()
            with self._init_lock:
                if self._encyclopedia is None:
                    self._encyclopedia = encyclopedia.Encyclopedia(
                        db_items=self.items, db_spells=self.spells, cat=cat
                    )
        return self._encyclopedia

    def halls(self):
        if self._halls is None:
            enc = self.encyclopedia()
            with self._init_lock:
                if self._halls is None:
                    self._halls = halls.Halls(encyclopedia_engine=enc)
        return self._halls

    def wow3d_engine(self):
        if self._wow3d is None:
            with self._init_lock:
                if self._wow3d is None:
                    self._wow3d = wow3d.Wow3DEngine()
        return self._wow3d

    def ensure_icon(self, fid: int):
        if fid <= 0:
            return None
        target = BASE / 'data' / 'icons' / f'{fid}.png'
        if target.is_file():
            return target
        if fid in self._missing_icons or self._casc_failed:
            return None
        with self._icon_lock:
            if target.is_file():
                return target
            if fid in self._missing_icons or self._casc_failed:
                return None
            try:
                import sys as _sys
                wowdb_dir = BASE / 'vendor' / 'wowdb'
                if not (ROOT / 'Data').is_dir() or not wowdb_dir.is_dir():
                    self._casc_failed = True
                    return None
                if str(wowdb_dir) not in _sys.path:
                    _sys.path.insert(0, str(wowdb_dir))
                from backend.casc_reader import CASCStorage
                if self._casc is None:
                    c = CASCStorage(ROOT / 'Data', ROOT, product='wowf', logger=lambda *a: None)
                    c.open()
                    self._casc = c
                if self._icon_ckeys is None:
                    self._icon_ckeys = self._scan_casc_icon_ckeys(fid)
                ckey = self._icon_ckeys.get(fid)
                if ckey is None:
                    # Rescan once for a previously unseen fid
                    ckey = self._scan_casc_icon_ckeys(fid, single_only=True).get(fid)
                    if ckey is not None:
                        self._icon_ckeys[fid] = ckey
                if ckey is not None:
                    try:
                        raw = self._casc.read_by_ckey(ckey)
                        png = _blp2_to_png(raw) if raw else None
                        if png:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            tmp = target.with_suffix('.tmp')
                            tmp.write_bytes(png)
                            tmp.replace(target)
                            return target
                    except Exception:
                        pass
                self._missing_icons.add(fid)
            except Exception:
                self._casc_failed = True
            return None

    def _scan_casc_icon_ckeys(self, fid: int, single_only: bool = False) -> dict[int, bytes]:
        """Index CKey bytes for all encyclopedia icon FileDataIDs from the CASC root manifest."""
        import sqlite3 as _sql
        import struct as _struct
        wanted: set[int] = {fid}
        if not single_only:
            enc_path = encyclopedia.ENCYC_DB
            if enc_path.is_file():
                try:
                    with closing(_sql.connect(enc_path.as_uri() + '?mode=ro', uri=True)) as con:
                        wanted.update(r[0] for r in con.execute('SELECT DISTINCT icon_id FROM items WHERE icon_id>0'))
                except Exception:
                    pass
            try:
                wanted.update(self.halls().talent_icon_ids())
            except Exception:
                pass
            try:
                wanted.update(keybinds.all_icon_ids())
            except Exception:
                pass
        found: dict[int, bytes] = {}
        root_vals = self._casc.build_config.get('root', [])
        if not root_vals:
            return found
        data = self._casc.read_by_ckey(bytes.fromhex(root_vals[0]))
        if not data:
            return found
        pos = 0
        version = 1
        if data[:4] in (b'TSFM', b'MFST'):
            hdr_or_total, ver = _struct.unpack_from('<II', data, 4)
            if hdr_or_total in (24, 28, 32) and ver <= 4:
                pos = hdr_or_total
                version = ver
            else:
                pos = 12
        total_len = len(data)
        while pos + 12 <= total_len:
            if version >= 2:
                if pos + 17 > total_len:
                    break
                num, _loc, c1, c2, c3 = _struct.unpack_from('<IIIIB', data, pos)
                cf = c1 | c2 | (c3 << 17)
                pos += 17
            else:
                num, cf, _loc = _struct.unpack_from('<III', data, pos)
                pos += 12
            if num == 0 or num > 2_000_000:
                break
            has_hash = (cf & 0x10000000) == 0
            deltas_b = num * 4
            ckeys_b = num * 16
            blk_b = deltas_b + ckeys_b + (num * 8 if has_hash else 0)
            if pos + blk_b > total_len:
                break
            deltas = _struct.unpack_from(f'<{num}i', data, pos)
            ck_off = pos + deltas_b
            cur_fid = 0
            for idx, d in enumerate(deltas):
                cur_fid += d
                if cur_fid in wanted and cur_fid not in found:
                    found[cur_fid] = data[ck_off + idx * 16 : ck_off + (idx + 1) * 16]
                cur_fid += 1
            pos += blk_b
            if len(found) >= len(wanted):
                break
        return found

    @lru_cache(maxsize=6)
    def level_overview(self,key,ts,opts_items):
        return leveling.overview(self.level_catalog(),self.book(key,ts),self.vendors,
                                 market.watchlist_for(key,self.watchlists),dict(opts_items))

    @lru_cache(maxsize=24)
    def level_plan(self,key,ts,slug,opts_items):
        return leveling.plan_profession(self.level_catalog(),self.book(key,ts),self.vendors,
                                        market.watchlist_for(key,self.watchlists),slug,dict(opts_items))

    def analyze_character(self, body: dict):
        raw = body.get('raw')
        if raw is None:
            raise ValueError('缺少角色导出字符串')
        cfg_in = body.get('cfg') if isinstance(body.get('cfg'), dict) else {}
        try:
            cfg = engine.settings(cfg_in)
        except Exception:
            cfg = dict(engine.DEFAULTS)
        cfg_items = tuple(sorted(cfg.items()))
        key = str(body.get('key') or '')
        ts = int(body['ts']) if str(body.get('ts') or '').isdigit() else 0
        if not (key and ts):
            scans = market.scans()
            if scans:
                key, ts = scans[0]['key'], int(scans[0]['observedAt'])
        book = {}
        plans = ()
        fac_hint = 'H'
        if key and ts:
            try:
                book = self.book(key, ts)
                plans = self.analyze(key, ts, cfg_items)
                fac_hint = leveling.faction_from_key(key)
            except Exception:
                book = {}
                plans = ()
        return character.analyze_character(
            raw,
            enc=self.encyclopedia(),
            hl=self.halls(),
            book=book,
            plans=plans,
            items_db=self.items,
            spells_db=self.spells,
            recipes=self.recipes,
            vendors=self.vendors,
            cat=self.level_catalog(),
            cfg=cfg,
            faction_hint=fac_hint,
            spec_override=str(body.get('spec') or ''),
            stage_override=str(body.get('stage') or ''),
        )

    def char_assistant(self, body: dict):
        ana = self.analyze_character(body)
        cfg_in = body.get('cfg') if isinstance(body.get('cfg'), dict) else {}
        try:
            cfg = engine.settings(cfg_in)
        except Exception:
            cfg = dict(engine.DEFAULTS)
        key = str(body.get('key') or '')
        ts = int(body['ts']) if str(body.get('ts') or '').isdigit() else 0
        if not (key and ts):
            scans = market.scans()
            if scans:
                key, ts = scans[0]['key'], int(scans[0]['observedAt'])
        book = {}
        if key and ts:
            try:
                book = self.book(key, ts)
            except Exception:
                book = {}
        return assistant.build_assistant_plan(
            ana,
            hl=self.halls(),
            book=book,
            items_db=self.items,
            cfg=cfg,
            hours=float(body.get('hours', 2.0)),
            goal=str(body.get('goal') or 'balanced'),
            playstyle=str(body.get('playstyle') or 'any'),
            use_cash=bool(body.get('useCash', True)),
            days_per_week=int(body.get('daysPerWeek', 5)),
        )

    def build_addon_zip(self) -> bytes:
        addon_dir = BASE / 'addon' / 'GoldveinSync'
        if not addon_dir.is_dir():
            raise FileNotFoundError('未找到 GoldveinSync 插件目录')
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(addon_dir.rglob('*')):
                if p.is_file():
                    arc = Path('GoldveinSync') / p.relative_to(addon_dir)
                    zf.write(p, arcname=arc.as_posix())
        return buf.getvalue()

    def route(self,path,params):
        if path=='/api/prefs':
            return market.get_prefs()
        if path=='/api/imports':
            return dict(**importer.recent(),checked=self.monitor.checked,
                        running=self.worker.is_alive(),interval=importer.INTERVAL)
        if path in ('/api/sync','/api/state'):
            added = self.refresh(True) if path=='/api/sync' else 0
            if path == '/api/state':
                with self.lock:
                    self.invalidate()
            scans = market.scans()
            paths = dict(db=str(DB),game=str(ROOT/'Data'),prof=str(PROF),wtf=str(WTF/'<账号>'/'SavedVariables'/'ForeverAH.lua'),
                         history=str(market.HISTORY),inbox=str(importer.INBOX),exports=str(importer.EXPORTS),
                         archives=str(market.HISTORY.parent/'archives'))
            return dict(scans=scans,added=added,notes=self.notes,origin=self.origin,items=len(self.items),
                        clientVersion=build_db.installed_version(ROOT),dbRevision=self.db_revision,
                        raidRevision=self.raid_prices.revision,
                        spells=len(self.spells),recipes=len(self.recipes),defaults=engine.DEFAULTS,
                        watchlistMeta=self.watchlist_meta,paths=paths,prefsRev=market.prefs_rev(),
                        launcher='Start.cmd' if os.name == 'nt' else 'Start.command')
        if path == '/api/db/raids':
            return raid_guides.catalog(self.halls())
        if path == '/api/db/raid-prices':
            with self.lock:
                prices = self.raid_prices
                revision, quotes, sources = prices.revision, prices.quotes, prices.sources
            return dict(revision=revision, sources=sources,
                        rows=self.encyclopedia().raid_price_items(quotes) if quotes else [])
        if path == '/api/db/model':
            return self.wow3d_engine().npc_scene(int(params['id']))
        if path.startswith('/api/db/'):
            book = None
            fac = 'H'
            if params.get('key') and params.get('ts'):
                try:
                    book = self.book(params['key'], int(params['ts']))
                    fac = leveling.faction_from_key(params['key'])
                except Exception:
                    book = None
            enc = self.encyclopedia()
            if path == '/api/db/overview':
                return dict(enc.overview(book), dungeonClasses=self.halls().gear_meta()['classes'],
                            dungeonStages=[dict(id=s['id'], name=s['short']) for s in halls.STAGES])
            if params.get('type') == 'spell' or params.get('tab') == 'spells' or path == '/api/db/t05':
                qfac = params.get('fac', '').strip().upper()
                if qfac in ('A', 'H'):
                    fac = qfac
                elif fac not in ('A', 'H'):
                    fac = 'H'
            if path == '/api/db/t05':
                return enc.t05_guide(book=book, vendors=self.vendors, faction=fac)
            if path == '/api/db/search':
                return enc.search(params.get('q', ''), book, limit=int(params.get('limit', 8)))
            matches = None
            if ((path == '/api/db/list' and params.get('tab') == 'dungeons')
                    or (path == '/api/db/detail' and params.get('type') == 'dungeon')):
                matches = self.halls().dungeon_matches(params.get('dclass', ''), params.get('dspec', ''),
                                                        params.get('dtop', ''))
            if path == '/api/db/list':
                return enc.browse(params.get('tab', 'items'), params, book, dungeon_matches=matches, faction=fac)
            if path == '/api/db/detail':
                try:
                    fee_val = float(params.get('fee', engine.DEFAULTS['fee']))
                    if not 0 <= fee_val <= 30:
                        fee_val = float(engine.DEFAULTS['fee'])
                except (TypeError, ValueError):
                    fee_val = float(engine.DEFAULTS['fee'])
                sub_mode = str(params.get('subcraft', engine.DEFAULTS['subcraft']))
                if sub_mode not in engine.SUBCRAFT_MODES:
                    sub_mode = engine.DEFAULTS['subcraft']
                detail = enc.detail(
                    params['type'], params['id'], book=book, cat=self.level_catalog(), faction=fac,
                    vendors=self.vendors, by_out=self._subcrafts_by_out, fee=fee_val, subcraft=sub_mode,
                    dungeon_matches=matches,
                )
                if params['type'] == 'item':
                    item = detail['item']
                    if item['classId'] in (2, 4) and item['invType']:
                        try:
                            detail['bisRanks'] = self.halls().item_ranks(item['id'])
                        except (OSError, ValueError, sqlite3.Error):
                            # Item details remain available even if the hall cache cannot be built.
                            traceback.print_exc()
                            detail['bisRanks'] = None
                return detail
            raise ValueError('未知数据库接口')
        if path.startswith('/api/gear/3d/'):
            eng = self.wow3d_engine()
            if path == '/api/gear/3d/meta':
                return dict(available=eng.available, races=eng.races_meta(),
                            defaultClassRace=wow3d.DEFAULT_CLASS_RACE)
            if path == '/api/gear/3d/char':
                return eng.character_mesh(params.get('race', 'human_m'))
            if path == '/api/gear/3d/item':
                return eng.item_mesh(int(params.get('fid', '0')))
            if path == '/api/gear/3d/visuals':
                race = params.get('race', 'human_m')
                slot_items: dict[str, tuple[int, int]] = {}
                for tok in (params.get('slots') or '').split(','):
                    parts = tok.strip().split(':')
                    if len(parts) >= 2 and parts[1].isdigit():
                        sk = parts[0]
                        iid = int(parts[1])
                        inv = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else int(self.items.get(iid, {}).get('inventory_type', 0) or 0)
                        slot_items[sk] = (iid, inv)
                return eng.resolve_loadout_visuals(race, slot_items)
            raise ValueError('未知 3D 模型接口')
        if path.startswith('/api/gear/') or path.startswith('/api/talents/'):
            book = None
            if params.get('key') and params.get('ts'):
                try:
                    book = self.book(params['key'], int(params['ts']))
                except Exception:
                    book = None
            hl = self.halls()
            if path == '/api/gear/meta':
                return hl.gear_meta()
            if path == '/api/gear/bis':
                mode = params.get('subcraft')
                return hl.gear_bis(
                    params.get('cls', 'WARRIOR'), params.get('spec', ''), params.get('stage', 'p1'), book,
                    vendors=self.vendors, by_out=self._subcrafts_by_out,
                    subcraft=mode if mode in engine.SUBCRAFT_MODES else engine.DEFAULTS['subcraft'],
                )
            if path == '/api/gear/resolve':
                raw_ids = [int(x) for x in re.findall(r'\d+', params.get('ids', ''))[:60]]
                return hl.resolve_items(raw_ids, book)
            if path == '/api/gear/search':
                return dict(items=hl.search_slot_items(
                    params.get('cls', 'WARRIOR'), params.get('slot', 'head'), params.get('q', ''), book
                ))
            if path == '/api/gear/decode':
                dec = halls.decode_gigp1(params.get('code', ''))
                iids = [v['itemId'] for v in dec['slots'].values() if v.get('itemId')]
                res = hl.resolve_items(iids, book)
                return dict(**dec, items=res['items'], sets=res['sets'])
            if path == '/api/talents/meta':
                return hl.talents_meta()
            if path == '/api/talents/class':
                return hl.talents_class(params.get('cls', 'WARRIOR'))
            raise ValueError('未知大厅接口')
        if path.startswith('/api/keybinds/'):
            if path == '/api/keybinds/meta':
                return keybinds.get_meta()
            if path == '/api/keybinds/spec':
                return keybinds.build_spec_layout(
                    params.get('cls', 'WARRIOR'),
                    params.get('spec', ''),
                    params.get('preset', 'ergo'),
                )
            if path == '/api/keybinds/decode':
                return keybinds.decode_gvkey1(params.get('code', ''))
            raise ValueError('未知键位接口')
        if path == '/api/char/sample':
            return dict(code=character.make_sample_gvchar(self.halls()))
        if path == '/api/char/addon-info':
            return dict(
                name='GoldveinSync',
                version='1.1.0',
                sourceDir=str(BASE / 'addon' / 'GoldveinSync'),
                targetDir=str(CLIENT / 'Interface' / 'AddOns' / 'GoldveinSync'),
                installScript=str(BASE / 'addon' / 'install_addon.ps1')
                if os.name == 'nt' and (BASE / 'addon' / 'install_addon.ps1').is_file() else None,
                downloadUrl='/api/char/download-addon',
            )
        if path == '/api/tooltip':
            i = int(params['id'])
            sp = int(params['spell']) if params.get('spell') and params['spell'].lstrip('-').isdigit() else None
            book = {}
            fac = 'H'
            wl = None
            if params.get('key') and params.get('ts'):
                try:
                    book = self.book(params['key'], int(params['ts']))
                    fac = leveling.faction_from_key(params['key'])
                    wl = market.watchlist_for(params['key'], self.watchlists)
                except Exception:
                    book = {}
            try:
                fee_val = float(params.get('fee', engine.DEFAULTS['fee']))
                if not 0 <= fee_val <= 30:
                    fee_val = float(engine.DEFAULTS['fee'])
            except (TypeError, ValueError):
                fee_val = float(engine.DEFAULTS['fee'])
            sub_mode = str(params.get('subcraft', engine.DEFAULTS['subcraft']))
            if sub_mode not in engine.SUBCRAFT_MODES:
                sub_mode = engine.DEFAULTS['subcraft']
            cat = self.level_catalog()
            tip = leveling.item_tooltip(cat, i, fac, book,
                                        spell=sp, watchlist=wl, db_items=self.items)
            extra = self.encyclopedia().item_extra_for_tooltip(i)
            if extra:
                if (not tip.get('name') or tip['name'].startswith('物品 #')) and extra.get('name'):
                    tip['name'] = extra['name']
                if extra.get('icon') and not tip.get('icon'):
                    tip['icon'] = extra['icon']
                for k in ('quality', 'itemLevel', 'reqLevel', 'bonding', 'slot', 'category', 'subclass', 'speed', 'maxStack', 'desc'):
                    v = extra.get(k)
                    if v not in (None, '', 0) and (not tip.get(k) or k in ('quality', 'itemLevel', 'reqLevel', 'slot', 'bonding', 'speed')):
                        tip[k] = v
                if (extra.get('sell') and not tip.get('noVendorValue')
                        and tip.get('sellSource') not in ('游戏缓存', '快照')):
                    tip['sell'] = extra['sell']
                for k in ('stats', 'armor', 'dmgMin', 'dmgMax', 'dps', 'effects', 'gearSrc', 'exchangeCost', 'setName', 'setBonuses', 'startQuestId'):
                    if extra.get(k):
                        tip[k] = extra[k]
                # Fallback recipe metadata from encyclopedia when leveling catalog doesn't include it
                if not tip.get('craft') and extra.get('craft'):
                    tip['craft'] = dict(extra['craft'])
            cr = tip.get('craft')
            if cr:
                if cr.get('outputId') and not cr.get('outputLow'):
                    ob = book.get(int(cr['outputId']))
                    if ob and ob.get('levels'):
                        cr['outputLow'] = round(ob['low'])
                # Populate reagents for essence conversions (negative spell IDs)
                if not cr.get('mats') and cr.get('spell') in self._recipes_by_spell:
                    mrec = self._recipes_by_spell[cr['spell']]
                    cr['yieldMin'] = mrec.get('yieldMin', 1)
                    cr['mats'] = [
                        dict(id=mi, name=(book.get(mi, {}).get('name') or self.items.get(mi, {}).get('name') or f'物品 #{mi}'), qty=mn)
                        for mi, mn in mrec.get('mats', ())
                    ]
                if cr.get('mats'):
                    if tip.get('isRecipe'):
                        out_oid = int(cr.get('outputId') or 0)
                    else:
                        out_oid = int(cr.get('outputId') or i)
                    mats_pairs = [(m['id'], m['qty']) for m in cr['mats']]
                    econ = engine.craft_economics(
                        mats_pairs, out_oid, cr.get('yieldMin', 1),
                        book, self.items, self.vendors,
                        prof=cr.get('prof', ''), spell=cr.get('spell', 0),
                        by_out=self._subcrafts_by_out, subcraft=sub_mode, fee=fee_val,
                    )
                    mat_by_id = {m['id']: m for m in econ['mats']}
                    for m in cr['mats']:
                        em = mat_by_id.get(m['id'])
                        if em:
                            m['cost'] = em['cost']
                            m['unitCost'] = em['unitCost']
                            m['source'] = em['source']
                            m['missing'] = em['missing']
                    cr['cost'] = econ['cost']
                    cr['unitCost'] = econ['unitCost']
                    cr['directCost'] = econ['directCost']
                    cr['subcraftSave'] = econ['subcraftSave']
                    cr['knownCost'] = econ['knownCost']
                    cr['missingMats'] = [m['name'] for m in econ['missingMats']]
                    cr['exit'] = econ['exit']
                    cr['exitLabel'] = econ['exitLabel']
                    cr['revenue'] = econ['revenue']
                    cr['profit'] = econ['profit']
                    cr['roi'] = econ['roi']
                    cr['isBop'] = econ['isBop']
                    cr['feePct'] = econ['feePct']
                    cr['hasMarket'] = bool(book)
            return tip
        key,ts = params['key'],int(params['ts'])
        if path=='/api/history':
            return dict(series=market.timeline(key,int(params['id']),ts))
        if path=='/api/history-items':
            with closing(market.connect()) as db:
                ids=db.execute('SELECT DISTINCT item FROM history WHERE market=? AND ts<=?',(key,ts))
                return [[i,self.items.get(i,{}).get('name','')] for i, in ids]
        book = self.book(key,ts)
        if path=='/api/analysis':
            cfg = engine.settings(params)
            cfg_items = tuple(sorted(cfg.items()))
            wl = market.watchlist_for(key,self.watchlists)
            result = list(self.analyze(key,ts,cfg_items))
            port = self.portfolio(key,ts,cfg_items,
                                  prof=params.get('comboProf',''),
                                  include_gear=params.get('comboGear','1')!='0')
            def row_of(r, off_ah=False):
                out = ({k:v for k,v in r.items() if k not in ('history','histMeds','levels','variants','cls')} |
                       {'variants':len(r['variants']), 'samples':len(r['history']),
                        'reference':median(p for _,p in r['history']) if len(r['history'])>=3 else None})
                if r['id'] in wl:
                    out['dailySold'], out['grade'] = wl[r['id']]
                if off_ah:
                    out['offAh'] = True
                return out
            rows = [row_of(r) for r in book.values()]
            seen = set(book)
            cat = self.level_catalog()
            def add_off_ah(iid):
                if not iid or iid in seen:
                    return
                seen.add(iid)
                synth = engine._synth_item(iid,self.items)
                synth['category'] = market.CLASSES.get(synth['cls'],'其它')
                if cat and cat.available:
                    synth['icon'] = cat.item_icon(iid)
                    synth['quality'] = cat.item_quality(iid)
                rows.append(row_of(synth, True))
            for p in result:
                add_off_ah(p['id'])
                for m in p.get('mats') or ():
                    add_off_ah(m['id'])
                for m in p.get('rawMats') or ():
                    add_off_ah(m['id'])
                for s in p.get('subcrafts') or ():
                    add_off_ah(s['id'])
                if p.get('learn') and p['learn'].get('itemId'):
                    add_off_ah(p['learn']['itemId'])
            return dict(plans=result,items=rows,settings=cfg,portfolio=port,
                        matched=sum(i in self.items for i in book),
                        unknown=sum(r['name'].startswith('物品 #') for r in book.values()))
        if path=='/api/portfolio':
            cfg = engine.settings(params)
            return self.portfolio(key,ts,tuple(sorted(cfg.items())),
                                  prof=params.get('prof',''),
                                  include_gear=params.get('includeGear','1')!='0')
        if path=='/api/leveling-overview':
            opts = tuple(sorted((k,params[k]) for k in ('faction','start','target','mode','sources','reserve','maxColor','overtime','allowExotic','maxGross','fee') if k in params))
            return self.level_overview(key,ts,opts)
        if path=='/api/leveling':
            slug = params['slug']
            opts = tuple(sorted((k,params[k]) for k in ('faction','start','target','mode','sources','reserve','maxColor','overtime','spec','allowExotic','routeMode','maxGross','fee') if k in params))
            return self.level_plan(key,ts,slug,opts)
        if path=='/api/item':
            i = int(params['id'])
            entry = book.get(i,{})
            if params.get('depth') == '1' and entry and key.startswith('qd/'):
                try:
                    levels = ah_prices.depth(key, ts, i, entry['low'], entry['units'])
                except (OSError, KeyError, TypeError, ValueError, ah_prices.http.client.HTTPException):
                    return dict(levels=[], message='千岛暂时无法提供该物品的档位')
                return dict(levels=levels, message='' if levels else '当前快照无匹配档位，请更新 AH 后查看')
            out = dict(levels=entry.get('levels',[]),variants=entry.get('variants',[]),
                       series=market.timeline(key,i,ts),dbPrice=self.items.get(i,{}).get('sell_price_copper'))
            if params.get('spell'):
                cat = self.level_catalog()
                fac = leveling.faction_from_key(key)
                src = leveling.recipe_source(cat, int(params['spell']), fac, book, full=True)
                if src:
                    if params.get('subSpells'):
                        subs = []
                        for tok in params['subSpells'].split(',')[:12]:
                            tok = tok.strip()
                            if tok.lstrip('-').isdigit():
                                ss = leveling.recipe_source(cat, int(tok), fac, book, full=False)
                                if ss:
                                    subs.append(dict(spell=int(tok), **ss))
                        if subs:
                            src['subSources'] = subs
                    out['recipeSource'] = src
            return out
        raise ValueError('未知接口')


class Handler(BaseHTTPRequestHandler):
    def respond(self,body,mime='application/json',code=200):
        self.send_response(code)
        if len(body)>5000 and mime!='image/png':
            self.send_header('Vary','Accept-Encoding')
            if 'gzip' in self.headers.get('Accept-Encoding',''):
                body = gzip.compress(body,compresslevel=2)
                self.send_header('Content-Encoding','gzip')
        self.send_header('Content-Type',mime+('; charset=utf-8' if not mime.startswith('image/') else ''))
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','public, max-age=86400' if mime=='image/png' else 'no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        port = self.server.server_port
        host = self.headers.get('Host') or ''
        allow_ts = getattr(self.server, 'allow_tailscale', False)
        if not allow_ts:
            return host in (f'127.0.0.1:{port}', f'localhost:{port}')
        try:
            pip = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            return False
        if not (pip.is_loopback or any(pip in net for net in TS_NETS)):
            return False
        if host in (f'127.0.0.1:{port}', f'localhost:{port}'):
            return True
        if host.startswith('['):
            suffix = f']:{port}'
            if not host.endswith(suffix):
                return False
            h = host[1:-len(suffix)]
        elif ':' in host:
            h, p = host.rsplit(':', 1)
            if p != str(port):
                return False
        elif pip.is_loopback and host.endswith('.ts.net'):
            # Allow local reverse proxy such as `tailscale serve` forwarding HTTPS on 443.
            h = host
        else:
            return False
        try:
            hip = ipaddress.ip_address(h)
            return hip.is_loopback or any(hip in net for net in TS_NETS)
        except ValueError:
            return h == 'localhost' or (h.endswith('.ts.net') and bool(re.fullmatch(r'[a-zA-Z0-9.-]+', h)))

    def voice_request(self, action=None):
        port = self.server.server_port
        if (not ipaddress.ip_address(self.client_address[0]).is_loopback
                or self.headers.get('Host') not in (f'127.0.0.1:{port}', f'localhost:{port}')
                or any(h in self.headers for h in ('Forwarded', 'X-Forwarded-For', 'X-Forwarded-Host'))
                or self.headers.get('X-Goldvein-Voice') != '1'):
            return self.send_error(403)
        if self.headers.get('Content-Length', '0') != '0' or self.headers.get('Transfer-Encoding'):
            return self.send_error(400)
        try:
            result = voice_chat.status() if action is None else voice_chat.control(action)
        except ValueError as error:
            return self.respond(json.dumps(dict(error=str(error))).encode(), code=400)
        except Exception:
            traceback.print_exc()
            return self.respond(json.dumps(dict(error='语音组件操作失败，请检查文件权限和服务日志。')).encode(), code=500)
        return self.respond(json.dumps(result).encode())

    def do_POST(self):
        host = self.headers.get('Host') or ''
        origin = self.headers.get('Origin') or ''
        origin_ok = origin == 'http://' + host or (
            getattr(self.server, 'allow_tailscale', False) and origin == 'https://' + host and host.endswith('.ts.net')
        )
        if not self.allowed() or not origin_ok:
            return self.send_error(403)
        if self.path.startswith('/api/voice/'):
            return self.voice_request(self.path[len('/api/voice/'):])
        if self.path in ('/api/update-raid-prices', '/api/update-ah-prices'):
            if self.headers.get('X-Goldvein-Sync') != '1':
                return self.send_error(403)
            if self.headers.get('Content-Length', '0') != '0' or self.headers.get('Transfer-Encoding'):
                return self.send_error(400)
            if self.path == '/api/update-ah-prices':
                self.server.start_ah_update()
                return self.respond(json.dumps(self.server.ah_status()).encode(), code=202)
            self.server.start_raid_update()
            return self.respond(json.dumps(self.server.raid_status()).encode(), code=202)
        if self.path == '/api/sync-db':
            if self.headers.get('X-Goldvein-Sync') != '1':
                return self.send_error(403)
            if self.headers.get('Content-Length', '0') != '0' or self.headers.get('Transfer-Encoding'):
                return self.send_error(400)
            if not self.server.db_lock.acquire(blocking=False):
                return self.respond(json.dumps(dict(error='静态库正在同步，请稍后刷新页面。')).encode(), code=409)
            try:
                result = self.server.sync_database()
            except Exception as exc:
                traceback.print_exc()
                return self.respond(json.dumps(dict(error=f'同步失败，已保留原静态库。{exc}')).encode(), code=500)
            finally:
                self.server.db_lock.release()
            return self.respond(json.dumps(result).encode())
        if self.path in ('/api/char/analyze', '/api/char/assistant'):
            if self.headers.get('X-Goldvein-Prefs') != '1':
                return self.send_error(403)
            size = self.headers.get('Content-Length', '')
            if not re.fullmatch(r'[0-9]{1,8}', size) or not 0 < int(size) <= 2*1024**2:
                return self.send_error(413)
            try:
                self.connection.settimeout(30)
                raw = self.rfile.read(int(size))
                if len(raw) != int(size):
                    return self.send_error(400)
                body = json.loads(raw.decode('utf-8'))
                if not isinstance(body, dict):
                    raise ValueError('请求体格式无效')
                res = (self.server.terminal.char_assistant(body)
                       if self.path == '/api/char/assistant'
                       else self.server.terminal.analyze_character(body))
                return self.respond(json.dumps(res, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode())
            except (ConnectionError, TimeoutError):
                return
            except (UnicodeDecodeError, ValueError, KeyError, TypeError, OverflowError) as e:
                return self.respond(json.dumps(dict(error=str(e) or '角色数据解析失败'), ensure_ascii=False).encode(), code=400)
            except Exception:
                traceback.print_exc()
                return self.respond(b'{"error":"char analysis failed"}', code=500)
        if self.path == '/api/prefs':
            if self.headers.get('X-Goldvein-Prefs') != '1':
                return self.send_error(403)
            size = self.headers.get('Content-Length', '')
            if not re.fullmatch(r'[0-9]{1,8}', size) or not 0 < int(size) <= 4*1024**2:
                return self.send_error(413)
            try:
                self.connection.settimeout(30)
                raw = self.rfile.read(int(size))
                if len(raw) != int(size):
                    return self.send_error(400)
                body = json.loads(raw.decode('utf-8'))
                if not isinstance(body, dict):
                    raise ValueError('invalid payload')
                rev = market.save_prefs(body.get('items'), body.get('mode', 'set'))
                return self.respond(json.dumps(dict(rev=rev)).encode())
            except (ConnectionError, TimeoutError):
                return
            except (UnicodeDecodeError, ValueError, KeyError, TypeError, OverflowError):
                return self.respond(b'{"error":"invalid prefs"}', code=400)
            except Exception:
                traceback.print_exc()
                return self.respond(b'{"error":"prefs failed"}', code=500)
        if self.path == '/api/keybinds/export':
            if self.headers.get('X-Goldvein-Prefs') != '1':
                return self.send_error(403)
            size = self.headers.get('Content-Length', '')
            if not re.fullmatch(r'[0-9]{1,8}', size) or not 0 < int(size) <= 512*1024:
                return self.send_error(413)
            try:
                self.connection.settimeout(15)
                raw = self.rfile.read(int(size))
                if len(raw) != int(size):
                    return self.send_error(400)
                body = json.loads(raw.decode('utf-8'))
                if not isinstance(body, dict):
                    raise ValueError('请求体无效')
                res = keybinds.build_spec_layout(
                    body.get('cls', 'WARRIOR'),
                    body.get('spec', ''),
                    body.get('preset', 'ergo'),
                    custom_slots=body.get('slots'),
                )
                return self.respond(json.dumps(res, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode())
            except (ConnectionError, TimeoutError):
                return
            except (UnicodeDecodeError, ValueError, KeyError, TypeError, OverflowError) as e:
                return self.respond(json.dumps(dict(error=str(e) or '导出键位失败'), ensure_ascii=False).encode(), code=400)
            except Exception:
                traceback.print_exc()
                return self.respond(b'{"error":"keybind export failed"}', code=500)
        if self.path == '/api/keybinds/install-addon':
            if self.headers.get('X-Goldvein-Sync') != '1':
                return self.send_error(403)
            if self.headers.get('Content-Length', '0') != '0' or self.headers.get('Transfer-Encoding'):
                return self.send_error(400)
            try:
                dest = keybinds.install_goldvein_sync()
                return self.respond(json.dumps(dict(ok=True, path=str(dest), version='1.1.0'), ensure_ascii=False).encode())
            except (OSError, ValueError) as e:
                return self.respond(json.dumps(dict(error=str(e)), ensure_ascii=False).encode(), code=400)
            except Exception:
                traceback.print_exc()
                return self.respond(b'{"error":"addon install failed"}', code=500)
        if self.path!='/api/import' or self.headers.get('X-Goldvein-Import')!='1':
            return self.send_error(403)
        size=self.headers.get('Content-Length','')
        if not re.fullmatch(r'[0-9]{1,9}',size) or not 0<int(size)<=256*1024**2:
            return self.send_error(413)
        name=Path(unquote(self.headers.get('X-Filename',''))).name
        if not name.lower().endswith(('.lua','.bak')):
            return self.send_error(400)
        try:
            self.connection.settimeout(60)
            with tempfile.TemporaryDirectory(dir=market.HISTORY.parent) as tmp:
                target=Path(tmp)/'ForeverAH.lua'
                left=int(size)
                with target.open('wb') as f:
                    while left:
                        chunk=self.rfile.read(min(left,1024**2))
                        if not chunk:
                            return self.send_error(400)
                        f.write(chunk)
                        left-=len(chunk)
                result=self.server.terminal.upload(target,name)
            self.respond(json.dumps(result).encode())
        except (ConnectionError,TimeoutError):
            return
        except Exception:
            traceback.print_exc()
            self.respond(b'{"error":"import failed"}',code=500)

    def do_GET(self):
        if not self.allowed() or self.headers.get('Sec-Fetch-Site')=='cross-site' and self.path!='/':
            return self.send_error(403)
        if self.path == '/api/voice/status':
            return self.voice_request()
        url = urlsplit(self.path)
        icon = re.fullmatch(r'/icons/(\d{1,10}\.png)',url.path)
        tex3d = re.fullmatch(r'/tex3d/(\d{1,10}\.png)',url.path)
        zone_map = re.fullmatch(r'/maps/(\d{1,7})\.png', url.path)
        try:
            if zone_map:
                file = atlas.zone_png(self.server.terminal.wow3d_engine(), int(zone_map[1]))
                if not file:
                    return self.send_error(404)
                return self.respond(file.read_bytes(), 'image/png')
            if url.path in ASSETS:
                name,mime = ASSETS[url.path]
                return self.respond((WEB/name).read_bytes(),mime)
            if icon:
                fid = int(icon[1][:-4])
                file = self.server.terminal.ensure_icon(fid)
                if not file or not file.is_file():
                    return self.respond((WEB/'logo.svg').read_bytes(),'image/svg+xml')
                return self.respond(file.read_bytes(),'image/png')
            if tex3d:
                fid = int(tex3d[1][:-4])
                file = self.server.terminal.wow3d_engine().ensure_tex_png(fid)
                if not file or not file.is_file():
                    return self.send_error(404)
                return self.respond(file.read_bytes(),'image/png')
            if url.path == '/api/char/download-addon':
                zbytes = self.server.terminal.build_addon_zip()
                self.send_response(200)
                self.send_header('Content-Type', 'application/zip')
                self.send_header('Content-Disposition', 'attachment; filename="GoldveinSync.zip"')
                self.send_header('Content-Length', str(len(zbytes)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                self.wfile.write(zbytes)
                return
            if not url.path.startswith('/api/'):
                return self.send_error(404)
            if url.path == '/api/raid-update-status':
                return self.respond(json.dumps(self.server.raid_status()).encode())
            if url.path == '/api/ah-update-status':
                return self.respond(json.dumps(self.server.ah_status()).encode())
            response = self.server.terminal.route(url.path,dict(parse_qsl(url.query,max_num_fields=40)))
            if url.path in ('/api/state', '/api/sync') and hasattr(self.server, 'raid_status'):
                response['raidSync'] = self.server.raid_status()
                response['ahSync'] = self.server.ah_status()
            self.respond(json.dumps(response,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode())
        except (ValueError,KeyError,OverflowError):
            self.respond(b'{"error":"invalid request"}',code=400)
        except (ConnectionAbortedError,ConnectionResetError,BrokenPipeError):
            return
        except Exception:
            traceback.print_exc()
            self.respond(b'{"error":"internal error"}',code=500)

    def log_message(self,*args):
        pass


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = os.name!='nt'
    sync_tips = False

    def server_bind(self):
        self.db_lock = threading.Lock()
        self.raid_lock = threading.Lock()
        self.raid_error = ''
        self.ah_lock = threading.Lock()
        self.tips_lock = threading.Lock()
        self.ah_message = ''
        self.ah_error = ''
        if os.name=='nt':
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()

    def raid_status(self):
        return dict(running=self.raid_lock.locked(), error=self.raid_error, tips=self.sync_tips,
                    revision=self.terminal.raid_prices.revision)

    def ah_status(self):
        return dict(running=self.ah_lock.locked(), message=self.ah_message, error=self.ah_error)

    def write_tips(self):
        with self.tips_lock:
            term = self.terminal
            with term.lock:
                quotes, sources = term.raid_prices.quotes, term.raid_prices.sources
            sync_tips.install(quotes, sources, term.encyclopedia(), term.halls())

    def schedule_tips_sync(self):
        if not self.sync_tips:
            return
        def run():
            try:
                self.write_tips()
            except Exception:
                traceback.print_exc()
        threading.Thread(target=run, daemon=True).start()

    def start_ah_update(self):
        if not self.ah_lock.acquire(blocking=False):
            return
        self.ah_error = ''
        self.ah_message = '正在检查 AH 行情版本'

        def progress(message):
            self.ah_message = message

        def run():
            try:
                added, notes = ah_prices.update(progress)
                term = self.terminal
                with term.lock:
                    term.invalidate()
                    term.ah_notes = notes
                self.ah_message = f'新增 {added} 份网络 AH 行情' if added else '网络 AH 暂无新版本'
                if self.sync_tips and added:
                    try:
                        self.write_tips()
                    except Exception:
                        self.ah_error = 'AH 行情已更新，插件同步失败，请检查启动窗口'
                        traceback.print_exc()
                print(self.ah_message, *notes, flush=True)
            except Exception:
                self.ah_error = 'AH 同步失败，保留已有网络行情，请检查启动窗口'
                traceback.print_exc()
            finally:
                self.ah_lock.release()

        threading.Thread(target=run, daemon=True).start()

    def start_raid_update(self):
        if not self.raid_lock.acquire(blocking=False):
            return
        self.raid_error = ''

        def run():
            try:
                term = self.terminal
                update_raid_prices.update(term.raid_prices.cache)
                with term.lock:
                    term.raid_prices.refresh()
            except Exception:
                self.raid_error = '金团价格更新失败，已保留上次数据'
                traceback.print_exc()
            else:
                if self.sync_tips:
                    try:
                        self.write_tips()
                    except Exception:
                        self.raid_error = '金团价格已读取，金脉装备提示同步失败，请检查启动窗口'
                        traceback.print_exc()
            finally:
                self.raid_lock.release()

        threading.Thread(target=run, daemon=True).start()

    def sync_database(self):
        version = build_db.installed_version(ROOT)
        if not version:
            raise ValueError('未找到无限服版本，请检查游戏安装目录。')
        # Prepare a fresh catalog and empty analysis caches before switching live requests.
        with tempfile.TemporaryDirectory(dir=DB.parent) as tmp:
            staged = Path(tmp) / DB.name
            build_db.build(BASE / 'vendor' / 'wowdb', ROOT, staged)
            fresh = Terminal(refresh=False, db_path=staged)
            if fresh.origin.get('version') != version or build_db.installed_version(ROOT) != version:
                raise ValueError('客户端版本发生变化，请等待战网更新完成后重试。')
            old = self.terminal
            with old.lock:
                fresh.lock, fresh.monitor = old.lock, old.monitor
                fresh.local_notes, fresh.ah_notes, fresh.on_local_scan = old.local_notes, old.ah_notes, old.on_local_scan
                fresh.raid_prices = old.raid_prices
                fresh.worker.start()
                try:
                    staged.replace(DB)
                except OSError:
                    fresh.stop.set()
                    raise
                item_prices.no_vendor_ids.cache_clear()
                old.stop.set()
                self.terminal = fresh
        return dict(version=version, dbRevision=fresh.db_revision)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=18765)
    parser.add_argument('--host',default=None)
    parser.add_argument('--tailscale',action='store_true')
    parser.add_argument('--open',action='store_true')
    parser.add_argument('--sync-tips', action='store_true', help='更新金团价格时同步 GoldveinTips')
    args = parser.parse_args()
    bind = args.host or ('0.0.0.0' if args.tailscale else '127.0.0.1')
    url = f'http://127.0.0.1:{args.port}/'
    try:
        server = LocalServer((bind,args.port),Handler)
    except OSError:
        from urllib.request import build_opener, ProxyHandler, Request
        client = build_opener(ProxyHandler({}))
        with client.open(url+'api/state',timeout=15) as response:
            state = json.load(response)
            if 'scans' in state:
                if args.sync_tips and ('ahSync' not in state or not state.get('raidSync', {}).get('tips')):
                    # An older or read-only instance may already own the port.
                    try:
                        sync_tips.sync_once()
                    except Exception:
                        print('金脉装备提示同步失败，仍可使用交易台', flush=True)
                        traceback.print_exc()
                elif 'raidSync' in state:
                    for endpoint in (['raid', 'ah'] if 'ahSync' in state else ['raid']):
                        req = Request(url+'api/update-'+endpoint+'-prices', data=b'',
                                      headers={'Origin':url.rstrip('/'), 'X-Goldvein-Sync':'1'})
                        client.open(req, timeout=5).close()
                if args.open:
                    webbrowser.open(url)
                return
        raise
    server.allow_tailscale = args.tailscale
    server.sync_tips = args.sync_tips
    server.terminal = Terminal()
    server.terminal.on_local_scan = server.schedule_tips_sync
    server.terminal.worker.start()
    server.start_raid_update()
    server.start_ah_update()
    note = '（已放行 Tailscale 100.64.0.0/10）' if args.tailscale else ''
    print('金脉交易台',url+note,'按 Ctrl+C 停止',flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with server.db_lock:
            server.terminal.stop.set()
            server.terminal.worker.join()
        server.server_close()


if __name__ == '__main__':
    main()
