@echo off
setlocal
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found. Creating .venv and installing packages...
    python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

start "" http://127.0.0.1:8765
echo Starting Phone Activity Logger on http://127.0.0.1:8765 ...
".venv\Scripts\python.exe" -m uvicorn backend.app:app --host 0.0.0.0 --port 8765
endlocal
