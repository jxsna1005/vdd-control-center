@echo off
cd /d "%~dp0"
title Build VDD Control Center

set "PY=C:\Users\10505\AppData\Local\Programs\Python312\python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" "%~dp0build.py"

echo.
echo Build finished. Check the dist folder.
pause
