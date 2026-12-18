"""Keep all application writes in Goldvein. Game paths are read-only sources."""
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get('GOLDVEIN_WOW_ROOT') or r'F:\World of Warcraft').expanduser()
if not ROOT.is_absolute():
    raise ValueError('GOLDVEIN_WOW_ROOT 必须指向游戏安装目录的绝对路径')

CLIENT = ROOT / '_forever_'
WTF = CLIENT / 'WTF' / 'Account'
PROF = CLIENT / 'Interface' / 'AddOns' / 'DungeonsForeverProf' / 'Data'
DB = BASE / 'data' / 'wow_full_database.db'
HISTORY = BASE / 'data' / 'markets.sqlite'
