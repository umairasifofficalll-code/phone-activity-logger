@echo off
setlocal
cd /d "%~dp0.."

set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "VBS_PATH=%STARTUP_DIR%\PhoneActivityCloudSync.vbs"
set "PYW_EXE=%CD%\.venv\Scripts\pythonw.exe"
set "SYNC_SCRIPT=%CD%\scripts\laptop_cloud_sync.py"

if not exist "%PYW_EXE%" (
    echo Creating .venv first...
    python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

(
    echo Set WshShell = CreateObject("WScript.Shell"^)
    echo WshShell.CurrentDirectory = "%CD%"
    echo WshShell.Run """%PYW_EXE%"" ""%SYNC_SCRIPT%"" --interval 60", 0, False
) > "%VBS_PATH%"

echo Installed silent startup auto-sync at:
echo   %VBS_PATH%
echo Starting background sync now...
wscript.exe "%VBS_PATH%"
echo Done! Whenever your laptop turns on, Phone_Activity_Log.xlsx will auto-update from the 24/7 cloud.
pause
endlocal
