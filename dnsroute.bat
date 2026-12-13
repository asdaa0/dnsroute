@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "ROOT=%~dp0"
rem An install keeps the program under bin\; a checkout has it beside this file. The same
rem test paths.ps1 makes, so the command line works in both without a second copy of anything.
set "BIN=%ROOT%bin\"
if not exist "%BIN%tools\tray.ps1" set "BIN=%ROOT%"
rem the release carries its own python, so this works on a machine with none on PATH
set "PY=python"
if exist "%BIN%vendor\python\python.exe" set "PY=%BIN%vendor\python\python.exe"

if "%~1"=="" goto :usage
if /i "%~1"=="install"   goto :elevated
if /i "%~1"=="uninstall" goto :elevated
if /i "%~1"=="stop"      goto :stop
if /i "%~1"=="start"     goto :start
if /i "%~1"=="status"    goto :status
if /i "%~1"=="apply"     goto :apply
if /i "%~1"=="nettest"   goto :nettest
if /i "%~1"=="speedtest" goto :speedtest
if /i "%~1"=="scope"     goto :scope
if /i "%~1"=="record"    goto :record
if /i "%~1"=="learn"     goto :learn
if /i "%~1"=="test"      goto :test
if /i "%~1"=="update"    goto :update
goto :usage

:usage
echo.
echo   dnsroute - blocked names through encrypted DNS, everything else straight to your ISP
echo.
echo   dnsroute.bat install      one-time setup (asks for admin once)
echo   dnsroute.bat uninstall    remove the program and put your DNS back
echo   dnsroute.bat start        start resolver, watcher and tray
echo   dnsroute.bat stop         stop all three
echo   dnsroute.bat status       one line of state
echo   dnsroute.bat apply        re-sync the routing rules
echo   dnsroute.bat nettest      run the diagnostic [hosts...]
echo   dnsroute.bat speedtest    bypass vs direct timing per domain
echo   dnsroute.bat scope all^|listed  which names go through Cloudflare (applies at once)
echo   dnsroute.bat record on^|off     add newly blocked domains to the list
echo   dnsroute.bat learn      one pass over your browser history, now (off by default)
echo   dnsroute.bat test [domain]    throwaway browser, cold DNS cache, no waiting
echo   dnsroute.bat update [--check] install a newer release (asks for admin once)
echo.
exit /b 0

:elevated
net session >nul 2>&1
if errorlevel 1 (
    echo Requesting administrator rights...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '\"%*\"' -Verb RunAs"
    exit /b 0
)
if /i "%~1"=="install" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%BIN%tools\install.ps1"
) else if /i "%~1"=="uninstall" (
    rem uninstall.ps1, not install.ps1 -Uninstall: the adapter has to be pointed back at
    rem something before the resolver goes, and only uninstall.ps1 does that
    powershell -NoProfile -ExecutionPolicy Bypass -File "%BIN%tools\uninstall.ps1"
)

pause
exit /b 0

:start
rem Routing on, and the adapter back under dnsroute if a stop handed it back to the ISP. The
rem order matters: the resolver first, then the adapter, then the rules - pointing Windows at a
rem resolver that has not started yet is a few seconds of dead DNS.
"%PY%" "%BIN%scripts\config.py" route.dns dnsroute >nul 2>&1
schtasks /run /tn dnsroute-restart >nul 2>&1
set "OWN="
rem dnsowner.py --owner, not python -c: a for /f command string is delimited by single quotes,
rem and the one-liner needed its own (r'...') pair, which ended the command early - cmd then
rem aborted the whole batch with "import was unexpected at this time" before the tray started.
for /f "delims=" %%o in ('""%PY%" "%BIN%scripts\dnsowner.py" --owner"') do set "OWN=%%o"
if /i "%OWN%"=="manual" schtasks /run /tn dnsroute-instant-on >nul 2>&1
schtasks /run /tn dnsroute-watcher >nul 2>&1
schtasks /run /tn dnsroute-tray    >nul 2>&1
schtasks /run /tn dnsroute-apply   >nul 2>&1
rem ping, not timeout: timeout.exe is shadowed by coreutils when this runs from a shell
ping -n 4 127.0.0.1 >nul 2>&1
goto :status

:status
powershell -NoProfile -ExecutionPolicy Bypass -File "%BIN%tools\tray.ps1" -Once
exit /b 0

:apply
schtasks /run /tn dnsroute-apply >nul 2>&1
echo apply requested
exit /b 0

:nettest
rem %* is not affected by shift, so the verb is dropped explicitly
"%PY%" "%BIN%scripts\nettest.py" %2 %3 %4 %5 %6 %7 %8 %9
exit /b %errorlevel%

:test
rem The rules have to be applied before the browser opens, and applying them needs the token the
rem apply task already has - run it and wait, instead of applying here where the write is
rem refused and the "cold cache" test quietly runs against stale rules.
schtasks /run /tn dnsroute-apply >nul 2>&1
powershell -NoProfile -Command "$d=[datetime]::Now.AddSeconds(20); while ((Get-ScheduledTask -TaskName 'dnsroute-apply').State -eq 'Running' -and (Get-Date) -lt $d) { Start-Sleep -Milliseconds 400 }" >nul 2>&1
if "%~2"=="" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%BIN%tools\testbrowser.ps1"
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%BIN%tools\testbrowser.ps1" -Url "https://%~2"
)
exit /b 0

:scope
if /i "%~2"=="all" goto :scope_set
if /i "%~2"=="listed" goto :scope_set
for /f "delims=" %%s in ('""%PY%" "%BIN%scripts\config.py" route.scope"') do (
    if /i "%%s"=="listed" (echo scope: only listed domains) else (echo scope: all domains)
)
exit /b 0

:scope_set
rem No elevation. The setting is a file in %APPDATA%, and the rules are applied by the task that
rem already runs at the highest token - which is exactly what the tray's own scope toggle does.
set "OLD="
for /f "delims=" %%o in ('""%PY%" "%BIN%scripts\config.py" route.scope"') do set "OLD=%%o"
"%PY%" "%BIN%scripts\config.py" route.scope %2 >nul 2>&1
if errorlevel 1 (
    echo could not write the setting
    exit /b 1
)
schtasks /run /tn dnsroute-apply >nul 2>&1
if errorlevel 1 (
    rem a setting that says "listed" with no rules applied is a lie: put the old value back
    if not "%OLD%"=="" "%PY%" "%BIN%scripts\config.py" route.scope %OLD% >nul 2>&1
    echo the apply task could not be started - run: dnsroute.bat apply
    exit /b 1
)
if /i "%~2"=="all" (echo scope: all domains) else (echo scope: only listed domains)
exit /b 0

:stop
rem Pause first. A resolver that stops answering while the adapter still points at it is a DNS
rem black hole, and the keep-alive would fail open within a minute anyway - doing it here is the
rem same outcome, immediately, and with the state file telling the truth afterwards.
"%PY%" "%BIN%scripts\config.py" route.dns cloudflare >nul 2>&1
schtasks /run /tn dnsroute-apply >nul 2>&1
ping -n 5 127.0.0.1 >nul 2>&1
schtasks /end /tn dnsroute-watcher >nul 2>&1
schtasks /end /tn dnsroute-tray >nul 2>&1
schtasks /run /tn dnsroute-stop >nul 2>&1
if errorlevel 1 (
    echo could not reach the stop task - run: sc stop dnsroute
    exit /b 1
)
for /l %%i in (1,1,30) do (
    sc query dnsroute 2>nul | findstr /i "STOPPED" >nul 2>&1 && goto :stop_done
    rem ping, not timeout: timeout.exe is shadowed by coreutils when this runs from a shell
    ping -n 2 127.0.0.1 >nul 2>&1
)
echo the resolver did not stop within 30 seconds - check: sc query dnsroute
exit /b 1
:stop_done
echo stopped, routing paused - dnsroute.bat start puts it back
exit /b 0

:record
if /i "%~2"=="off" (
    "%PY%" "%BIN%scripts\config.py" background.record off >nul
    echo record: off - nothing new is written to the list
) else if /i "%~2"=="on" (
    "%PY%" "%BIN%scripts\config.py" background.record on >nul
    echo record: on - blocked domains are added to the list
) else (
    for /f "delims=" %%r in ('""%PY%" "%BIN%scripts\config.py" background.record"') do (
        if /i "%%r"=="False" (echo record: off) else (echo record: on)
    )
)
exit /b 0

:learn
rem one pass now, whatever background.learn says: the command line is a person asking for it
"%PY%" "%BIN%scripts\learn.py" --force
exit /b %errorlevel%

:speedtest
rem %2 and up are the domain names; the verb is not one of them
"%PY%" "%BIN%scripts\speedtest.py" %2 %3 %4 %5 %6 %7 %8 %9
exit /b %errorlevel%

:update
rem No elevation here: the download needs none, and setup.cmd raises the one prompt itself.
rem update.py runs setup.cmd from the extracted release, so this is the same path an install
rem takes - settings, the list and the tunnels are kept.
"%PY%" "%BIN%scripts\update.py" %2
exit /b %errorlevel%

