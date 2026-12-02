@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m streamlit run ui\learn.py --server.address localhost --browser.gatherUsageStats false
if errorlevel 1 pause
