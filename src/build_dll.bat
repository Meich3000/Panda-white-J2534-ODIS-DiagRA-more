@echo off
REM Baut / builds panda_j2534.dll (32-bit) in den Repo-Hauptordner / into the repo root.
REM Bevorzugt TinyCC (src\tcc\tcc.exe), sonst MSVC (cl) aus einer x86-Developer-Eingabeaufforderung.
REM Danach / afterwards:  python src\undecorate_exports.py panda_j2534.dll
setlocal
set HERE=%~dp0
set OUT=%HERE%..\panda_j2534.dll
set TCC=%HERE%tcc\tcc.exe

if exist "%TCC%" (
  echo [build] TinyCC: %TCC%
  "%TCC%" -m32 -shared "%HERE%panda_j2534.c" -o "%OUT%" -lws2_32
  goto done
)

where cl >nul 2>nul
if %ERRORLEVEL%==0 (
  echo [build] MSVC cl  ^(x86-Prompt noetig / x86 prompt required^)
  cl /nologo /LD /MT "%HERE%panda_j2534.c" ws2_32.lib /link /DEF:"%HERE%panda_j2534.def" /OUT:"%OUT%"
  goto done
)

echo [build] FEHLER / ERROR: kein Compiler gefunden / no compiler found.
echo         TinyCC 0.9.27 nach src\tcc\ entpacken oder / or unpack TinyCC 0.9.27 to src\tcc\ or
echo         dieses Skript aus einer "x86 Native Tools Command Prompt" starten / run from an x86 Native Tools prompt.
exit /b 1

:done
if exist "%OUT%" ( echo [build] OK: %OUT% ) else ( echo [build] DLL nicht erzeugt / not built & exit /b 1 )
endlocal
