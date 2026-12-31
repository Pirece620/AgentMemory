@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -B -X utf8 setup_codex.py install
if errorlevel 1 echo Failed. Check Python 3.11+ and the messages above.
pause
