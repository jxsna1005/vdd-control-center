@echo off
if exist "%LOCALAPPDATA%\Programs\Python312\pythonw.exe" (
  start "" "%LOCALAPPDATA%\Programs\Python312\pythonw.exe" "%~dp0vdd_control_center.py"
) else (
  start "" pythonw "%~dp0vdd_control_center.py"
)
