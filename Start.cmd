@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
python -X utf8 server.py --open --tailscale --sync-tips
if errorlevel 1 pause
