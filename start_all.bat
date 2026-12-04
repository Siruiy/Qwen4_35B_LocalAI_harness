@echo off
setlocal EnableExtensions
set "ROOT=%~dp0"
set "MODEL=%ROOT%models\Qwen4-35B-A3B-GGUF\UD-IQ4_XS\Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf"
set "EXE="
for /r "%ROOT%tools\llama-qwen4-cuda" %%F in (llama-server.exe) do if not defined EXE set "EXE=%%F"
if not defined EXE (echo [ERROR] llama-server.exe not found.& pause & exit /b 1)
if not exist "%MODEL%" (echo [ERROR] Model files are not included. Place both GGUF shards under models\Qwen4-35B-A3B-GGUF\UD-IQ4_XS.& pause & exit /b 1)
netstat -ano -p tcp | findstr /R /C:":8080 .*LISTENING" >nul
if errorlevel 1 start "LocalAI Qwen4 35B" cmd /k ""%EXE%" -m "%MODEL%" -ngl 99 -ncmoe 41 -fa on -ctk q8_0 -ctv q8_0 -c 49152 -np 1 -ot per_layer_token_embd=CPU --alias qwen4-35b --host 127.0.0.1 --port 8080 --jinja"
netstat -ano -p tcp | findstr /R /C:":3000 .*LISTENING" >nul
if errorlevel 1 start "LocalAI Web UI" cmd /k "cd /d "%ROOT%" && python -m agent.web.app --host 127.0.0.1 --port 3000 --workspace "%ROOT%""
timeout /t 8 /nobreak >nul
start "" http://127.0.0.1:3000
