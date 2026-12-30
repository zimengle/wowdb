"""Local Windows management of the optional WeType companion. No chat or audio API."""
import ctypes
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time

from paths import BASE, CLIENT

SOURCE = BASE / 'voice'
ADDON = BASE / 'addon' / 'WeTypeChat'
FILES = ('WeTypeChat.lua', 'WeTypeChat.toc', 'Bindings.xml')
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


def _install_addon(dest):
    if _addon_ok(dest):
        return False
    if dest.exists() and any(dest.iterdir()):
        raise ValueError('发现不同版本的 WeTypeChat，已保留原文件。请先备份并移出旧目录。')
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / 'WeTypeChat'
        stage.mkdir()
        for name in FILES:
            shutil.copyfile(ADDON / name, stage / name)
        if dest.is_dir() and not any(dest.iterdir()):
            dest.rmdir()
        stage.rename(dest)
    return True


def status():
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
