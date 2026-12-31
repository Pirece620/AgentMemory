@echo off
cd /d "%~dp0"
python -B -X utf8 Optional\activity.pyw
if errorlevel 1 pause
