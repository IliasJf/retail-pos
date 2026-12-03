@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-server.txt
.venv\Scripts\python -m uvicorn server.api:app --host 0.0.0.0 --port 8000
pause
