"""Zone maps from the installed client. All coordinates use the visible art rectangle."""
from collections import defaultdict
from functools import lru_cache
import json
import re
import threading

from paths import BASE, CLIENT
import leveling
from wow3d import blp2_rgba, rgba_png

ZONES = CLIENT / 'Interface/AddOns/QuestieDB/support/Forever/Zones'
WIDTH, HEIGHT = 1002, 668


@lru_cache(maxsize=1)
def entrances():
    """Read literal entrance tuples only. Never execute addon code or infer spawn points."""
    result = {}
    try:
        lines = (ZONES / 'dungeons.lua').read_text(encoding='utf-8-sig').splitlines()
    except OSError:
        return result
    for line in lines:
        row = re.match(r'\s*\[(\d+)]\s*=\s*{\s*"[^"]+",(\{[\d, ]+}|nil),\d+,\s*{(.+)}\s*}', line)
        if not row or 'isHorde' in line:
            continue
        groups = defaultdict(list)
        for area, x, y in re.findall(r'{\s*(\d+),\s*(\d+(?:\.\d+)?),\s*(\d+(?:\.\d+)?)\s*}', row[3]):
            groups[int(area)].append([float(x), float(y)])
        if groups:
            for zid in [row[1], *re.findall(r'\d+', row[2])]:
                result[int(zid)] = (int(row[1]), dict(groups))
    return result


@lru_cache(maxsize=1)
def dungeon_maps():
    """Read only literal floor data. The addon wraps it in strings of Lua code."""
    floors, positions, tile_sets = defaultdict(list), {}, {}
    path = CLIENT / 'Interface/AddOns/GearInsight_Forever/DungeonNavData.lua'
    try:
        data = path.read_text(encoding='utf-8-sig')
    except OSError:
        return floors, positions, tile_sets
    # Instance ID -> Questie AreaTable ID, including the different dungeon wings.
    areas = {33: 209, 34: 717, 36: 1581, 43: 718, 47: 491, 48: 719, 70: 1337, 90: 721,
             109: 1477, 129: 722, 189: 796, 209: 1176, 229: 1583, 230: 1584, 289: 2057,
             329: 2017, 349: 2100, 389: 2437, 429: 2557}
    for block in re.split(r'^R\(', data, flags=re.M)[1:]:
        header = re.match(r'{\s*iid = (\d+), inst = (\d+),', block)
        if not header or 'map = {' not in block or int(header[2]) not in areas:
            continue
        try:
            zone = areas[int(header[2])]
            table = leveling.parse_lua(block, block.index('{', block.index('body =')))[0]
            art = table['map']
            if (art['w'], art['h']) != (WIDTH, HEIGHT):
                continue
            layers = {}
            for idx, layer in enumerate(leveling._as_list(art['layers']), 1):
                tiles = layer['tiles']
                if len(tiles) != 12 or not all(isinstance(v, int) and v > 0 for v in tiles):
                    continue
                key = 1000000 + int(header[1]) * 10 + idx
                tile_sets[key] = [(fid, i % 4 * 256, i // 4 * 256, 256, 256, False)
                                  for i, fid in enumerate(tiles)]
                layers[idx] = dict(zoneId=key, zone=layer['name'], coords=[], floor=True)
                floors[zone].append(layers[idx])
            for i, step in enumerate(leveling._as_list(table['steps']), 1):
                point = art['points'].get(i)
                if not point or point[0] not in layers:
                    continue
                layer, x, y = point[:3]
                if not (0 <= x <= WIDTH and 0 <= y <= HEIGHT):
                    continue
                marker = dict(layers[layer], coords=[[round(100*x/WIDTH, 2), round(100*y/HEIGHT, 2)]],
                              approx=bool(point[3:]))
                for name in [step.get('boss'), *leveling._as_list(step.get('alias'))]:
                    if name:
                        positions[zone, name] = marker
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            continue
    return floors, positions, tile_sets


def locations(con, groups, primary=0, names=()):
    """Keep instance entrances separate from measured coordinates on the map."""
    out = []

    def area(zid):
        row = con.execute('SELECT name FROM areas WHERE id=?', (zid,)).fetchone()
        return row[0] if row and row[0] else f'区域 #{zid}'

    if not groups and primary > 0:
        groups = {primary: []}
    for key in sorted(groups, key=lambda k: int(k) != primary):
        zone = int(key)
        coords = [[x, y] for x, y in groups[key] if 0 <= x <= 100 and 0 <= y <= 100 and (x or y)]
        if zone in entrances() and not coords:
            dungeon, points = entrances()[zone]
            floors, positions, _ = dungeon_maps()
            building = 2557 if 10022 <= dungeon <= 10027 else dungeon
            title = area(building)
            boss = next((positions[building, name] for name in names if (building, name) in positions), None)
            if boss:
                out.append(boss)
            for parent, pts in points.items():
                out.append(dict(zoneId=parent, zone=area(parent), coords=pts, entrance=title))
            if not boss:
                out.extend(floors.get(building, []))
        elif zone > 0:
            out.append(dict(zoneId=zone, zone=area(zone), coords=coords))
    return out


def spawns(con, row):
    return locations(con, json.loads(row['spawns_json']), row['zone_id'], (row['name'], row['name_en']))


def quest_locations(con, quest, objectives):
    """Return marker groups. Generic materials with many sources stay in the quest log."""
    result = []
    seen = set()

    def add(role, kind, row, item=''):
        key = role, kind, row['id'], item
        if key in seen:
            return
        seen.add(key)
        for group in spawns(con, row):
            if group['coords']:
                result.append(dict(role=role, kind=kind, id=row['id'], name=row['name'], item=item, **group))

    for kind, table in [('npc', 'npcs'), ('object', 'objects')]:
        for row in con.execute(f"""SELECT t.*, q.role FROM quest_{table} q
                JOIN {table} t ON t.id=q.{kind}_id WHERE q.quest_id=? ORDER BY t.id""", (quest['id'],)):
            add(row['role'], kind, row)
    for o in objectives:
        if o['kind'] == 'location':
            for group in locations(con, o['spawns']):
                result.append(dict(role='objective', name='任务地点', **group))
        elif o['kind'] == 'item':
            item = con.execute('SELECT name FROM items WHERE id=?', (o['id'],)).fetchone()
            for kind, source in [('npc', 'item_drops'), ('object', 'item_obj_drops')]:
                rows = con.execute(f"""SELECT t.* FROM {source} d JOIN {kind}s t ON t.id=d.{kind}_id
                    WHERE d.item_id=? AND t.spawns_json!='{{}}'
                    ORDER BY t.zone_id=? DESC, d.rate DESC, t.id LIMIT 41""",
                    (o['id'], quest['zone_id'])).fetchall()
                for row in rows:
                    if len(rows) <= 40 or row['zone_id'] == quest['zone_id']:
                        add('objective', kind, row, item[0] if item else f"物品 #{o['id']}")
    if not result and quest['zone_id'] > 0:
        zone = quest['zone_id']
        visited = set()
        while zone > 0 and zone not in entrances() and zone not in visited:
            visited.add(zone)
            parent = con.execute('SELECT parent_id FROM areas WHERE id=?', (zone,)).fetchone()
            if not parent or not parent[0] or parent[0] == zone:
                break
            zone = parent[0]
        result.extend(dict(role='objective', name=quest['name'], **g) for g in locations(con, {}, zone))
    return result


def _blit(canvas, image, x, y, width, height, overlay):
    w, h, pixels = image
    width = min(width, w, WIDTH - x)
    height = min(height, h, HEIGHT - y)
    if x < 0 or y < 0 or width <= 0 or height <= 0:
        return
    for row in range(height):
        start = ((row + y) * WIDTH + x) * 4
        src = row * w * 4
        if not overlay:
            canvas[start:start + width * 4] = pixels[src:src + width * 4]
            continue
        for col in range(0, width * 4, 4):
            dst, off = start + col, src + col
            a = pixels[off + 3]
            if a == 255:
                canvas[dst:dst + 4] = pixels[off:off + 4]
            elif a:
                for k in range(3):
                    canvas[dst+k] = (pixels[off+k] * a + canvas[dst+k] * (255-a) + 127) // 255


@lru_cache(maxsize=1)
def _layers(engine):
    # AreaTable -> UiMapAssignment -> UiMapXMapArt. The art, not the
    # UiMap ID, owns both the unexplored tiles and WorldMapOverlay rows.
    zones = {f[7]: f[4] for _, f in engine.table(1957219).records if f[7]}
    zones.update({10073: 1414, 10074: 1415, 10089: 947})
    links = engine.table(1957217)
    art = {links.relationships[i]: f[1] for i, f in links.records if i in links.relationships}
    tiles = engine.table(1957210)
    layers = defaultdict(list)
    for i, (row, col, layer, fid) in tiles.records:
        if layer == 0:
            layers[tiles.relationships.get(i)].append((fid, col*256, row*256, 256, 256, False))
    overlays = dict(engine.table(1134579).records)
    tiles = engine.table(1957212)
    for i, (row, col, layer, fid) in tiles.records:
        rect = overlays.get(tiles.relationships.get(i))
        if rect and layer == 0:
            _, parent, w, h, x, y = rect[:6]
            layers[parent].append((fid, x + col*256, y + row*256, w - col*256, h - row*256, True))
    return {zone: layers[art[mid]] for zone, mid in zones.items() if mid in art}


_map_lock = threading.Lock()


def zone_png(engine, zone_id):
    """Compose and cache each fully explored map once per game build."""
    if not engine.ensure_ready():
        return None
    with _map_lock:
        layers = dungeon_maps()[2].get(zone_id) if zone_id >= 1000000 else _layers(engine).get(zone_id)
        if not layers or sum(not layer[-1] for layer in layers) != 12:
            return None
        build = re.sub(r'[^a-zA-Z0-9_-]', '', engine._casc.build_config['build-name'][0])
        path = BASE / 'data' / 'maps' / f'{build}-{zone_id}.png'
        if path.is_file():
            return path
        canvas = bytearray(WIDTH * HEIGHT * 4)
        for fid, x, y, w, h, overlay in layers:
            image = blp2_rgba(engine.read_fid(fid))
            if image:
                _blit(canvas, image, x, y, w, h, overlay)
            elif not overlay:
                return None
        path.parent.mkdir(exist_ok=True, parents=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_bytes(rgba_png(WIDTH, HEIGHT, canvas))
        tmp.replace(path)
        return path
