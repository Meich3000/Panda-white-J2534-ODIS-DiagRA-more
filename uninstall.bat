@echo off
REM Entfernt / removes the PANDA_white J2534 driver registration (elevates automatically).
net session >nul 2>&1
if %errorlevel% neq 0 (
  powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'"
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0register.ps1" -Remove
echo.
echo Entfernt. / Removed.
pause
