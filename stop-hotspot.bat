@echo off
setlocal
cd /d "%~dp0"
title MydirAdmin - Stop hotspot

echo Stopping Windows hotspot...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0hotspot-stop.ps1"
set "RC=%ERRORLEVEL%"

if "%RC%"=="0" goto off
if "%RC%"=="2" goto needadmin
echo.
echo Failed to stop the hotspot (exit %RC%).
echo Run as administrator, or check that the Wi-Fi adapter is enabled.
goto end

:off
echo.
echo Hotspot is off.
goto end

:needadmin
echo.
echo Administrator privileges are required to stop the hotspot.
echo Right-click stop-hotspot.bat and choose "Run as administrator".
goto end

:end
rem Pass /nopause when calling from another script.
if /i not "%~1"=="/nopause" pause
exit /b %RC%
