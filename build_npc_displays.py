"""Optional offline index builder. Reads downloaded data files, never executes SQL."""
import gzip
import json
import re

from paths import BASE

DATA = BASE / 'data'
EG = BASE / 'npc_displays.json'


def build():
    ids = {}
    sources = sorted(DATA.glob('eg-1.60.1.*-creature_details.*.json'))
    for source in sources:
        records = json.loads(source.read_bytes())['creatures']
        for key, entry in records.items():
            models = sorted(entry.get('displays', []), key=lambda d: -d.get('probability', 0))
            if models:
                ids[int(key)] = [m['displayId'] for m in models if m['displayId']]
    if ids:
        metadata = {
            'credit': 'Data from Efficient Games (https://efficient.games), licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).',
            'source': 'https://github.com/JIVESCORP/eg-link-output-wowf/tree/main/data/wowf',
            'changes': 'Merged creature_details by ID, retained display IDs in probability order only.',
            'inputs': [p.name[3:] for p in sources],
            'displays': dict(sorted(ids.items())),
        }
        EG.write_text(json.dumps(metadata, separators=(',', ':')), encoding='utf-8')
    # Classic-only fallback stays in the user's local data folder.
    archive = DATA / 'classic-z2815.sql.gz'
    if archive.is_file():
        ids = {}
        pattern = re.compile(rb"\((\d+),'(?:\\.|[^'])*',(?:NULL|'(?:\\.|[^'])*'),\d+,\d+,(\d+),(\d+),(\d+),(\d+),")
        with gzip.open(archive) as sql:
            for line in sql:
                if line.startswith(b'INSERT INTO `creature_template` VALUES '):
                    for key, *models in pattern.findall(line):
                        if int(key) < 20000:
                            ids[int(key)] = [int(i) for i in models if int(i)]
        (DATA / 'classic-displays.json').write_text(json.dumps(ids, separators=(',', ':')), encoding='utf-8')


if __name__ == '__main__':
    build()
