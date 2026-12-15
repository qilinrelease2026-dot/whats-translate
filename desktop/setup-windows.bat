@echo off
setlocal
title WhatsTranslate Desktop Shortcuts

echo.
echo ============================================================
echo  WhatsTranslate - Desktop Shortcut Setup  (Windows)
echo ============================================================
echo.
echo  Creates two desktop shortcuts that open WhatsApp Web and
echo  the one-tap voice translator in a clean app window, where the browser
echo  translation extension works. The official WhatsApp desktop
echo  app is NOT supported by browser extensions.
echo.

rem ---- Change this if your gateway runs on another address ----
set "GATEWAY=http://127.0.0.1:8765"

rem ---- Find Chrome or Edge ----
set "BROWSER="
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "BROWSER=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not defined BROWSER if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set "BROWSER=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not defined BROWSER if exist "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe" set "BROWSER=%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"
if not defined BROWSER if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" set "BROWSER=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
if not defined BROWSER if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" set "BROWSER=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not defined BROWSER if exist "%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe" set "BROWSER=%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"

if not defined BROWSER (
  echo  [ERROR] Chrome or Edge not found.
  echo  Install Chrome or Edge first, then run this script again.
  echo.
  pause
  exit /b 1
)
echo  Browser found: %BROWSER%
echo.

rem ---- Desktop folder ----
set "DESKTOP=%USERPROFILE%\Desktop"
if not exist "%DESKTOP%" set "DESKTOP=%USERPROFILE%\OneDrive\Desktop"
if not exist "%DESKTOP%" (
  echo  [ERROR] Desktop folder not found.
  pause
  exit /b 1
)

echo  Creating shortcuts on: %DESKTOP%
echo.

call :mk "WhatsApp Work" "https://web.whatsapp.com"
call :mk "WhatsTranslate Voice" "%GATEWAY%/m"

echo.
echo ============================================================
echo  Done. Next steps:
echo   1. In Chrome/Edge, install the WhatsTranslate extension.
echo   2. Open web.whatsapp.com and scan the QR code once.
echo   3. From now on use the new "WhatsApp Work" desktop icon.
echo ============================================================
echo.
pause
exit /b 0

:mk
set "NAME=%~1"
set "URL=%~2"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $sc = $ws.CreateShortcut('%DESKTOP%\%NAME%.lnk'); $sc.TargetPath = '%BROWSER%'; $sc.Arguments = '--app=%URL%'; $sc.Description = 'WhatsTranslate'; $sc.Save()"
if errorlevel 1 (
  echo  [FAIL] %NAME%
) else (
  echo  [OK] %NAME%.lnk
)
exit /b 0
