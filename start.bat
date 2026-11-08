@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python not found. Please install Python 3.8+ first.
  pause
  exit /b 1
)

python -c "import flask, requests" >nul 2>nul
if errorlevel 1 (
  echo Installing dependencies...
  python -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Install failed. Run manually: pip install -r requirements.txt
    pause
    exit /b 1
  )
)

echo Starting MydirAdmin (DNS 53 + proxy 80 + admin 8050)...
echo Administrator privileges are required for ports 53 and 80.
python server.py
pause
