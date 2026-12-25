"""First run for a portable release. No interpreter or packages installed globally."""
from pathlib import Path
import os
import shlex
import shutil
import sys
import tempfile

APP = Path(__file__).resolve().parent
CONFIG = APP / 'data' / 'wow-root.txt'
ADDONS = {
    'ForeverAH': ('ForeverAH.toc', 'Snapshot.lua', 'ForeverAH.lua', 'Panel.lua'),
    'GoldveinSync': ('GoldveinSync.toc', 'GoldveinSync.lua'),
}


def candidates():
    if CONFIG.is_file():
        yield Path(CONFIG.read_text(encoding='utf-8-sig').strip())
    if sys.platform == 'darwin':
        yield Path('/Applications/World of Warcraft')
        yield Path.home() / 'Applications' / 'World of Warcraft'
        for volume in Path('/Volumes').glob('*'):
            yield volume / 'World of Warcraft'
            yield volume / 'Applications' / 'World of Warcraft'
    elif os.name == 'nt':
        import ctypes
        import winreg
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Blizzard Entertainment\World of Warcraft',
                                    0, winreg.KEY_READ | view) as key:
                    yield Path(winreg.QueryValueEx(key, 'InstallPath')[0])
            except OSError:
                pass
        for var in ('ProgramFiles(x86)', 'ProgramFiles'):
            if os.environ.get(var):
                yield Path(os.environ[var]) / 'World of Warcraft'
        for letter in 'CDEFGHIJKLMNOPQRSTUVWXYZ':
            drive = letter + ':\\'
            if ctypes.windll.kernel32.GetDriveTypeW(drive) == 3:
                for prefix in ('', 'Games', 'Program Files (x86)', 'Program Files', 'Battle.net'):
                    yield Path(drive) / prefix / 'World of Warcraft'


def valid_root(path):
    from vendor.wowdb.backend.detector import parse_build_info
    if path.name.lower() == '_forever_':
        path = path.parent
    try:
        if (path.is_absolute() and (path / 'Data' / 'data').is_dir()
                and (path / '_forever_').is_dir()
                and any(b['product'] == 'wowf' for b in parse_build_info(path / '.build.info'))):
            return path.resolve()
    except OSError:
        pass
    return None


def find_root():
    explicit = os.environ.get('GOLDVEIN_WOW_ROOT')
    for path in ([Path(explicit).expanduser()] if explicit else candidates()):
        root = valid_root(path)
        if root:
            return root
    print('未找到无限服。请先用战网安装并更新无限服，确认目录下有 Data 和 _forever_。')
    while True:
        raw = input('请把魔兽世界文件夹拖到这里或输入完整路径，按回车确认（直接回车退出）\n> ').strip()
        if not raw:
            raise SystemExit(1)
        path = Path(raw.strip('"')).expanduser()
        if os.name != 'nt' and not path.is_dir():
            try:
                parts = shlex.split(raw)
                if len(parts) == 1:
                    path = Path(parts[0]).expanduser()
            except ValueError:
                pass
        root = valid_root(path)
        if root:
            return root
        print('这个路径里没有完整的无限服客户端，请重新选择。')


def install_addons(root):
    dest = root / '_forever_' / 'Interface' / 'AddOns'
    dest.mkdir(parents=True, exist_ok=True)
    for name, files in ADDONS.items():
        target = dest / name
        if target.exists() or target.is_symlink():
            print('已有，保留原插件：', name)
            continue
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            folder = Path(tmp) / name
            folder.mkdir()
            for file in files:
                shutil.copyfile(APP / 'addon' / name / file, folder / file)
            folder.rename(target)
        print('已安装：', target)
    print('请完全退出并重新打开游戏，在角色选择界面启用插件。拍卖行扫描用 /fah，角色导出用 /gv。')


def main(mode):
    os.chdir(APP)
    root = find_root()
    print('无限服客户端：', root)
    CONFIG.parent.mkdir(exist_ok=True)
    CONFIG.write_text(str(root), encoding='utf-8')
    os.environ['GOLDVEIN_WOW_ROOT'] = str(root)
    if mode == 'addons':
        install_addons(root)
        return
    # These modules read GOLDVEIN_WOW_ROOT at import time.
    import build_db
    import server
    from paths import BASE, DB, CLIENT
    print('版本：', build_db.installed_version(root))
    for name in ('ForeverAH', 'GoldveinSync', 'DungeonsForeverProf', 'QuestieDB', 'GearInsight_Forever'):
        if not (CLIENT / 'Interface' / 'AddOns' / name).is_dir():
            print('未检测到可选插件：', name)
    if not DB.is_file() or not DB.stat().st_size:
        print('首次启动，正在从本机客户端提取物品和法术…')
        build_db.build(BASE / 'vendor' / 'wowdb', root)
    port = int(os.environ.get('GOLDVEIN_PORT', '18765'))
    if not 1 <= port <= 65535:
        raise ValueError('无效的 GOLDVEIN_PORT')
    sys.argv = ['server.py', '--port', str(port), '--sync-tips']
    if os.environ.get('GOLDVEIN_NO_BROWSER') != '1':
        sys.argv.append('--open')
    server.main()


if __name__ == '__main__':
    try:
        main(sys.argv[1])
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        print('操作失败：', exc)
        print('请确认已完整解压到可写目录，战网更新已结束，且本机端口没有被其他程序占用。')
        raise
