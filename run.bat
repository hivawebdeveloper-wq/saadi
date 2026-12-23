@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Faculty Survey - Running
set PORT=8042
if not exist ".venv\Scripts\python.exe" (
  echo Not installed yet. Running install.bat ...
  call install.bat
  exit /b
)
start "" /min powershell -WindowStyle Hidden -Command "Start-Sleep 3; Start-Process 'http://127.0.0.1:%PORT%/'"
".venv\Scripts\python.exe" manage.py runserver 127.0.0.1:%PORT%
pause
