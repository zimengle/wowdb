@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
set "mode=%~1"
set "target=x86_64-pc-windows-msvc"
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" set "target=aarch64-pc-windows-msvc"
if /i "%PROCESSOR_ARCHITEW6432%"=="ARM64" set "target=aarch64-pc-windows-msvc"
set "digest="
for /f "tokens=1,2,3" %%A in (packaging\runtimes.txt) do if "%%A"=="%target%" (
    set "digest=%%B"
    set "url=%%C"
)
if not defined digest exit /b 1
set "cache=runtime"
if "%mode%"=="build" set "cache=.build-cache"
if not exist "%cache%" mkdir "%cache%" || exit /b 1
set "archive=%cache%\%digest%.tar.gz"
set "dest=%cache%\python-%digest:~0,16%"
set "py=%dest%\python\python.exe"
if exist "%dest%\.ready" if exist "%py%" goto launch
if not "%mode%"=="build" goto unpack
if exist "%archive%" goto unpack
echo 正在下载 Windows 构建环境...
"%SystemRoot%\System32\curl.exe" -fL --retry 3 -C - "%url%" -o "%archive%.part" || exit /b 1
move /y "%archive%.part" "%archive%" >nul || exit /b 1
:unpack
echo 正在校验并准备便携运行环境...
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "if ((Get-FileHash -LiteralPath $env:archive -Algorithm SHA256).Hash -ne $env:digest) { exit 1 }"
if errorlevel 1 (
    echo 运行环境缺失或损坏，请重新解压发布包。构建者可移走 %archive% 后重试。
    exit /b 1
)
if not exist "%dest%" mkdir "%dest%" || exit /b 1
"%SystemRoot%\System32\tar.exe" -xzf "%archive%" -C "%dest%" || exit /b 1
"%py%" -I -B -c "import sqlite3, zlib, ssl" || exit /b 1
echo ok>"%dest%\.ready"
:launch
if "%mode%"=="build" goto build
"%py%" -E -s -B -X utf8 -u app\deploy.py "%mode%"
exit /b %errorlevel%
:build
"%py%" -E -s -B -X utf8 -u packaging\release.py
exit /b %errorlevel%
