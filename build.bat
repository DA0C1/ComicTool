@echo off
REM ============================================================
REM  MangaKit - Build Script (v3.7.0)
REM  Usage : build.bat
REM  Output: dist\mangakit.exe (onefile, no console)
REM  Note  : must use an official CPython with tkinter.
REM          conda python breaks packaging (_tkinter DLL load failed).
REM ============================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

REM --- locate python: prefer PYEXE env, then official 3.13/3.12/3.11 installs ---
if not defined PYEXE (
  for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
  ) do (
    if exist %%P if not defined PYEXE set "PYEXE=%%~P"
  )
)
if not defined PYEXE (
  echo [ERROR] no official python found; set PYEXE=^<path^> and rerun
  exit /b 1
)
echo [0/4] python = %PYEXE%
"%PYEXE%" -c "import tkinter" || (echo [ERROR] this python lacks tkinter & exit /b 1)

echo [1/4] self-test...
"%PYEXE%" comic_downloader_gui.py --self-test
if errorlevel 1 (echo [ERROR] self-test failed & exit /b 1)

echo [2/4] smoke-test...
"%PYEXE%" comic_downloader_gui.py --smoke-test
if errorlevel 1 (echo [ERROR] smoke-test failed & exit /b 1)

echo [3/4] PyInstaller packaging...
"%PYEXE%" -m PyInstaller --noconfirm --clean mangakit.spec
if errorlevel 1 (echo [ERROR] packaging failed & exit /b 1)

echo [4/4] verify exe...
if not exist "dist\mangakit.exe" (echo [ERROR] dist\mangakit.exe missing & exit /b 1)
for %%F in ("dist\mangakit.exe") do echo      OK %%~zF bytes  %%~tF
echo BUILD OK: dist\mangakit.exe
endlocal
