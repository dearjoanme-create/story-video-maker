@echo off
rem 有問題時用這個啟動：會多開一個黑色視窗顯示錯誤訊息，介面也可以按 F12 檢查。
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set HF_HUB_DISABLE_SYMLINKS_WARNING=1
".venv\Scripts\python.exe" -X utf8 engine\app.py --debug
pause
