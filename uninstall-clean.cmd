@echo off
rem Double-click this to remove dnsroute AND everything it kept: the settings, the domain list,
rem the tunnels, the logs and every registry entry the installer wrote. There is no undo, so it
rem asks once and only "y" goes ahead.
rem
rem uninstall.cmd is the ordinary removal: it leaves your settings, list and tunnels in place.
setlocal
set "SCRIPT=%~dp0bin\tools\uninstall.ps1"
if not exist "%SCRIPT%" set "SCRIPT=%~dp0tools\uninstall.ps1"
if not exist "%SCRIPT%" (
    echo uninstall-clean.cmd: cannot find tools\uninstall.ps1 next to this file.
    pause
    exit /b 1
)

echo.
echo This removes dnsroute completely: program, service, tasks, routing rules, settings,
echo your domain list, the tunnels, the logs and the registry entries.
echo.
choice /c yn /n /m "Continue? [y/n] "
if errorlevel 2 exit /b 0

where wt.exe >nul 2>&1
if errorlevel 1 (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"%SCRIPT%\" -Clean -Yes'"
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process wt.exe -Verb RunAs -ArgumentList '-w -1 new-tab powershell -NoProfile -ExecutionPolicy Bypass -File \"%SCRIPT%\" -Clean -Yes'"
)
exit /b 0
