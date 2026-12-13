# setup.ps1 - install dnsroute under the user's profile (AppData\Local\Programs\dnsroute).
#
# Run by setup.cmd, which handles the elevation prompt. Everything lives in one directory
# afterwards, so the folder this was extracted from can be deleted.

# Per-user, like every other app that does not need to be shared: no Program Files, no
# administrator-only folder, and the same place Chrome or VS Code install to per user.
param([string]$Dest = (Join-Path $env:LOCALAPPDATA "Programs\dnsroute"), [switch]$CopyOnly, [switch]$Quiet)

$ErrorActionPreference = "Stop"
# how a line reads in this window: wrapped, timed, one step per paragraph
. (Join-Path $PSScriptRoot "console.ps1")
# this file sits in bin\tools\, the payload is the folder above bin\ (the source tree keeps
# it in tools\, so the name of the parent is what decides)
$Source = Split-Path -Parent $PSScriptRoot
if ((Split-Path -Leaf $Source) -ieq "bin") { $Source = Split-Path -Parent $Source }

# A checkout has scripts\ and tools\ beside this file, not under bin\, so there is no payload
# layout to copy: the release zip is what installs, and it is built from here. Saying so is
# better than copying half a folder and failing at the first bin\tools path.
if (-not (Test-Path (Join-Path $Source "bin"))) {
    Say "This is a development checkout, not a release, so there is nothing in bin\ to install."
    Stop-WithFailure "Build one and run setup.cmd from the zip:  python tools\build-release.py"
}
$Version = (Get-Content (Join-Path (Join-Path $Source "bin") "VERSION") -ErrorAction SilentlyContinue | Select-Object -First 1)
if (-not $Version) { $Version = "0.0.0" }

# everything this script does is also written to logs\setup.log: an installer that fails on
# someone else's machine is only debuggable if it left a trace there
$Data = Join-Path ([Environment]::GetFolderPath("ApplicationData")) "dnsroute"
$SetupLog = Join-Path $Data "logs\setup.log"
if (-not $script:T0) { $script:T0 = Get-Date }
# The window is for a person reading it: the time of day, then a sentence saying what
# happened and what it means. The log file gets the same line plus everything Detail() prints,
# which is the part worth having when a stranger's install goes wrong.
function Say($m) {
    Show-Line $m
    try { Add-Content -Path $SetupLog -Value ((Get-Date -Format "HH:mm:ss") + "  " + $m) -ErrorAction Stop } catch { }
}
# the last line of a successful run
function Ok($m) {
    Show-Ok $m
    try { Add-Content -Path $SetupLog -Value ((Get-Date -Format "HH:mm:ss") + "  " + $m) -ErrorAction Stop } catch { }
}
function Detail($m) {
    try { Add-Content -Path $SetupLog -Value ((Get-Date -Format "yyyy-MM-dd HH:mm:ss") + "   " + $m) -ErrorAction Stop } catch { }
}

# Log rotation: the three install-time logs are rewritten by every install, so each one rolls
# at the start of the next. Three dated copies per log, plus the live file - enough to see what
# the last few installs did, without a folder that grows for the life of the machine.
function Roll-Logs {
    $dir = Join-Path $Data "logs"
    if (-not (Test-Path $dir)) { return }
    foreach ($name in @("setup.log", "install.log", "finish.log")) {
        $live = Join-Path $dir $name
        if (-not (Test-Path $live)) { continue }
        if ((Get-Item $live).Length -eq 0) { continue }
        $stem = [IO.Path]::GetFileNameWithoutExtension($name)
        $stamp = (Get-Item $live).LastWriteTime.ToString("yyyy-MM-dd-HHmmss")
        $dated = Join-Path $dir ("{0}-{1}.log" -f $stem, $stamp)
        try { Move-Item $live $dated -Force -ErrorAction Stop } catch { continue }
        Get-ChildItem $dir -Filter ("{0}-*.log" -f $stem) -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            Select-Object -Skip 3 |
            Remove-Item -Force -ErrorAction SilentlyContinue
    }
}
Roll-Logs

# A failure that closes the window is a failure nobody can read: name it, name the log, wait.
function Stop-WithFailure($m) {
    Show-Break
    Show-Fail $m
    Show-Next ("The log is " + $SetupLog)
    if (-not $Quiet) { Read-Host "Press Enter to close" | Out-Null }
    exit 1
}

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { Say "This needs to run as administrator - use setup.cmd."; exit 1 }

# Native tools (schtasks, sc, robocopy) write normal messages to stderr, and with "Stop" the
# first one - ending a task that does not exist yet on a fresh machine - becomes a fatal
# error before anything is installed. Every step below is checked explicitly instead.
$ErrorActionPreference = "Continue"

# the release carries its own python, so there is nothing to install first
$py = Join-Path $Source "bin\vendor\python\python.exe"
if (Test-Path $py) {
    Detail ("python: bundled " + (& $py -c "import sys; print(sys.version.split()[0])"))
} else {
    $py = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $py) { Say "This copy is missing vendor\python and no python is on PATH."; exit 1 }
    Detail ("python: " + (& $py -c "import sys; print(sys.version.split()[0])"))
}

# --- upgrade in place -------------------------------------------------------------
# A previous version is upgraded, not duplicated: settings, the domain list and the logs are
# kept, everything that ships is replaced, and anything the old layout left behind is
# removed so the folder does not grow two sets of installers.
# the version lives under bin\ now; an install from before that kept it at the top
$prevFile = if (Test-Path (Join-Path $Dest "bin\VERSION")) { Join-Path $Dest "bin\VERSION" } else { Join-Path $Dest "VERSION" }
$previous = (Get-Content $prevFile -ErrorAction SilentlyContinue | Select-Object -First 1)
if ($previous) {
    Say ("Upgrading dnsroute " + $previous + " to " + $Version + ", in " + $Dest + ".")
    if ($previous -eq $Version) { Detail "same version: reinstalling over it" }
} else {
    New-Item -ItemType Directory -Force (Join-Path $Data "logs") -ErrorAction SilentlyContinue | Out-Null
    Say ("Installing dnsroute " + $Version + " into " + $Dest + ".")
}

# Everything holding a file open in $Dest has to go first. The tray is the important one:
# it holds a named mutex, so a second copy would start and exit silently, and the old code
# would keep running behind the new files.
function Stop-OldInstall {
    $pidFile = Join-Path $Data "state\tray.pid"
    if (Test-Path $pidFile) {
        $tp = Get-Content $pidFile -ErrorAction SilentlyContinue
        if ($tp -and $tp -match "^\d+$") { Stop-Process -Id ([int]$tp) -Force -ErrorAction SilentlyContinue }
        Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    }
    $svc = Get-Service dnsroute -ErrorAction SilentlyContinue
    if ($svc -and $svc.Status -ne "Stopped") { & sc.exe stop dnsroute 2>&1 | Out-Null }
    foreach ($n in @("dnsroute-watcher","dnsroute-tray","dnsroute-ensure","dnsroute-apply","dnsroute-restart","dnsroute-stop")) {
        if (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) {
            & schtasks.exe /end /tn $n 2>&1 | Out-Null
        }
    }
    # The tray may be running from somewhere else entirely (a development checkout, or the
    # folder the last install came from) and still holds the one-instance mutex, so match it
    # by what it runs rather than by where it lives. pythonw.exe cannot be replaced while it
    # is loaded either, and a half-copied vendor\python is worse than a stopped install.
    #
    # ...but only this program's tray. A bare `-File*tray.ps1*` also matched every other
    # project on the machine that keeps a tray under that name: measured, it stopped one at
    # every install, and from that project's side it is an unexplained kill with result -1
    # (Stop-Process is TerminateProcess(-1)), no crash and nothing in the event log. The
    # command line has to name this install, or the script has to sit in a dnsroute tree.
    function Test-OurTray([string]$cmdline) {
        if ($cmdline -like "*$Dest*") { return $true }
        $m = [regex]::Match($cmdline, '-File\s+"?([^"]*tray\.ps1)')
        if (-not $m.Success) { return $false }
        # tools\tray.ps1 is under the tree root, or under bin\ in an install
        $root = Split-Path (Split-Path $m.Groups[1].Value -Parent) -Parent
        return [bool]((Test-Path (Join-Path $root "dnsroute.bat")) -or
                      (Test-Path (Join-Path (Split-Path $root -Parent) "dnsroute.bat")))
    }
    Get-CimInstance Win32_Process |
        Where-Object {
            $_.ProcessId -ne $PID -and $_.CommandLine -and (
                (($_.Name -like "powershell*" -or $_.Name -like "pwsh*") -and
                 $_.CommandLine -like "*-File*tray.ps1*" -and (Test-OurTray $_.CommandLine)) -or
                ($_.Name -like "python*" -and $_.CommandLine -like "*dnsroute*") -or
                $_.CommandLine -like "*$Dest*"
            )
        } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 1200
}
Stop-OldInstall

New-Item -ItemType Directory -Force $Dest | Out-Null

# the resolver config ships, but a hand-edited one is worth keeping
$oldToml = Join-Path $Dest "bin\dnscrypt-proxy.toml"
$newToml = Join-Path $Source "bin\dnscrypt-proxy.toml"
if ((Test-Path $oldToml) -and (Test-Path $newToml) -and
    ((Get-FileHash $oldToml).Hash -ne (Get-FileHash $newToml).Hash)) {
    # in the data folder, not beside the program: the program folder is not writable by the
    # person once install.ps1 has set its ACL, and a backup they cannot reach is not a backup
    $keepDir = Join-Path $env:APPDATA "dnsroute"
    New-Item -ItemType Directory -Force $keepDir | Out-Null
    $bak = Join-Path $keepDir ("dnscrypt-proxy.toml.kept-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
    Copy-Item $oldToml $bak -Force
    Say ("kept the edited config as " + $bak)
}

# Copy-Item copies a directory *into* an existing directory of the same name, which turns
# tools\ into tools\tools\ on an upgrade. robocopy merges instead, retries a file that is
# briefly in use, and leaves state and logs alone because they are never in the payload.
$skip = @("logs", "state", "releases", ".git", "__pycache__")
function Copy-Payload {
    $rc = @($Source, $Dest, "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:2", "/W:1",
            "/XF", "dnsroute.toml", "dnsroute.ini", "/XD")
    foreach ($d in $skip) { $rc += (Join-Path $Source $d) }
    & robocopy.exe @rc | Out-Null
    if ($LASTEXITCODE -ge 8) { throw ("robocopy failed with code " + $LASTEXITCODE) }
    $global:LASTEXITCODE = 0
}
try {
    Copy-Payload
} catch {
    Say ("a file was in use (" + $_.Exception.Message.Split([char]10)[0] + "), stopping again and retrying")
    Stop-OldInstall
    Copy-Payload
}
foreach ($d in @($Data, (Join-Path $Data "logs"), (Join-Path $Data "state"))) {
    New-Item -ItemType Directory -Force $d | Out-Null
}

# files that existed only in the old layout; leaving them makes the folder look like it has
# two versions of everything
foreach ($stale in @("install.ps1", "setup.ps1", "uninstall.ps1", "ARCHITECTURE.md",
                     "TESTING.md", "learn-candidates.txt")) {
    Remove-Item (Join-Path $Dest $stale) -Force -ErrorAction SilentlyContinue
}
# a folder copied into itself by an older setup: tools\tools, scripts\scripts and so on
foreach ($d in @("tools", "scripts", "docs", "assets", "vendor")) {
    $nested = Join-Path (Join-Path $Dest $d) $d
    if (Test-Path $nested) { Remove-Item $nested -Recurse -Force -ErrorAction SilentlyContinue }
}

# An install from before the bin\ layout keeps its machinery at the top of the folder. Now
# that the same files exist under bin\, the old copies are what would make the folder look
# like two half-versions of one program, so they go.
# An install from before the folders split keeps its settings beside the program. They are
# moved by install.ps1's migrate(); what is left here is the empty shell.
if (Test-Path (Join-Path $Dest "bin")) {
    foreach ($d in @("tools", "scripts", "docs", "assets", "vendor")) {
        Remove-Item (Join-Path $Dest $d) -Recurse -Force -ErrorAction SilentlyContinue
    }
    foreach ($f in @("dnscrypt-proxy.toml", "known_block_ips.txt", "VERSION", "dnsroute.ini")) {
        Remove-Item (Join-Path $Dest $f) -Force -ErrorAction SilentlyContinue
    }
}

if ($CopyOnly) { Say "copy only: nothing was installed"; exit 0 }

Show-Break
Say "Copying the program files into place."
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Dest "bin\tools\install.ps1") -Root $Dest -ParentStart $script:T0.ToString("o")
if ($LASTEXITCODE -ne 0) { Stop-WithFailure "install.ps1 failed - the program was copied, but the resolver and the rules were not set up." }

# --- an older copy in Program Files ---------------------------------------------------
# Program Files was the wrong home for something that lives per user; once the new copy is
# in place the old one is deleted, so two installs never fight over the same service name.
$oldHome = Join-Path $env:ProgramFiles "dnsroute"
if ((Test-Path $oldHome) -and ($oldHome.TrimEnd("\") -ne $Dest.TrimEnd("\"))) {
    Say ("removing the old copy in " + $oldHome)
    Get-CimInstance Win32_Process |
        Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -and $_.CommandLine -like "*$oldHome*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 800
    Remove-Item $oldHome -Recurse -Force -ErrorAction SilentlyContinue
    if (Test-Path $oldHome) { Say "  some files there are still in use; delete the folder after a reboot" }
    else { Say "  removed" }
}

# Settings > Apps entry, so removing it does not mean finding a folder
$key = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\dnsroute"
New-Item -Path $key -Force | Out-Null
$sizeKb = [int]((Get-ChildItem $Dest -Recurse -File | Measure-Object Length -Sum).Sum / 1KB)
$values = @{
    DisplayName     = "dnsroute"
    DisplayVersion  = $Version
    Publisher       = "dnsroute"
    InstallLocation = $Dest
    DisplayIcon     = (Join-Path $Dest "bin\assets\bird.ico")
    UninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Dest 'bin\tools\uninstall.ps1')`""
    QuietUninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Dest 'bin\tools\uninstall.ps1')`" -Quiet"
    EstimatedSize   = $sizeKb
    NoModify        = 1
    NoRepair        = 1
}
foreach ($k in $values.Keys) { New-ItemProperty -Path $key -Name $k -Value $values[$k] -PropertyType ($(if ($values[$k] -is [int]) { "DWord" } else { "String" })) -Force | Out-Null }
Detail "added Settings > Apps entry"

# start menu shortcut for the log folder, which is where everything writes
$sm = Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs\dnsroute"
New-Item -ItemType Directory -Force $sm | Out-Null
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut((Join-Path $sm "dnsroute logs.lnk"))
$lnk.TargetPath = Join-Path $Data "logs"
$lnk.Save()

# and one for the tray itself: "Stop everything and exit" is in the tray's own menu, so the way
# back has to be somewhere a person looks without opening the install folder first. pythonw and
# not tray.cmd, because a shortcut to a .cmd flashes a console window and the tray never opens
# one; the icon is the same bird. Second click while it runs is harmless - tray.ps1 holds a
# mutex and the second copy exits.
$lnkTray = $ws.CreateShortcut((Join-Path $sm "dnsroute tray.lnk"))
$lnkTray.TargetPath = Join-Path $Dest "bin\vendor\python\pythonw.exe"
$lnkTray.Arguments = '-B "{0}"' -f (Join-Path $Dest "bin\scripts\tray_host.py")
$lnkTray.WorkingDirectory = $Dest
$lnkTray.IconLocation = (Join-Path $Dest "bin\assets\bird.ico") + ",0"
$lnkTray.Description = "Bring the dnsroute tray icon back"
$lnkTray.Save()

# --- start it now, and prove it started -------------------------------------------
# Installing used to leave the machine in a working but silent state until the next logon.
# finish-setup has already started the tray and waited for it, so only confirm it here
$pidFile = Join-Path $Data "state\tray.pid"
$trayPid = $null
if (Test-Path $pidFile) {
    $t = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($t -and (Get-Process -Id ([int]$t) -ErrorAction SilentlyContinue)) { $trayPid = [int]$t }
}
if (-not $trayPid) {
    Say "Putting the tray icon in the notification area."
    & schtasks.exe /run /tn "dnsroute-tray" 2>&1 | Out-Null
    $deadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $deadline -and -not $trayPid) {
        Start-Sleep -Milliseconds 400
        if (Test-Path $pidFile) {
            $t = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
            if ($t -and (Get-Process -Id ([int]$t) -ErrorAction SilentlyContinue)) { $trayPid = [int]$t }
        }
    }
}

$ip = $null
try { $ip = (@(Resolve-DnsName discord.com -Type A -DnsOnly -ErrorAction Stop | Where-Object { $_.IPAddress })[0]).IPAddress } catch { }
$total = [math]::Round(((Get-Date) - $script:T0).TotalSeconds, 1)
if ($trayPid) {
    Detail ("tray pid " + $trayPid)
    Show-Break
    Ok ("Installed. dnsroute " + $Version + " is running, its icon is in the notification area, and it starts by itself at every logon from now on. The whole install took " + $total + " seconds.")
} else {
    Show-Break
    Say ("Installed, but the tray icon did not appear. It will try again at the next logon. If it still does not show up, the log to read is " + (Join-Path $Data "logs\tray-events.log") + ".")
}
try { [System.Media.SystemSounds]::Asterisk.Play() } catch { }
if (-not $Quiet) {
    # the window belongs to the person reading it: stay open until they are done, then close
    try { Write-Host ""; Write-Host "Press Enter to close."; [void][System.Console]::ReadLine() } catch { }
}
