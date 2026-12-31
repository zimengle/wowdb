"""Local WeType add-on manager. Only Windows needs a separate companion."""
import ctypes
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from paths import BASE, CLIENT

SOURCE = BASE / 'voice'
ADDON = BASE / 'addon' / 'WeTypeChat'
FILES = ('WeTypeChat.lua', 'WeTypeChat.toc', 'Bindings.xml')
# Upgrade only complete, unmodified releases.
V34 = {
    'WeTypeChat.lua': 'e30a2b15278c48a68a7c44414d2ba531597fa63e26f17bbb953f02dca3bcbd7a',
    'WeTypeChat.toc': '1644fa0b683fd6863a20ff145c6772ab006fa6730dbb448d2f123e0976389713',
    'Bindings.xml': 'bfdad9931394837a467e09dc2bd38835fcd4deb44524d709425c440200d26489',
}
PREVIOUS = {
    '3.4': V34,
    '3.6.2': {
        'Bindings.xml': V34['Bindings.xml'],
        'WeTypeChat.lua': '413c5d9ab71a845432c3c75ef15478e4b4a629be3bc148135362b3725cfb83a7',
        'WeTypeChat.toc': 'e9eae1134dd493dc35478f8ca583b757861b2c097f363864f71944d859c2b434',
    },
    '3.6.1': {
        'Bindings.xml': V34['Bindings.xml'],
        'WeTypeChat.lua': 'dbd4ee58398fbae8b66b6ebd60c41b6c227be8bfb9fcec3c930ea8ede854a2a6',
        'WeTypeChat.toc': '1035f44c77d565b5d5aef446e5e15502163645bd83d3a6c75c146ffff6ce9302',
    },
    '3.6.0': {
        'Bindings.xml': V34['Bindings.xml'],
        'WeTypeChat.lua': '49d2e3bcc6bc081c8d8abc77a36e35918bedfffb255b8b236e52515a25bef255',
        'WeTypeChat.toc': '393beb45f4a21db075481611f697efff9d5a9ea65356d66447a425e7279e7e96',
    },
    '3.5.4': {
        'Bindings.xml': V34['Bindings.xml'],
        'WeTypeChat.lua': '3769636fa0f521773218a4258361299e678b5b3334d7f97f22cb7a9c7b7ef28c',
        'WeTypeChat.toc': '9f6b223d23560658de51dc2dee2b4cce7043ebc96aa768baf8a0edd21cd98aab',
    },
    '3.5.3': {
        'Bindings.xml': V34['Bindings.xml'],
        'WeTypeChat.lua': 'e3d97bfeae760973ee79f367d21e0113d33d0c4b24bfe5f352295b320971dfd3',
        'WeTypeChat.toc': '6cf963a5a8ae7fa8af1d2ae8caf83568a3534fa465f79295d296a0a25ce6ef06',
    },
    '3.5.2': {
        'Bindings.xml': V34['Bindings.xml'],
        'WeTypeChat.lua': '77196e5924b33194e2ca04cd49d83eb4c1b6237c78ad035cfc267aed3dca950b',
        'WeTypeChat.toc': '0de0c602ddd96853ecc66fbe3f333b76a17664e6359aa5b9fd1e9faa810ed4f8',
    },
    '3.5.1': {
        'Bindings.xml': V34['Bindings.xml'],
        'WeTypeChat.lua': '6c3e0a406e99d8f8d36cc980a1b5d1b4323eeae3f68802e94fc2f03fc474bce7',
        'WeTypeChat.toc': 'f0a27f33c774bfe1ed401ea50969f8f5fe2e6564f3b5c073c722c3c6b2087797',
    },
    '3.5': {
        'Bindings.xml': V34['Bindings.xml'],
        'WeTypeChat.lua': '74c0d7f6fafb7cec6f13fde46e7becb391bc7235bfa7730045b3b0b3b800c8ee',
        'WeTypeChat.toc': '19065745b6829254de287ed010e00cbbdbe6a33615169d3bc28e26734abdfda2',
    },
}
HOME = Path(os.environ.get('LOCALAPPDATA', '')) / 'WoWWeType'
EXE = HOME / 'WoWWeType.exe'
LINK = Path(os.environ.get('APPDATA', '')) / 'Microsoft/Windows/Start Menu/Programs/Startup/魔兽语音快聊.lnk'
LOCK = threading.Lock()
ACTIONS = ('install', 'start', 'pause', 'resume', 'login-on', 'login-off')


def _pause(change=None):
    """A missing event means this session has no managed tray process."""
    from ctypes import wintypes as wt
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenEventW.argtypes = (wt.DWORD, wt.BOOL, wt.LPCWSTR)
    kernel.OpenEventW.restype = wt.HANDLE
    event = kernel.OpenEventW(0x100000 | (2 if change is not None else 0), False,
                              r'Local\GoldveinWeTypePaused')
    if not event:
        return None
    handle = wt.HANDLE(event)
    try:
        if change is not None:
            op = kernel.SetEvent if change else kernel.ResetEvent
            if not op(handle):
                raise ctypes.WinError(ctypes.get_last_error())
        return kernel.WaitForSingleObject(handle, 0) == 0
    finally:
        kernel.CloseHandle(handle)


def _signature():
    return sha256((SOURCE / 'Voice.cs').read_bytes().replace(b'\r\n', b'\n')
                  + (SOURCE / 'Voice.ico').read_bytes()).hexdigest()


def _managed():
    try:
        expected = (HOME / 'build.txt').read_text(encoding='ascii').split()
        return (expected == [_signature(), sha256(EXE.read_bytes()).hexdigest()]
                and Path((HOME / 'game.txt').read_text(encoding='utf-8').strip()) == CLIENT / 'Wow.exe')
    except (OSError, UnicodeError):
        return False


def _addon_ok(dest):
    return all((dest / f).is_file() and (dest / f).read_bytes().replace(b'\r\n', b'\n')
               == (ADDON / f).read_bytes().replace(b'\r\n', b'\n') for f in FILES)


def _previous_version(dest):
    if not dest.is_dir() or dest.is_symlink() or {p.name for p in dest.iterdir()} != set(FILES):
        return None
    hashes = {}
    for name in FILES:
        path = dest / name
        if path.is_symlink() or not path.is_file():
            return None
        hashes[name] = sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
    return next((v for v, expected in PREVIOUS.items() if hashes == expected), None)


def _install_addon(dest):
    if _addon_ok(dest):
        return False
    upgrade = _previous_version(dest)
    if dest.is_symlink() or (dest.exists() and not upgrade and (not dest.is_dir() or any(dest.iterdir()))):
        raise ValueError('发现不同版本的 WeTypeChat，已保留原文件。请先备份并移出旧目录。')
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / 'WeTypeChat'
        stage.mkdir()
        for name in FILES:
            shutil.copyfile(ADDON / name, stage / name)
        if upgrade:
            # Keep backups out of AddOns, including after a successful update.
            backup = Path(tempfile.mkdtemp(prefix=f'WeTypeChat-{upgrade}-', dir=dest.parent.parent)) / dest.name
            dest.rename(backup)
            try:
                stage.rename(dest)
            except OSError:
                backup.rename(dest)
                raise
        else:
            if dest.is_dir() and not any(dest.iterdir()):
                dest.rmdir()
            stage.rename(dest)
    return True


def _mac_wetype():
    return any((root / 'Input Methods/WeType.app/Contents/MacOS/WeType').is_file()
               for root in (Path('/Library'), Path.home() / 'Library'))


def _mac_ptt():
    """Read only the active push-to-talk entries. Never modify WeType's MMKV."""
    path = Path.home() / 'Library/Application Support/WeType/mmkv/wetype.settings'
    try:
        with path.open('rb') as stream:
            size = int.from_bytes(stream.read(4), 'little')
            if not 0 < size <= 1024 * 1024:
                return None
            data = stream.read(size)
        if len(data) != size:
            return None
        pos = 0

        def varint():
            nonlocal pos
            value = 0
            for shift in range(0, 35, 7):
                byte = data[pos]
                pos += 1
                value |= (byte & 127) << shift
                if byte < 128:
                    return value
            raise ValueError

        def field():
            nonlocal pos
            length = varint()
            pos += length
            if pos > size:
                raise ValueError
            return data[pos - length:pos]

        varint()  # MMKV stream header
        enabled = keys = None
        while pos < size:
            key, value = field(), field()
            if key == b'voicePTTHotKey':
                enabled = value
            elif key == b'voicePTTShortcut_keyCodes':
                keys = value
        if enabled == b'\x00':
            return 'off'
        if enabled == b'\x01' and keys and keys[0] == len(keys) - 1:
            return {b'[58,1]': 'option-s', b'[55,1]': 'command-s',
                    b'[61,1]': 'right-option-s'}.get(keys[1:].replace(b' ', b''), 'other')
    except (OSError, ValueError, IndexError):
        pass
    return None


def status():
    if sys.platform == 'darwin':
        dest = CLIENT / 'Interface/AddOns/WeTypeChat'
        return dict(supported=True, platform='macOS', wetype=_mac_wetype(), ptt=_mac_ptt(),
                    game=(CLIENT / 'World of Warcraft.app/Contents/MacOS/World of Warcraft').is_file(),
                    addon=_addon_ok(dest), upgrade=bool(_previous_version(dest)))
    if os.name != 'nt':
        return dict(supported=False)
    paused = _pause()
    return dict(supported=True, installed=_managed(), running=paused is not None,
                paused=bool(paused), login=LINK.is_file(), game=(CLIENT / 'Wow.exe').is_file(),
                addon=_addon_ok(CLIENT / 'Interface/AddOns/WeTypeChat'),
                wetype=(Path.home() / 'AppData/LocalLow/Tencent/WeType/voiceInput').is_dir())


def _build(output):
    win = Path(os.environ['SystemRoot'])
    fx = win / 'Microsoft.NET/Framework64/v4.0.30319'
    refs = [fx / (name + '.dll') for name in (
        'System.Runtime', 'System.Runtime.WindowsRuntime', 'System.Runtime.InteropServices.WindowsRuntime',
        'System.ObjectModel', 'Microsoft.CSharp')]
    refs += [win / 'System32/WinMetadata' / ('Windows.' + name + '.winmd')
             for name in ('Media', 'Foundation', 'Graphics', 'Globalization', 'Storage')]
    if not all(item.is_file() for item in [fx / 'csc.exe', *refs]):
        raise ValueError('缺少 Windows .NET Framework 编译组件或系统媒体组件。')
    cmd = [str(fx / 'csc.exe'), '/nologo', '/utf8output', '/codepage:65001', '/optimize+',
           '/platform:x64', '/target:winexe', '/out:' + str(output),
           '/win32icon:' + str(SOURCE / 'Voice.ico'),
           *('/r:' + str(ref) for ref in refs), str(SOURCE / 'Voice.cs')]
    result = subprocess.run(cmd, capture_output=True, timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise ValueError('语音组件编译失败。' + result.stdout.decode('utf8', 'replace')[:320])


def _install():
    if not (CLIENT / 'Wow.exe').is_file():
        raise ValueError('未找到无限服客户端，请检查金脉的游戏目录。')
    dest = CLIENT / 'Interface/AddOns/WeTypeChat'
    if _managed():
        return _install_addon(dest)
    if _pause() is not None:
        raise ValueError('请先从托盘退出正在运行的语音快聊，再更新。')
    if EXE.exists():
        try:
            recorded = (HOME / 'build.txt').read_text(encoding='ascii').split()
        except (OSError, UnicodeError):
            recorded = []
        if len(recorded) != 2 or recorded[1] != sha256(EXE.read_bytes()).hexdigest():
            raise ValueError('检测到独立版或已修改的程序。请先退出、备份并移出旧程序。')
    HOME.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        stage = Path(tmp)
        exe = stage / EXE.name
        _build(exe)
        (stage / 'game.txt').write_text(str(CLIENT / 'Wow.exe'), encoding='utf-8')
        (stage / 'build.txt').write_text(_signature() + '\n' + sha256(exe.read_bytes()).hexdigest(),
                                         encoding='ascii')
        added = _install_addon(dest)
        for name in (EXE.name, 'game.txt', 'build.txt'):
            (stage / name).replace(HOME / name)
        return added


def _start():
    if _pause() is not None:
        _pause(False)
        return
    subprocess.Popen([str(EXE)], cwd=HOME, creationflags=subprocess.CREATE_NO_WINDOW,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(40):
        time.sleep(.1)
        if _pause() is not None:
            return
    raise ValueError('托盘程序未就绪。若独立版仍在运行，请先退出独立版。')


def control(action):
    if sys.platform == 'darwin':
        if action != 'install':
            raise ValueError('Mac 版在游戏内控制语音快聊。')
        with LOCK:
            before = status()
            if not before['game']:
                raise ValueError('未找到无限服客户端，请检查金脉的游戏目录。')
            changed = _install_addon(CLIENT / 'Interface/AddOns/WeTypeChat')
            return dict(status(), newlyAdded=changed, updated=changed and before['upgrade'])
    if action not in ACTIONS or os.name != 'nt':
        raise ValueError('不支持此操作。')
    with LOCK:
        if action in ('start', 'install') and not (Path.home() / 'AppData/LocalLow/Tencent/WeType/voiceInput').is_dir():
            raise ValueError('请先用微信输入法完成一次语音输入。')
        added = _install() if action == 'install' else False
        if action in ('pause', 'resume'):
            if _pause(action == 'pause') is None:
                raise ValueError('托盘程序未运行。')
        elif not _managed():
            raise ValueError('请先安装语音组件。')
        elif action in ('start', 'install'):
            _start()
        else:
            result = subprocess.run([str(EXE), '--' + action], cwd=HOME, timeout=10,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode or LINK.is_file() != (action == 'login-on'):
                raise ValueError('无法修改登录启动项，请检查同名快捷方式。')
        return dict(status(), newlyAdded=added)
