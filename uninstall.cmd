@echo off
rem Double-click this to remove dnsroute: stops the service, puts DNS back the way Windows
rem had it, and deletes the install folder. Settings > Apps works the same way.
setlocal
set "SCRIPT=%~dp0bin\tools\uninstall.ps1"
where wt.exe >nul 2>&1
if errorlevel 1 (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"%SCRIPT%\"'"
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process wt.exe -Verb RunAs -ArgumentList '-w -1 new-tab powershell -NoProfile -ExecutionPolicy Bypass -File \"%SCRIPT%\"'"
)
exit /b 0
