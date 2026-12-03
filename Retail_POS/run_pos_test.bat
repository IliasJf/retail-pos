@echo off
rem Opens Retail POS with a separate test database in .\test_data (your real store data is not used).
cd /d "%~dp0"
set RETAIL_POS_DATA_DIR=%~dp0test_data
.venv\Scripts\python main.py
