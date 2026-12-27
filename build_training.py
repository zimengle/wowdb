"""Build an offline trainer index from Efficient Games data/wowf/<build>/trainers.json."""
import json
from pathlib import Path
import sys

from paths import BASE


def build(folder):
    sources = sorted(folder.glob('1.60.1.*/trainers.json'))
    if not sources:
        raise ValueError('No wowf trainer datasets')
    services = {}
    for path in sources:
        data = json.loads(path.read_bytes())
        if data['meta']['product'] != 'wowf' or data['meta']['dataset'] != 'trainers':
            raise ValueError(path)
        for npc, trainer in data['trainers'].items():
            for entry in trainer.get('services', {}).values():
                sid = entry.get('spellId')
                if not sid:
                    continue
                service = services.setdefault(sid, {'npcs': {}})
                # Already-known spells have level 0. Never erase a recorded requirement.
                for key in ('level', 'skillRank'):
                    if entry.get(key):
                        service[key] = entry[key]
                prices = service['npcs'].setdefault(npc, {})
                # Retain undiscounted-by-talents quotes separately by reputation standing.
                prices.update(entry.get('costs', {}))
    output = {
        'credit': 'Data from Efficient Games (https://efficient.games), licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).',
        'source': 'https://github.com/JIVESCORP/eg-link-output-wowf/tree/main/data/wowf',
        'changes': 'Grouped trainer services by spell and NPC. Retained latest build with nonzero requirements and latest copper prices per standing, excluding Bartering.',
        'inputs': [p.parent.name for p in sources],
        'services': dict(sorted(services.items())),
    }
    (BASE / 'trainer_services.json').write_text(json.dumps(output, separators=(',', ':')), encoding='utf-8')


if __name__ == '__main__':
    build(Path(sys.argv[1]))
