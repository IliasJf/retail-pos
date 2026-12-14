@echo off
rem Renders the frames of the README demo video into ..\docs\demo_frames using a temporary demo database.
cd /d "%~dp0"
.venv\Scripts\python tests\make_demo_frames.py > demo_frames_log.txt 2>&1
echo finished >> demo_frames_log.txt
