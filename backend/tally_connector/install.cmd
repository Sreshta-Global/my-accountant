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
echo Paste the connector key (right-click to paste), then press Enter.
set /p "KEY=If the connector is already installed, just press Enter to keep its key: "
if "%KEY%"=="" if not exist "%ProgramData%\MyAccountantTally\config.json" (
  echo No key entered. Nothing was installed.
  pause
  exit /b 1
)
set "TALLYURL="
set /p "TALLYURL=Tally address - just press Enter if Tally runs on this PC (else e.g. http://192.168.1.20:9000): "
if "%TALLYURL%"=="" set "TALLYURL=http://localhost:9000"
echo.
echo Allow My Accountant to POST entries into Tally (for example bills you approve and post)?
echo Answer N to keep it read only. You can run this installer again later to change it.
set "WRITES="
set /p "WRITES=Allow posting into Tally? (Y/N, Enter = N): "
set "FLAG="
if /i "%WRITES%"=="Y" set "FLAG=-AllowWrites"
if /i "%WRITES%"=="YES" set "FLAG=-AllowWrites"
echo.
echo Close Tally's port to other PCs? Tally asks no company password on that port, so without this any office PC
echo could read the companies open in Tally here. The connector on this PC keeps working.
set "LOCK="
set /p "LOCK=Close Tally's port to other PCs? (Y/N, Enter = Y): "
set "LOCKFLAG=-LockPort"
if /i "%LOCK%"=="N" set "LOCKFLAG="
if /i "%LOCK%"=="NO" set "LOCKFLAG="
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Key "%KEY%" -TallyUrl "%TALLYURL%" %FLAG% %LOCKFLAG%
echo.
pause
