@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "engine\make_shortcut.ps1"
pause
