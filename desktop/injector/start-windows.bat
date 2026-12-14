@echo off
setlocal
title WhatsTranslate - Official WhatsApp Desktop Injector (Windows)

echo.
echo ============================================================
echo  WhatsTranslate - Official WhatsApp Desktop (Windows)
echo ============================================================
echo.
echo  The Windows WhatsApp app is web-based, so we can attach the
echo  translation script through its official debug port.
echo  Requires Node.js 22+ installed. No app files are modified.
echo.

where node >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Node.js not found. Install Node.js 22+ from nodejs.org
  echo         Then run this again. Or use the PWA method instead
  echo         (see desktop\README.zh-CN.md).
  echo.
  pause
  exit /b 1
)

set "WA_EXE="
if exist "%LOCALAPPDATA%\WhatsApp\WhatsApp.exe" set "WA_EXE=%LOCALAPPDATA%\WhatsApp\WhatsApp.exe"
if exist "%ProgramFiles%\WhatsApp\WhatsApp.exe" set "WA_EXE=%ProgramFiles%\WhatsApp\WhatsApp.exe"

if not defined WA_EXE (
  echo [ERROR] Official WhatsApp Desktop not found.
  echo         Install it from Microsoft Store first, or use PWA method.
  echo.
  pause
  exit /b 1
)

echo  WhatsApp: %WA_EXE%
echo.
echo  Starting WhatsApp with debug port 9222 ...
start "" "%WA_EXE%" --remote-debugging-port=9222

echo  Waiting for app to open (scan QR if asked), then injecting...
echo  (You can re-run this script any time to re-inject.)
echo.
timeout /t 8 /nobreak >nul

node "%~dp0inject.js"
if errorlevel 1 (
  echo.
  echo [TIP] If injection failed: make sure WhatsApp is fully open and
  echo       logged in, then close it and run this script again.
  echo       A debug port can only attach to one app instance at a time.
)

echo.
pause
exit /b 0
