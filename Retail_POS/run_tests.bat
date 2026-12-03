@echo off
rem Installs the requirements into .venv, runs the automated tests and the Qt screen check.
rem Results are written to test_results.txt. Uses temporary data, never the store database.
cd /d "%~dp0"
del /q test_results.txt test_done.txt 2>nul
set PY=python
where py >nul 2>nul && set PY=py -3
if not exist .venv\Scripts\python.exe %PY% -m venv .venv
echo === Installing requirements === > test_results.txt
.venv\Scripts\python -m pip install --disable-pip-version-check -r requirements.txt pytest >> test_results.txt 2>&1
echo. >> test_results.txt
echo === Python and Qt versions === >> test_results.txt
.venv\Scripts\python -c "import sys, PySide6; print(sys.version); print('PySide6', PySide6.__version__)" >> test_results.txt 2>&1
echo. >> test_results.txt
echo === Automated tests === >> test_results.txt
.venv\Scripts\python -m pytest -q tests >> test_results.txt 2>&1
echo. >> test_results.txt
echo === Qt screen check === >> test_results.txt
set QT_QPA_PLATFORM=offscreen
.venv\Scripts\python tests\qt_smoke.py >> test_results.txt 2>&1
set QT_QPA_PLATFORM=
echo finished > test_done.txt
