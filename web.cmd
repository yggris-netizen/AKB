@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" scripts\serve_web.py
if errorlevel 1 pause
