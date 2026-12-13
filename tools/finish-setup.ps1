# tools/finish-setup.ps1 - one elevated pass that (re)registers the background tasks,
# starts them and prints a report. Idempotent; safe to re-run.
# -ParentStart carries setup.ps1's start time so every line in the window is on one clock
# instead of restarting at 0.0s when this script is called.
param([string]$ParentStart)
. (Join-Path $PSScriptRoot "paths.ps1")
. (Join-Path $PSScriptRoot "console.ps1")
$Log    = Join-Path $Data "logs\finish.log"
# The release carries its own python, so the background tasks must use that one: a path into
# the machine that built the release does not exist on anyone else's PC.
$Bundled  = Join-Path $Bin "vendor\python\python.exe"
$BundledW = Join-Path $Bin "vendor\python\pythonw.exe"
$Python   = if (Test-Path $Bundled) { $Bundled } else { Join-Path $env:USERPROFILE ".local\bin\python.exe" }

$script:T0 = if ($ParentStart) { [datetime]::Parse($ParentStart) } else { Get-Date }
$script:StepNo = 0

function Say($m) {
    Show-Line $m
    Add-Content -Path $Log -Value ((Get-Date -Format "HH:mm:ss") + "  " + $m)
}

function Detail($m) {
    Add-Content -Path $Log -Value ((Get-Date -Format "yyyy-MM-dd HH:mm:ss") + "   " + $m)
}


function Ok($m) {
    Show-Ok $m
    Add-Content -Path $Log -Value ((Get-Date -Format "HH:mm:ss") + "  " + $m)
}

# Waits for a condition instead of sleeping a fixed time: the setup finishes as soon as the
# thing it is waiting for is actually ready, and still gives up eventually.
function Wait-Until([scriptblock]$test, [int]$seconds, [int]$pollMs = 200) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        try { if (& $test) { return $true } } catch { }
        Start-Sleep -Milliseconds $pollMs
    }
    return $false
}

function Test-WatcherHeartbeat([datetime]$since) {
    $hb = Join-Path $Data "state\watcher.json"
    if (-not (Test-Path $hb)) { return $false }
    return ((Get-Item $hb).LastWriteTime -ge $since)
}

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "needs admin"; exit 1
}

# pythonw.exe: same interpreter, no console window. A console app started from a task
# flashes a terminal in the user's session, which is exactly what must not happen.
$Pythonw = if (Test-Path $BundledW) { $BundledW } else { Join-Path (Split-Path $Python) "pythonw.exe" }
try {
    $base = (& $Python -c "import sys; print(sys.base_prefix)" 2>$null | Select-Object -First 1)
    if ($base) { $c = Join-Path $base.Trim() "pythonw.exe"; if (Test-Path $c) { $Pythonw = $c } }
} catch { }
if (-not (Test-Path $Pythonw)) { $Pythonw = $Python }
Set-Content -Path (Join-Path $Data "state\pythonw.txt") -Value $Pythonw -NoNewline
Detail "interpreter: $Pythonw"

$Watcher = Join-Path $Bin "scripts\watcher.py"
$Ensure  = Join-Path $Bin "scripts\ensure.py"
$Apply   = Join-Path $Bin "scripts\apply.py"
$Learn   = Join-Path $Bin "scripts\learn.py"

# stop everything first: a running task cannot be replaced
foreach ($n in @("dnsroute-watcher", "dnsroute-ensure", "dnsroute-apply")) {
    & schtasks.exe /end /tn $n 2>&1 | Out-Null
}
Get-CimInstance Win32_Process |
    Where-Object { $_.Name -like "python*" -and $_.CommandLine -match "(watcher|ensure|apply)\.py" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
[void](Wait-Until { -not (Get-CimInstance Win32_Process |
    Where-Object { $_.Name -like "python*" -and $_.CommandLine -match "(watcher|ensure|apply)\.py" }) } 8)

$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$me  = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest
$userPrincipal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

$jobs = @(
    @{ name = "dnsroute-watcher"; script = $Watcher; principal = $me;
       triggers = @(New-ScheduledTaskTrigger -AtLogOn);
       desc = "Promotes blocked domain names to encrypted DNS as Windows resolves them." },
    @{ name = "dnsroute-apply"; script = $Apply; principal = $me;
       triggers = @(New-ScheduledTaskTrigger -Once -At (Get-Date));
       desc = "On demand: apply or clear the routing rules (called by the tray toggles)." }
)

# A task that did not register is a broken install: the program will look fine until the next
# logon, when the watcher, the tray or the keep-alive is simply not there. Every failure below
# is counted, and the script exits non-zero so setup.ps1 can say so instead of "Installed".
$script:Failed = 0
function Failed([string]$msg) { $script:Failed++; Say $msg }

# the tray is started through wscript so no console or terminal window appears
& schtasks.exe /delete /tn "dnsroute-tray" /f 2>&1 | Out-Null
# pythonw + DETACHED_PROCESS: no console window is created at all, so Windows Terminal
# cannot adopt it and leave a blank tab in the taskbar for the life of the tray
$TrayHost = Join-Path $Bin "scripts\tray_host.py"
# -B on every action: no __pycache__ is written next to the scripts. The program folder is not
# writable by the person any more (see the ACL at the end of install.ps1), so a bytecode write
# there would fail, and a program folder that writes to itself is not a read-only folder.
$trayAction = New-ScheduledTaskAction -Execute $Pythonw -Argument ('-B "' + $TrayHost + '"') -WorkingDirectory $Root
try {
    Register-ScheduledTask -TaskName "dnsroute-tray" -Action $trayAction `
        -Trigger (New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME") `
        -Settings $settings -Principal $userPrincipal `
        -Description "Tray icon showing dnsroute state, with the bypass and scope toggles." -Force | Out-Null
    Detail "dnsroute-tray: registered without a console window"
} catch {
    Failed ("dnsroute-tray: FAILED - $($_.Exception.Message)")
}

foreach ($j in $jobs) {
    & schtasks.exe /delete /tn $j.name /f 2>&1 | Out-Null
    Start-Sleep -Milliseconds 300
    $action = New-ScheduledTaskAction -Execute $Pythonw -Argument ('-B "' + $j.script + '"') -WorkingDirectory $Root
    try {
        Register-ScheduledTask -TaskName $j.name -Action $action -Trigger $j.triggers -Settings $settings `
            -Principal $j.principal -Description $j.desc -Force | Out-Null
        Detail "$($j.name): registered"
    } catch {
        Failed ("$($j.name): FAILED - $($_.Exception.Message)")
    }
}

# The keep-alive and the list-learner run as the person, not as SYSTEM, and that is not a
# detail: SYSTEM has its own %APPDATA%, so a SYSTEM task reads a different dnsroute.toml and
# writes its heartbeat somewhere the tray never looks. Running as the person with highest
# privileges keeps every path the same as the one the tray and the installer use, and the
# scheduler still gives it the elevation without a prompt.
$settingsRep = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew

function Register-Repeating([string]$name, [string]$script, [int]$minutes, [string]$desc) {
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes($minutes) `
        -RepetitionInterval (New-TimeSpan -Minutes $minutes) `
        -RepetitionDuration (New-TimeSpan -Days 3650)
    $action = New-ScheduledTaskAction -Execute $Pythonw -Argument ('-B "' + $script + '"') -WorkingDirectory $Root
    & schtasks.exe /delete /tn $name /f 2>&1 | Out-Null
    try {
        Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settingsRep `
            -Principal $me -Description $desc -Force | Out-Null
        Detail ("{0}: registered, every {1} min, as {2}" -f $name, $minutes, $me.UserId)
    } catch {
        Failed ("{0}: FAILED - {1}" -f $name, $_.Exception.Message)
    }
}

Register-Repeating "dnsroute-ensure" $Ensure 1 "Restarts the resolver and repairs the rules when something stops them."

# learn is off by default: it reads the browser history, so it runs on a timer only when a
# person has asked for it in dnsroute.toml. Either way the command line has it:
# dnsroute.bat learn runs one pass now.
$learnOn = ((& $Python (Join-Path $Bin "scripts\config.py") background.learn 2>$null | Out-String).Trim() -eq "True")
if ($learnOn) {
    Register-Repeating "dnsroute-learn" $Learn 15 "Reads browser history and adds the blocked names in it to the list."
} else {
    & schtasks.exe /delete /tn "dnsroute-learn" /f 2>&1 | Out-Null
    Detail "dnsroute-learn: not registered (background.learn is off; run dnsroute.bat learn for one pass)"
}

# the resolver's own start button, which the tray's Restart item runs: sc.exe as the user with
# the highest token, so it starts the service without a UAC prompt
$restartAction = New-ScheduledTaskAction -Execute "sc.exe" -Argument "start dnsroute" -WorkingDirectory $Root
& schtasks.exe /delete /tn "dnsroute-restart" /f 2>&1 | Out-Null
try {
    Register-ScheduledTask -TaskName "dnsroute-restart" -Action $restartAction `
        -Trigger (New-ScheduledTaskTrigger -Once -At (Get-Date)) -Settings $settingsRep `
        -Principal $me -Description "On demand: start the resolver service if it stopped." -Force | Out-Null
    Detail "dnsroute-restart: registered"
} catch { Failed ("dnsroute-restart: FAILED - " + $_.Exception.Message) }

# the resolver's stop button, the same shape as the start one: sc.exe as the user at the highest
# token, so `dnsroute.bat stop` stops the service without asking for a UAC prompt
$stopAction = New-ScheduledTaskAction -Execute "sc.exe" -Argument "stop dnsroute" -WorkingDirectory $Root
& schtasks.exe /delete /tn "dnsroute-stop" /f 2>&1 | Out-Null
try {
    Register-ScheduledTask -TaskName "dnsroute-stop" -Action $stopAction `
        -Trigger (New-ScheduledTaskTrigger -Once -At (Get-Date)) -Settings $settingsRep `
        -Principal $me -Description "On demand: stop the resolver service." -Force | Out-Null
    Detail "dnsroute-stop: registered"
} catch { Failed ("dnsroute-stop: FAILED - " + $_.Exception.Message) }

# learn is a setting with a default, not something an upgrade sets: the old SYSTEM task goes,
# and a person who turned learn off keeps it off
& schtasks.exe /delete /tn "dnsroute-preflight" /f 2>&1 | Out-Null
Detail "learn: left as the settings file has it"

# instant mode needs admin to change adapter DNS, so it runs through its own tasks
$Instant = Join-Path $Bin "scripts\instant.py"
foreach ($pair in @(@("dnsroute-instant-on", "on"), @("dnsroute-instant-off", "off"))) {
    & schtasks.exe /delete /tn $pair[0] /f 2>&1 | Out-Null
    $arg = '"' + $Instant + '" ' + $pair[1]
    # as the logged-on user with the highest token, so the tray can trigger it without
    # a UAC prompt; a SYSTEM task cannot be started by a standard user at all
    $made = & schtasks.exe /create /tn $pair[0] /tr ('"' + $Pythonw + '" ' + $arg) /sc once /st 00:00 /ru "$env:USERDOMAIN\$env:USERNAME" /rl HIGHEST /f 2>&1
    $exists = (& schtasks.exe /query /tn $pair[0] 2>&1 | Out-String)
    if ($exists -match [regex]::Escape($pair[0])) { Detail ($pair[0] + ": registered") }
    else { Failed ("  " + $pair[0] + ": FAILED - " + (($made -join " ") -replace "\s+", " ")) }
}
Detail "instant tasks: done"

# exactly one watcher: stop strays (a SYSTEM one cannot be killed by the user) then start it
Show-Break
Say "Watching Windows for DNS changes, so a VPN or a new network cannot quietly undo this."
& (Join-Path $Bin "tools\watchers.ps1") -Stop | Out-Null
$started = Get-Date
& schtasks.exe /run /tn "dnsroute-watcher" | Out-Null
$beat = Wait-Until { Test-WatcherHeartbeat $started } 20
$watchCount = @(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'scripts[\\/]watch[a-z]*\.py' }).Count
Detail ("watcher processes: " + $watchCount + $(if ($beat) { ", heartbeat ok" } else { ", no heartbeat yet" }))

$taskCount = @(Get-ScheduledTask | Where-Object { $_.TaskName -like "dnsroute*" }).Count
Detail ("tasks registered: " + $taskCount)
foreach ($l in (& schtasks.exe /query /fo table | Select-String "dnsroute")) { Detail ("  " + $l.ToString().Trim()) }

Say "Putting the tray icon in the notification area."
& schtasks.exe /run /tn "dnsroute-tray" | Out-Null
$pidFile = Join-Path $Data "state\tray.pid"
$trayUp = Wait-Until {
    if (-not (Test-Path $pidFile)) { return $false }
    $p = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    return ($p -and (Get-Process -Id ([int]$p) -ErrorAction SilentlyContinue))
} 20
if ($trayUp) { Detail ("tray pid " + ((Get-Content $pidFile | Select-Object -First 1).Trim())) }
else { Say "tray did not start - see logs\tray-events.log" }   # a failure stays on screen

Say "Sending the domains on your list to the encrypted resolver."
& $Python $Ensure
Detail ("ensure.py exit: " + $LASTEXITCODE)

$r = Resolve-DnsName discord.com -Type A -ErrorAction SilentlyContinue
$ips = @($r | Where-Object { $_.IPAddress } | ForEach-Object { $_.IPAddress })
Detail ("discord.com -> " + ($ips -join ","))
$ruleCount = (Get-DnsClientNrptRule | Where-Object { $_.Comment -eq "dnsroute" }).Count
Detail ("nrpt rules: " + $ruleCount)

& sc.exe failure dnsroute reset= 86400 actions= restart/5000/restart/10000/restart/30000 | Out-Null
& sc.exe failureflag dnsroute 1 | Out-Null
$f = (& sc.exe qfailure dnsroute | Out-String) -replace "\s+", " "
Detail ("service recovery: " + $f)

$hb = Join-Path $Data "state\watcher.json"
if (Test-Path $hb) { Detail ("watcher: " + ((Get-Content $hb -Raw) -replace "\s+", " ")) } else { Detail "watcher: no heartbeat" }
$ist = & $Python (Join-Path $Bin "scripts\instant.py") status 2>&1 | Out-String
Detail ("instant: " + (($ist -replace "\s+", " ").Trim()))

if ($ruleCount -eq 0) { Say "no routing rules were added - the list may be empty" }
elseif (-not $ips) { Say ("$ruleCount rules, but discord.com did not answer") }
else {
    # The same owner answer the tray shows and apply.py acts on, so the last line of the
    # install cannot describe a state the machine is not in.
    $own = $null
    try {
        $rawOwn = (& $Python (Join-Path $Bin "scripts\dnsowner.py") 2>$null | Out-String).Trim()
        if ($rawOwn) { $own = $rawOwn | ConvertFrom-Json }
    } catch { }
    Detail ("owner: " + ($rawOwn -replace "\s+", " "))

    if ($own -and $own.owner -eq "manual") {
        Show-Break
        Ok ("Ready. DNS on " + $own.adapter + " is still " + (@($own.static) -join ", ") + " because it was set by hand, so only the " + $ruleCount + " domains on your list go through dnsroute. The tray menu can take DNS over.")
    } elseif ($own -and $own.owner -eq "vpn") {
        Show-Break
        Ok ("Ready. " + $own.vpn + " is keeping its own DNS, so only the " + $ruleCount + " domains on your list go through dnsroute.")
    } else {
        Show-Break
        Ok ("Ready. Windows sends every lookup to dnsroute now, and discord.com answers " + $ips[0] + ".")
    }
}

$total = [math]::Round(((Get-Date) - $script:T0).TotalSeconds, 1)
Detail ("--- finish-setup done in " + $total + "s ---")

if ($script:Failed -gt 0) {
    # setup.ps1 reads this and says the install did not complete, instead of "Installed ... it
    # starts by itself at every logon" while a task is missing
    Show-Break
    Show-Fail ("Incomplete: " + $script:Failed + " step(s) failed. The logs are in " + (Join-Path $Data "logs") + ".")
    exit 1
}
exit 0
