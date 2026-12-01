@echo off
setlocal
set "VBS_PATH=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\PhoneActivityCloudSync.vbs"
if exist "%VBS_PATH%" (
    del /f /q "%VBS_PATH%"
    echo Removed startup auto-sync shortcut: %VBS_PATH%
) else (
    echo Startup auto-sync shortcut was not installed.
)
pause
endlocal
