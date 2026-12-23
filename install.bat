@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Faculty Survey - Install and Run
set PORT=8042
set URL=http://127.0.0.1:%PORT%/

echo ============================================
echo   Faculty Survey (Sampad) - Setup
echo ============================================
echo.

rem ---- 1) find Python (3.10+) ----
set PY=
py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1 && set PY=py -3
if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1 && set PY=python
)
if not defined PY (
  echo [ERROR] Python 3.10 or newer was not found.
  echo Install it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during setup, then run this file again.
  pause
  exit /b 1
)
echo [OK] Python found: %PY%

rem ---- 2) virtual environment (recreate if missing or copied from another PC) ----
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import sys" >nul 2>&1
  if errorlevel 1 (
    echo [..] Old virtual environment is broken, recreating...
    rmdir /s /q ".venv"
  )
)
if not exist ".venv\Scripts\python.exe" (
  echo [..] Creating virtual environment...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo [ERROR] Could not create the virtual environment.
    pause
    exit /b 1
  )
)
set VPY=.venv\Scripts\python.exe

rem ---- 3) dependencies ----
echo [..] Installing requirements (first run may take a few minutes)...
"%VPY%" -m pip install --upgrade pip >nul 2>&1
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 (
  echo [ERROR] Installing requirements failed. Check your internet connection.
  pause
  exit /b 1
)

rem ---- 4) .env file ----
if not exist ".env" (
  echo [..] Creating .env ...
  for /f %%i in ('"%VPY%" -c "import secrets;print(secrets.token_urlsafe(50))"') do set SK=%%i
  (
    echo DEBUG=True
    echo SECRET_KEY=%SK%
    echo ALLOWED_HOSTS=localhost,127.0.0.1
  ) > .env
)

rem ---- 5) database ----
set NEWDB=0
if not exist "db.sqlite3" set NEWDB=1
echo [..] Applying database migrations...
"%VPY%" manage.py migrate --noinput
if errorlevel 1 (
  echo [ERROR] Migration failed.
  pause
  exit /b 1
)
if "%NEWDB%"=="1" (
  echo [..] Fresh database: creating school structure...
  "%VPY%" manage.py bootstrap_school --classrooms
  echo.
  echo Create an admin account now:
  "%VPY%" manage.py createsuperuser
)

rem ---- 6) run + open browser ----
echo.
echo [OK] Starting server at %URL%
echo      Keep this window open. Press Ctrl+C to stop the site.
echo.
start "" /min powershell -WindowStyle Hidden -Command "Start-Sleep 4; Start-Process '%URL%'"
"%VPY%" manage.py runserver 127.0.0.1:%PORT%
pause
