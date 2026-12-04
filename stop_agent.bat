@echo off
setlocal
set "SCRIPT=%~dp0tools\stop_agent_services.ps1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%"
if errorlevel 1 (echo Stop failed. See message above.& pause & exit /b 1)
echo LocalAI services stopped.
pause
