@echo off
setlocal
cd /d "%~dp0"

if /i "%~1"=="hotspot" goto dependencies
echo Select network mode:
echo   1. Hotspot mode
echo   2. DNS / LAN mode
choice /c 12 /n /m "Choose [1-2]: "
if errorlevel 2 goto lan
set "MODE=hotspot"
goto dependencies

:lan
set "MODE=lan"
goto dependencies

:dependencies
if /i "%~1"=="hotspot" set "MODE=hotspot"
set "PYTHON=%~dp0runtime\python\python.exe"
if not exist "%PYTHON%" (
  set "PYTHON=python"
  where python >nul 2>nul
  if errorlevel 1 (
    echo Python not found. Please install Python 3.8+ first.
    pause
    exit /b 1
  )
)

"%PYTHON%" -c "import flask, requests" >nul 2>nul
if errorlevel 1 (
  echo Installing dependencies...
  "%PYTHON%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Install failed. Check that pip is available for the selected Python.
    pause
    exit /b 1
  )
)

if /i "%MODE%"=="lan" goto server
echo Starting Windows hotspot...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0hotspot.ps1"
if errorlevel 1 (
  echo Hotspot startup failed. Run as administrator and check Wi-Fi adapter support.
  echo For LAN mode, select DNS / LAN mode in start.bat.
  pause
  exit /b 1
)

:server
set "MYDIR_NETWORK_MODE=%MODE%"
echo Starting MydirAdmin (DNS 53 + proxy 80 + admin 8050)...
echo Administrator privileges are required for ports 53 and 80.
"%PYTHON%" server.py
if errorlevel 1 echo Server failed. Check errors above and logs\mydir.log.
pause
