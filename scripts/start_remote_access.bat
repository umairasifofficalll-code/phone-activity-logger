@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_remote_access.ps1"
pause
endlocal
