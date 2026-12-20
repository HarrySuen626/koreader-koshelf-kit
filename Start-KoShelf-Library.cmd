@echo off
setlocal
cd /d "%~dp0"
python.exe "%~dp0KoShelf-Archive-Catalog.py"
exit /b %errorlevel%
