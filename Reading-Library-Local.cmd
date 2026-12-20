@echo off
setlocal
cd /d "%~dp0"
set "flag="
if /I "%~1"=="test" set "flag=-Test"
powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -File "%~dp0Reading-Library-Local.ps1" %flag%
exit /b %errorlevel%

