@echo off
setlocal
cd /d "%~dp0.."
chcp 65001 >nul
set PYTHONUTF8=1
title Story Video Maker - Build MSIX
echo ============================================================
echo   Story Video Maker - Build (PyInstaller + MSIX)
echo ============================================================
echo.

if not exist ".venv\Scripts\python.exe" (
  echo [X] .venv not found. Please run install.bat first.
  pause
  exit /b 1
)

echo [1/3] Installing PyInstaller...
".venv\Scripts\python.exe" -m pip install --upgrade "pyinstaller>=6.10" pyinstaller-hooks-contrib
if errorlevel 1 goto :fail

echo [2/3] Packing the program (5-15 minutes)...
".venv\Scripts\python.exe" -m PyInstaller build\StoryVideoMaker.spec --noconfirm --clean --distpath build\dist --workpath build\work
if errorlevel 1 goto :fail

echo [3/3] Making MSIX...
powershell -NoProfile -ExecutionPolicy Bypass -File "build\make_msix.ps1"
if errorlevel 1 goto :fail

echo.
echo ============================================================
echo   DONE. Files are in build\msix
echo   - *_test.msix  : try it on this PC (run build\install_test.ps1 first time)
echo   - *_store.msix : upload to Microsoft Partner Center
echo   You can also run build\dist\StoryVideoMaker\StoryVideoMaker.exe directly to test.
echo ============================================================
pause
exit /b 0

:fail
echo.
echo ************************************************************
echo   BUILD FAILED. Please screenshot this window for Claude.
echo ************************************************************
pause
exit /b 1
