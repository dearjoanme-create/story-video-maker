@echo off
setlocal
cd /d "%~dp0"
title Story Video Maker - Install
echo ============================================================
echo   Story Video Maker - Install
echo ============================================================
echo.

set "PY="
for %%V in (3.12 3.11 3.10) do (
  if not defined PY (
    py -%%V --version >nul 2>nul && set "PY=py -%%V"
  )
)
if defined PY goto :havepy

echo [1/5] Python 3.10-3.12 not found. Installing Python 3.12 with winget...
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
echo.
echo ------------------------------------------------------------
echo  Python installed. Please CLOSE this window,
echo  then double-click install.bat AGAIN.
echo ------------------------------------------------------------
pause
exit /b

:havepy
echo [1/5] Using: %PY%
%PY% --version

if exist ".venv\Scripts\python.exe" goto :havevenv
echo [2/5] Creating virtual environment (.venv)...
%PY% -m venv .venv
if errorlevel 1 goto :fail
:havevenv
echo [2/5] Virtual environment OK

echo [3/5] Installing packages (this may take 5-15 minutes)...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r engine\requirements.txt
if errorlevel 1 goto :fail

echo [4/5] Self check...
set PYTHONUTF8=1
chcp 65001 >nul
".venv\Scripts\python.exe" engine\selfcheck.py
if errorlevel 1 goto :fail
rem Folder version: keep projects and settings inside this folder
if not exist "portable.txt" echo This folder version keeps projects and settings here.> "portable.txt"
echo [5/5] Creating desktop shortcut...
powershell -NoProfile -ExecutionPolicy Bypass -File "engine\make_shortcut.ps1"
echo.
echo ============================================================
echo   INSTALL COMPLETE. Next time, double-click "Story Video Maker" on your Desktop
echo ============================================================
pause
exit /b 0

:fail
echo.
echo ************************************************************
echo   INSTALL FAILED. Please take a screenshot of this window.
echo ************************************************************
pause
exit /b 1
