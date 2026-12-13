@echo off
rem Double-click this. One elevation prompt, then it installs and starts running.
rem Windows Terminal is used when it is available, because a bare PowerShell console looks
rem like a DOS box; the window stays open until Enter so the result can be read.
rem The script path is passed as one quoted argument: a separate element in the list loses
rem everything after the first space, so "New folder" would never run.
setlocal
rem An install keeps the program under bin\; a checkout has it beside this file.
set "BIN=%~dp0bin\"
if not exist "%BIN%tools\setup.ps1" set "BIN=%~dp0"
set "SCRIPT=%BIN%tools\setup.ps1"
where wt.exe >nul 2>&1
if errorlevel 1 (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"%SCRIPT%\"'"
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process wt.exe -Verb RunAs -ArgumentList '-w -1 new-tab powershell -NoProfile -ExecutionPolicy Bypass -File \"%SCRIPT%\"'"
)
exit /b 0
