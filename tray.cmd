@echo off
setlocal EnableExtensions
rem Double-click when the tray icon is missing - most often after the menu's "Stop everything
rem and exit", which pauses routing and leaves the icon gone. Starting the tray is the whole
rem fix: on launch it clears a pause left by an earlier session and re-applies the rules.
rem dnsroute.bat start is the full verb (resolver, watcher, tray, apply) for when more is down.
rem No elevation: the task runs as you, and the tray's own menu is where the elevated work lives.

schtasks /run /tn dnsroute-tray >nul 2>&1
if errorlevel 1 goto :no_task

rem two seconds, so the window does not vanish before the icon has appeared
ping -n 3 127.0.0.1 >nul 2>&1
echo   tray started - look for the bird beside the clock
exit /b 0

:no_task
echo.
echo   The dnsroute-tray task is not there, or could not be started.
echo   Not installed yet?   run setup.cmd
echo   Installed?           run dnsroute.bat start - it reports what it finds
echo.
pause
exit /b 1
