"""Resolve NPC entry -> display -> textured stand pose using the user's game files."""
from collections import defaultdict
from functools import lru_cache
import json
import struct

from paths import BASE, CLIENT

CACHE = CLIENT / 'Cache/WDB/zhCN/creaturecache.wdb'
RACES = {1: 'human', 2: 'orc', 3: 'dwarf', 4: 'nightelf', 5: 'undead',
         6: 'tauren', 7: 'gnome', 8: 'troll'}
SLOTS = ('head', 'shoulder', 'shirt', 'wrist', 'chest', 'waist', 'legs', 'feet', 'hands', 'tabard', 'back')


def read_creature_cache(data):
    if data[:4] != b'BOMW':
        return {}
    out = {}
    pos = 24
    while pos + 8 <= len(data):
        entry, size = struct.unpack_from('<II', data, pos)
        pos += 8
        if not entry or pos + size > len(data):
            break
        row = data[pos:pos + size]
        pos += size
        if size < 50:
            continue
        # wowf v4: 8 packed 11-bit name lengths, followed by UTF-8 strings,
        # flags, family/type/rank, display count, total weight, then display triples.
        lengths = int.from_bytes(row[3:15], 'big') >> 3
        names = sum((lengths >> (i * 11)) & 2047 for i in range(8))
        off = 15 + names + 26
        if off + 8 > size:
            continue
        count = struct.unpack_from('<I', row, off)[0]
        if 0 < count <= 64 and off + 8 + 12 * count <= size:
            out[entry] = [struct.unpack_from('<I', row, off+8+i*12)[0] for i in range(count)]
    return out


def _index(path):
    try:
        data = json.loads(path.read_bytes())
        return {int(k): v for k, v in data.get('displays', data).items()}
    except (OSError, ValueError, TypeError):
        return {}


def _compact(mesh, subs):
    # HD humanoids contain all haircuts and armour variants. Only transfer vertices
    # referenced by this NPC's visible geosets. Never alter the cached base mesh.
    remap = {}
    selected = [dict(s, idx=[remap.setdefault(i, len(remap)) for i in s['idx']]) for s in subs]
    result = dict(fid=mesh['fid'], att=mesh['att'], subs=selected)
    for field, width in (('pos', 3), ('nrm', 3), ('uv', 2)):
        values = mesh[field]
        result[field] = [v for i in remap for v in values[i*width:(i+1)*width]]
    pos = result['pos']
    result['bounds'] = [min(pos[2::3]), max(pos[2::3])]
    return result


class CreatureCatalog:
    def __init__(self, engine):
        self.engine = engine
        self.sources = {}
        self.options = defaultdict(list)
        self.displays = dict(engine.table(1108759).records)  # CreatureDisplayInfo
        self.models = {i: f[2] for i, f in engine.table(1365368).records}  # CreatureModelData
        self.extras = dict(engine.table(1264997).records)
        self.slots = defaultdict(dict)
        slots = engine.table(1340661)
        for i, (did, slot) in slots.records:
            if slot < len(SLOTS):
                self.slots[slots.relationships.get(i)][SLOTS[slot]] = (did, 0)

        for source, rows in [('经典服参考', _index(BASE / 'data/classic-displays.json')),
                             ('无限服记录', _index(BASE / 'npc_displays.json')),
                             ('客户端', {k: v[8] for k, v in engine.table(841631).records})]:
            self._merge(source, rows)
        self.cache_stamp = None
        self.refresh_cache()
        # Extra -> customization choices -> geosets and hair/eye materials.
        options = engine.table(3692043)
        for i, (_, choice) in options.records:
            self.options[options.relationships.get(i)].append(choice)
        geos = dict(engine.table(3456171).records)
        mats = dict(engine.table(3459652).records)
        self.choices = defaultdict(list)
        for _, f in engine.table(3512765).records:
            if f[2] in geos or f[4] in mats:
                self.choices[f[0]].append((f[1], geos.get(f[2]), mats.get(f[4])))

    def _merge(self, source, rows):
        for npc, ids in rows.items():
            valid = [d for d in ids if d in self.displays and self.displays[d][1] in self.models]
            if valid:
                self.sources[npc] = (source, valid)

    def refresh_cache(self):
        try:
            stamp = CACHE.stat().st_mtime_ns
            if stamp != self.cache_stamp:
                self._merge('本机缓存', read_creature_cache(CACHE.read_bytes()))
                self.cache_stamp = stamp
        except OSError:
            pass

    @lru_cache(maxsize=6)
    def _mesh(self, fid):
        return self.engine._parse_m2_mesh(fid, pose_stand=True)

    def _humanoid(self, extra, mesh):
        engine = self.engine
        eid, race, gender = extra[:3]
        race_key = RACES.get(race, 'human') + ('_f' if gender else '_m')
        vis = engine.resolve_loadout_visuals(race_key, self.slots[eid], display_ids=True)
        # The baked texture already includes skin, face, and clothing.
        skin = engine._pick_tex_fid(extra[6]) or engine._pick_tex_fid(extra[5])
        textures = {1: skin, 2: vis['cloakTex']}
        available = {s['id'] for s in mesh['subs']}
        groups = {int(g): v for g, v in vis['geosets'].items()}
        # HD layouts separate the head (3202) and eyes from the body.
        groups.update({19: 1, 20: 1, 22: 1, 23: 1, 24: 1, 32: 2, 33: 1, 34: 1, 35: 1, 40: 1, 41: 1})
        choices = self.options[eid]
        for choice in choices:
            for related, geo, mat in self.choices[choice]:
                if related and related not in choices:
                    continue
                if geo:
                    groups[geo[0]] = geo[1]
                if mat and mat[0] in (10, 25):
                    textures[6 if mat[0] == 10 else 19] = engine._pick_tex_fid(mat[1])
        if vis['hideHair']:
            groups[0] = 0
        if race == 5:
            # Forsaken arm and knee bones are separate from the torso.
            groups.update({29: 2, 30: 2})
        if groups[13] > 1:
            groups[5] = groups[9] = groups[11] = 0
        visible = {0}
        for group, variant in groups.items():
            if variant > 0:
                sid = group * 100 + variant
                visible.add(sid if sid in available else group * 100 + 1)
        return textures, visible, vis['attachments']

    def scene(self, entry):
        self.refresh_cache()
        source, ids = self.sources.get(entry, ('', []))
        for did in ids:
            scene = self._scene(did)
            if scene:
                return dict(scene, source=source)
        return dict(available=False, missingDisplay=not ids,
                    reason='暂缺对应外观记录' if not ids else '此记录在本机没有可显示的模型')

    @lru_cache(maxsize=16)
    def _scene(self, did):
        display = self.displays[did]
        mesh = self._mesh(self.models[display[1]])
        if not mesh or not mesh['pos'] or not any(mesh['pos']):
            return None
        extra = self.extras.get(display[7])
        if extra:
            textures, visible, attachments = self._humanoid(extra, mesh)
        else:
            textures = dict(enumerate(display[-1], 11))
            visible, attachments = None, []
        subs = [dict(s, tfid=textures.get(s['tt']) or s['tfid'])
                for s in mesh['subs'] if visible is None or s['id'] in visible]
        if not subs or not any(s['tfid'] for s in subs):
            return None
        result = _compact(mesh, subs)
        if result['bounds'][0] == result['bounds'][1]:
            return None
        return dict(available=True, displayId=did, humanoid=bool(extra),
                    attachments=attachments, **result)
