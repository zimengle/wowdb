@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -Command "Start-Process -WindowStyle Hidden -FilePath (Get-Command python.exe).Source -WorkingDirectory (Get-Location).Path -ArgumentList '-X','utf8','-u','server.py','--tailscale'"
if errorlevel 1 pause
