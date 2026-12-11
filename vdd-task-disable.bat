@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0vdd_admin.ps1" -Action disable -LogPath "%~dp0vdd_task.log" >> "%~dp0vdd_task_run.log" 2>&1
echo EXIT=%ERRORLEVEL%>> "%~dp0vdd_task_run.log"
