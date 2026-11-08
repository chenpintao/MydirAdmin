@echo off
setlocal
cd /d "%~dp0"

echo Starting Windows Mobile Hotspot...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0hotspot.ps1"
if errorlevel 1 (
  echo.
  echo Failed to start hotspot automatically.
  echo Please turn on Mobile Hotspot manually in Windows Settings, then run start.bat.
  pause
  exit /b 1
)

echo Hotspot is ready. Starting MydirAdmin...
call "%~dp0start.bat"
