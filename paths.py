"""Game data is read-only. Start also installs the generated GoldveinTips addon."""
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
DEFAULT_ROOT = '/Applications/World of Warcraft' if sys.platform == 'darwin' else r'F:\World of Warcraft'
ROOT = Path(os.environ.get('GOLDVEIN_WOW_ROOT') or DEFAULT_ROOT).expanduser()
if not ROOT.is_absolute():
    raise ValueError('GOLDVEIN_WOW_ROOT 必须指向游戏安装目录的绝对路径')

CLIENT = ROOT / '_forever_'
WTF = CLIENT / 'WTF' / 'Account'
PROF = CLIENT / 'Interface' / 'AddOns' / 'DungeonsForeverProf' / 'Data'
DB = BASE / 'data' / 'wow_full_database.db'
HISTORY = BASE / 'data' / 'markets.sqlite'
