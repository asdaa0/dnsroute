# uninstall.ps1 - remove dnsroute and put the network back.
#
# Two shapes, and the difference is only what happens to the data folder:
#
#   uninstall.ps1            the ordinary removal. Keeps dnsroute.toml, blocked-domains.txt and
#                            the tunnel folder: those are the person's, not the program's, so a
#                            reinstall starts where they left off.
#   uninstall.ps1 -Clean     everything. The data folder too, plus every registry key and
#                            leftover the installer ever wrote. For "I want it gone".
#
# Called from Settings > Apps, dnsroute.bat uninstall, or uninstall-clean.cmd.
# Order matters: DNS has to be pointed back at something before the resolver disappears,
# otherwise the machine sits with no resolver for as long as it takes to notice.

param([string]$Root = "", [switch]$Quiet, [switch]$Clean, [switch]$Yes)

. (Join-Path $PSScriptRoot "paths.ps1")

$ErrorActionPreference = "Continue"
function Say($m) { if (-not $Quiet) { Write-Host $m } }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { Say "This needs to run as administrator."; exit 1 }

if ($Clean -and -not $Yes) {
    Say "This removes dnsroute completely: the program, the service, the tasks, the routing"
    Say "rules, the settings, your domain list, the tunnels, the logs and the registry entries."
    $answer = Read-Host "Type yes to continue"
    if ($answer -notmatch '^\s*yes\s*$') { Say "nothing was removed"; exit 1 }
}

Say "stopping the tray"
$pidFile = Join-Path $Data "state\tray.pid"
if (Test-Path $pidFile) {
    $tp = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    # the file is in a folder this user can write, and this script is elevated: a pid has to be
    # a number before it becomes an argument to Stop-Process
    if ($tp -and $tp.Trim() -match '^\d+$') { Stop-Process -Id ([int]$tp.Trim()) -Force -ErrorAction SilentlyContinue }
}

Say "stopping scheduled tasks"
# every name this project has ever registered, including the ones older versions used, so a
# half-finished upgrade cannot leave a task behind pointing at a folder that is gone
foreach ($t in @("dnsroute-watcher","dnsroute-tray","dnsroute-ensure","dnsroute-apply","dnsroute-restart",
                 "dnsroute-stop","dnsroute-learn","dnsroute-preflight",
                 "dnsroute-instant-on","dnsroute-instant-off")) {
    & schtasks.exe /end /tn $t 2>&1 | Out-Null
    & schtasks.exe /delete /tn $t /f 2>&1 | Out-Null
}

Say "restoring DNS on the adapter"
# the bundled interpreter first: a release install has no python on PATH, and without this the
# hand-set DNS instant.py recorded was never restored - the adapter fell back to DHCP instead
$py = Join-Path $Bin "vendor\python\python.exe"
if (-not (Test-Path $py)) { $py = (Get-Command python -ErrorAction SilentlyContinue).Source }
if ($py -and (Test-Path (Join-Path $Bin "scripts\instant.py"))) {
    & $py (Join-Path $Bin "scripts\instant.py") restore 2>&1 | Out-Null
}
# whatever instant.py could not undo, put back to DHCP so the machine is never left
# pointing at a resolver that is about to be removed
foreach ($a in Get-DnsClientServerAddress -AddressFamily IPv4) {
    if (($a.ServerAddresses -contains "127.0.0.1") -or
        ($a.ServerAddresses -contains "1.1.1.1" -and $a.ServerAddresses -contains "1.0.0.1")) {
        Set-DnsClientServerAddress -InterfaceIndex $a.InterfaceIndex -ResetServerAddresses -ErrorAction SilentlyContinue
        Say ("  adapter " + $a.InterfaceIndex + " back to automatic")
    }
}

Say "removing NRPT rules"
# Two families: the rules this program owns (Comment = dnsroute) and anything else pointing a
# namespace at 127.0.0.1 - the probe rules from tools\probe-suffix.ps1 are the second kind, and
# leaving them behind means names routed to a resolver that no longer exists.
$rules = @(Get-DnsClientNrptRule | Where-Object {
    $_.Comment -eq "dnsroute" -or (@($_.NameServers) -contains "127.0.0.1")
})
foreach ($r in $rules) { $r | Remove-DnsClientNrptRule -Force -ErrorAction SilentlyContinue }
ipconfig /flushdns | Out-Null
Say ("  " + $rules.Count + " rule(s) removed")

Say "removing the resolver service"
& sc.exe stop dnsroute 2>&1 | Out-Null
# wait for it to actually stop: deleting a running service fails with 1072, and a fixed two
# seconds was both slower than needed and sometimes not enough
$deadline = (Get-Date).AddSeconds(15)
while ((Get-Date) -lt $deadline) {
    $s = Get-Service dnsroute -ErrorAction SilentlyContinue
    if (-not $s -or $s.Status -eq "Stopped") { break }
    Start-Sleep -Milliseconds 250
}
& sc.exe delete dnsroute 2>&1 | Out-Null

Say "removing the Settings > Apps entry, the shortcut and any App Paths entry"
Remove-Item "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\dnsroute" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs\dnsroute") -Recurse -Force -ErrorAction SilentlyContinue
foreach ($hive in @("HKLM:", "HKCU:")) {
    Remove-Item ($hive + "\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\dnsroute.bat") -Recurse -Force -ErrorAction SilentlyContinue
}
# a PATH entry, if a version ever added one: only the entries naming dnsroute go
foreach ($scope in @("Machine", "User")) {
    $p = [Environment]::GetEnvironmentVariable("Path", $scope)
    if ($p) {
        $parts = $p -split ';' | Where-Object { $_ -and ($_ -notmatch 'dnsroute') }
        $new = ($parts -join ';')
        if ($new -ne $p) { [Environment]::SetEnvironmentVariable("Path", $new, $scope) }
    }
}

Say "deleting the program"
# the script lives inside the folder it deletes, so hand the last step to a detached shell
$cmd = 'ping -n 3 127.0.0.1 >nul & rmdir /s /q "' + $Root + '"'
Start-Process -FilePath "$env:SystemRoot\System32\cmd.exe" -ArgumentList "/c $cmd" -WindowStyle Hidden

# A Program Files install from before the move is a second copy; leaving it behind would leave
# a whole second program folder with no service and no tasks.
$oldHome = Join-Path $env:ProgramFiles "dnsroute"
if ((Test-Path $oldHome) -and ($oldHome.TrimEnd("\") -ne $Root.TrimEnd("\"))) {
    $cmd2 = 'ping -n 3 127.0.0.1 >nul & rmdir /s /q "' + $oldHome + '"'
    Start-Process -FilePath "$env:SystemRoot\System32\cmd.exe" -ArgumentList "/c $cmd2" -WindowStyle Hidden
    Say ("  removed the old copy in " + $oldHome)
}

if ($Clean) {
    Say "removing everything in the data folder"
    Remove-Item $Data -Recurse -Force -ErrorAction SilentlyContinue
    if (Test-Path $Data) {
        Say ("  could not remove all of " + $Data + " - close anything using it and try again")
    }
    if (-not $Quiet) {
        Write-Host ""
        Write-Host "dnsroute is gone: program, service, tasks, rules, settings, list, tunnels, logs, registry entries."
        Write-Host "DNS is back to what Windows had before it was installed."
    }
    exit 0
}

# What was written about this machine goes with the program; what the person chose stays, so
# a reinstall starts where they left off. Those are the only two things in the folder that
# are not theirs.
Say "clearing logs and state, keeping your settings, list and tunnels"
foreach ($d in @((Join-Path $Data "logs"), (Join-Path $Data "state"))) {
    Remove-Item $d -Recurse -Force -ErrorAction SilentlyContinue
}
# the settings backup and any half-written temp file are not settings
Remove-Item (Join-Path $Data "dnsroute.toml.previous") -Force -ErrorAction SilentlyContinue
Get-ChildItem $Data -Filter "dnsroute.toml.tmp-*" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
$kept = @()
foreach ($f in @("dnsroute.toml", "blocked-domains.txt")) {
    if (Test-Path (Join-Path $Data $f)) { $kept += $f }
}
if (Test-Path (Join-Path $Data "vpn")) {
    $n = @(Get-ChildItem (Join-Path $Data "vpn") -Filter *.conf -ErrorAction SilentlyContinue).Count
    if ($n) { $kept += ("vpn" + [char]92 + " (" + $n + " config" + $(if ($n -eq 1) { "" } else { "s" }) + ")") }
}

if (-not $Quiet) {
    Write-Host ""
    Write-Host "dnsroute removed. DNS is back to what Windows had before it was installed."
    if ($kept.Count) {
        Write-Host ("kept in " + $Data + ": " + ($kept -join ", "))
        Write-Host "run uninstall-clean.cmd to remove those too"
    }
}
