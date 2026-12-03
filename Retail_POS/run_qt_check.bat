@echo off
rem Runs only the Qt screen check (after run_tests.bat has installed everything). Output: qt_results.txt
cd /d "%~dp0"
del /q qt_results.txt qt_done.txt 2>nul
set QT_QPA_PLATFORM=offscreen
.venv\Scripts\python tests\qt_smoke.py > qt_results.txt 2>&1
set QT_QPA_PLATFORM=
echo finished > qt_done.txt
