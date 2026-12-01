@echo off
REM Registriert / installs the PANDA_white J2534 driver (elevates automatically).
net session >nul 2>&1
if %errorlevel% neq 0 (
  powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'"
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0register.ps1"
echo.
echo Fertig. In ODIS / DiagRA-D / Ihrer J2534-Software das Interface "PANDA_white" waehlen.
echo Done. Select the "PANDA_white" interface in ODIS / DiagRA-D / your J2534 software.
pause
