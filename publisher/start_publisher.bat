@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python not found. Please install Python 3.8+ and check "Add to PATH".
  pause
  exit /b 1
)
echo Starting publisher, browser will open http://127.0.0.1:8610
python server.py
pause
