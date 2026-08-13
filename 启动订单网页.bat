@echo off
setlocal
cd /d "%~dp0"

start "" http://127.0.0.1:8000
echo Starting the order web app...
echo Your browser will open: http://127.0.0.1:8000
echo Keep this window open. Press Ctrl+C to stop.
echo.
python web_app.py
pause
