@echo off
rem Double-click to set up JARVIS on Windows. Add  -Autostart  to also start it at login.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\install-windows.ps1" %*
pause
