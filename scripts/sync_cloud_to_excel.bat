@echo off
setlocal
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found. Creating .venv...
    python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

set "CLOUD_URL="
for /f "usebackq delims=" %%i in (`".venv\Scripts\python.exe" -c "from backend.config import load_config; print(load_config().cloud_url or '')"`) do set "CLOUD_URL=%%i"

if "%CLOUD_URL%"=="" (
    set /p CLOUD_URL="Enter your 24/7 Cloudflare Worker URL (e.g. https://phone-activity-logger.xxx.workers.dev): "
    set /p CLOUD_KEY="Enter your Cloudflare Worker API Key: "
    ".venv\Scripts\python.exe" scripts\laptop_cloud_sync.py --url "%CLOUD_URL%" --api-key "%CLOUD_KEY%" --interval 60
) else (
    echo Syncing from %CLOUD_URL% every 60 seconds...
    ".venv\Scripts\python.exe" scripts\laptop_cloud_sync.py --interval 60
)
endlocal
