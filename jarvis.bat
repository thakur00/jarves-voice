@echo off
rem Launch JARVIS on Windows. Pass --text to type instead of talk.
rem If JARVIS ever crashes it is restarted automatically (quitting normally or Ctrl+C stops it).
setlocal EnableDelayedExpansion
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

if not exist ".venv\Scripts\python.exe" (
  echo JARVIS isn't installed yet. Double-click install-windows.bat first.
  pause
  exit /b 1
)

rem Start the AI brain in Docker if it isn't running (needs Docker Desktop open)
where docker >nul 2>&1
if !errorlevel!==0 (
  set COMPOSE=-f docker-compose.yml
  if exist ".jarvis-compose" set /p COMPOSE=<".jarvis-compose"
  docker compose !COMPOSE! up -d >nul 2>&1 || echo Docker isn't running: open Docker Desktop so JARVIS can think.
)

set restarts=0
:loop
".venv\Scripts\python.exe" -m jarvis.main %*
set code=!errorlevel!
if !code!==0 exit /b 0
echo %* | find "--text" >nul && exit /b !code!
set /a restarts+=1
echo JARVIS stopped unexpectedly (code !code!), restarting (!restarts!)...
if !restarts! geq 10 (
  echo Too many crashes, giving up. See %USERPROFILE%\.jarvis\logs\jarvis.log
  pause
  exit /b !code!
)
set JARVIS_RESTARTED=1
timeout /t 2 /nobreak >nul
goto loop
