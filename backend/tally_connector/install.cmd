@echo off
rem Double-click this file to install the My Accountant Tally connector.
rem It asks Windows for administrator rights, asks for the connector key, and keeps the window open at the end.
net session >nul 2>&1
if errorlevel 1 (
  powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'"
  exit /b
)
cd /d "%~dp0"
echo.
echo My Accountant - Tally connector installer
echo.
set "KEY="
set /p "KEY=Paste the connector key (right-click to paste), then press Enter: "
if "%KEY%"=="" (
  echo No key entered. Nothing was installed.
  pause
  exit /b 1
)
set "TALLYURL="
set /p "TALLYURL=Tally address - just press Enter if Tally runs on this PC (else e.g. http://192.168.1.20:9000): "
if "%TALLYURL%"=="" set "TALLYURL=http://localhost:9000"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Key "%KEY%" -TallyUrl "%TALLYURL%"
echo.
pause
