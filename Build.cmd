@echo off
setlocal
pushd "%~dp0" || exit /b 1
call packaging\run.cmd build
if errorlevel 1 goto failed
popd
pause
exit /b 0
:failed
popd
pause
exit /b 1
