"""Build a local-only icon cache from FileDataIDs already present in AH scans."""
import sys
from io import BytesIO
from PIL import Image
import export as fah
from paths import BASE, ROOT, WTF

sys.path.insert(0, str(BASE / 'vendor' / 'wowdb'))
from backend.casc_reader import CASCStorage, DB2_FILE_DATA_IDS

if __name__ == '__main__':
    out = BASE / 'data' / 'icons'
    out.mkdir(exist_ok=True, parents=True)
    ids = set()
    for file in WTF.glob('*/SavedVariables/ForeverAH.lua'):
        for scan in fah.parse_tables(file).values():
            for row in scan['items'].values():
                if row[9].isdigit() and not (out / (row[9]+'.png')).exists():
                    ids.add(int(row[9]))
    if not ids:
        sys.exit()
    DB2_FILE_DATA_IDS.update({str(i): i for i in ids})
    archive = CASCStorage(ROOT / 'Data', product='wowf')
    archive.open()
    loaded = 0
    for icon in ids:
        for _, key in archive.root_fid_map.get(icon, []):
            try:
                raw = archive.read_by_ckey(key)
                if raw and raw[:4] == b'BLP2':
                    with Image.open(BytesIO(raw)) as im:
                        im.save(out / f'{icon}.png')
                    loaded += 1
                    break
            except (ValueError, OSError, NotImplementedError, RuntimeError, TypeError):
                continue
    print(f'Local icons: {loaded}/{len(ids)}')
