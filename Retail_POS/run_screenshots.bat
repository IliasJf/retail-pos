@echo off
rem Renders README screenshots into ..\docs\screenshots using a temporary demo database.
cd /d "%~dp0"
.venv\Scripts\python tests\make_screenshots.py > screenshots_log.txt 2>&1
echo finished >> screenshots_log.txt
