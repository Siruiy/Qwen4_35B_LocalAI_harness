@echo off
setlocal
set "ROOT=%~dp0"
netstat -ano -p tcp | findstr /R /C:":3000 .*LISTENING" >nul
if errorlevel 1 start "LocalAI Web UI" cmd /k "cd /d "%ROOT%" && python -m agent.web.app --host 127.0.0.1 --port 3000 --workspace "%ROOT%""
timeout /t 3 /nobreak >nul
start "" http://127.0.0.1:3000
