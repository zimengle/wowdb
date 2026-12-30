"""Build both portable archives from the checkout, never from the local game or user data."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import os
import subprocess
import tempfile
import zipfile

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
CACHE = ROOT / '.build-cache'
DIST = ROOT / 'dist'
MODULES = """ah_prices assistant atlas build_db character creatures enchants encyclopedia engine export halls
             importer item_prices keybinds leveling market paths raid_guides raid_prices server sync_tips t05 update_raid_prices voice_chat wow3d""".split()
BACKEND = '__init__ casc_reader db2_parser detector exporter schema'.split()
PAGES = 'atlas char db gear history keybinds leveling raids talents tooltip voice'.split()
FILES = (
    [f'{name}.py' for name in MODULES]
    + [f'vendor/wowdb/backend/{name}.py' for name in BACKEND]
    + [f'web/{name}.{ext}' for name in PAGES for ext in ('css', 'js')]
    + ['web/app.js', 'web/wow3d.js', 'web/index.html', 'web/style.css', 'web/logo.svg',
       'trainer_services.json', 'npc_displays.json', 'addon/GoldveinSync/GoldveinSync.lua', 'addon/GoldveinSync/GoldveinSync.toc',
       'addon/GoldveinTips/GoldveinTips.lua', 'addon/GoldveinTips/GoldveinTips.toc',
       'addon/ForeverAH/ForeverAH.lua', 'addon/ForeverAH/ForeverAH.toc',
       'addon/ForeverAH/Snapshot.lua', 'addon/ForeverAH/Panel.lua']
)
PLATFORMS = {'macOS': ('apple-darwin', 'command'), 'Windows': ('pc-windows-msvc', 'cmd')}


def read_source(path):
    # Refuse symlinks, including an unexpected link to a SavedVariables file.
    if path.resolve() != path or not path.is_file():
        raise ValueError(f'缺少文件或文件是链接：{path}')
    data = path.read_bytes()
    if path.suffix == '.ico':
        return data
    data = data.replace(b'\r\n', b'\n')
    if path.suffix == '.py':
        compile(data, path.name, 'exec')
    if path.name == 'ForeverAH.lua' and not data.startswith(b'local addon, ns = ...'):
        raise ValueError('ForeverAH.lua 必须是插件源码，请勿打包账号存档。')
    return data


def runtime(row):
    name, digest, url = row
    output = CACHE / (digest + '.tar.gz')
    if not output.is_file():
        print('正在下载', name, flush=True)
        partial = output.with_suffix('.part')
        curl = Path(os.environ['SystemRoot']) / 'System32' / 'curl.exe' if os.name == 'nt' else '/usr/bin/curl'
        subprocess.run([str(curl), '-fsSL', '--retry', '3', '--connect-timeout', '30',
                        '-C', '-', '-o', str(partial), url], check=True)
        if sha256(partial.read_bytes()).hexdigest() != digest:
            raise ValueError(f'{name} 下载校验失败，请移走 {partial} 后重试')
        partial.replace(output)
    data = output.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f'{name} 缓存校验失败，请移走 {output} 后重试')
    print('校验通过', name, flush=True)
    return data


def launcher(ext, mode):
    if ext == 'command':
        return ('#!/bin/zsh\ncd -- "${0:A:h}" || exit 1\n'
                f'exec /bin/zsh packaging/run.command {mode}\n').encode()
    return ('@echo off\nsetlocal\npushd "%~dp0" || exit /b 1\n'
            f'call packaging\\run.cmd {mode}\n'
            'set "rc=%errorlevel%"\npopd\n'
            + ('pause\n' if mode == 'addons' else 'if not "%rc%"=="0" pause\n')
            + 'exit /b %rc%\n').encode()


def package(platform, rows, output):
    suffix, ext = PLATFORMS[platform]
    selected = [r for r in rows if r[0].endswith(suffix)]
    if sorted(r[0] for r in selected) != [f'aarch64-{suffix}', f'x86_64-{suffix}']:
        raise ValueError('运行时清单不完整')
    files = {'app/' + name: read_source(ROOT / name) for name in FILES}
    for name in ('Bindings.xml', 'WeTypeChat.lua', 'WeTypeChat.toc'):
        files['app/addon/WeTypeChat/' + name] = read_source(ROOT / 'addon/WeTypeChat' / name)
    if platform == 'Windows':
        for name in ('voice/Voice.cs', 'voice/Voice.ico'):
            files['app/' + name] = read_source(ROOT / name)
    files['app/deploy.py'] = read_source(TOOLS / 'deploy.py')
    files['packaging/run.' + ext] = read_source(TOOLS / ('run.' + ext))
    files['packaging/runtimes.txt'] = ''.join(' '.join(row) + '\n' for row in selected).encode()
    files['Start.' + ext] = launcher(ext, 'start')
    files['Install-Addons.' + ext] = launcher(ext, 'addons')
    files['使用说明.txt'] = read_source(TOOLS / 'guide.txt').replace(b'{ext}', ext.encode())
    files['NOTICE.txt'] = read_source(TOOLS / 'NOTICE.txt')
    for row in selected:
        files['runtime/' + row[1] + '.tar.gz'] = runtime(row)
    with zipfile.ZipFile(output, 'w') as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo('Goldvein/' + name)
            info.create_system = 3
            info.external_attr = (0o100755 if name.endswith('.command') else 0o100644) << 16
            if name.endswith('.cmd'):
                data = data.replace(b'\n', b'\r\n')
            if not name.endswith('.tar.gz'):
                info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    with zipfile.ZipFile(output) as archive:
        bad = archive.testzip()
        if bad:
            raise ValueError(f'压缩包校验失败：{bad}')


def main():
    CACHE.mkdir(exist_ok=True)
    DIST.mkdir(exist_ok=True)
    rows = [line.split() for line in (TOOLS / 'runtimes.txt').read_text(encoding='ascii').splitlines()]
    with tempfile.TemporaryDirectory(dir=DIST) as temp:
        outputs = [Path(temp) / f'Goldvein-{platform}.zip' for platform in PLATFORMS]
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(package, platform, rows, path) for platform, path in zip(PLATFORMS, outputs)]
            for job in jobs:
                job.result()
        sums = Path(temp) / 'SHA256SUMS.txt'
        sums.write_bytes(''.join(f'{sha256(p.read_bytes()).hexdigest()}  {p.name}\n' for p in outputs).encode())
        for path in [*outputs, sums]:
            path.replace(DIST / path.name)
    print('构建完成，可直接把对应系统的 ZIP 发给朋友：', DIST)


if __name__ == '__main__':
    main()
