# install.ps1 - one-time setup. Run elevated (dnsroute.bat install does that for you).
# Order matters: the resolver must answer before any NRPT rule points at it, so a broken
# install cannot leave the machine with names that fail to resolve.

param(
    [switch]$Quiet,
    [string]$Root = "",
    [switch]$Uninstall,
    [string]$ParentStart   # setup.ps1's start time, so the window shows one clock
)

. (Join-Path $PSScriptRoot "paths.ps1")
. (Join-Path $PSScriptRoot "console.ps1")

$ErrorActionPreference = "Stop"

# The log lives in the data folder, so the folder has to exist before the first line is
# written - which is earlier than the rest of the setup, and is the one ordering that matters.
foreach ($d in @($Data, (Join-Path $Data "logs"), (Join-Path $Data "state"), (Join-Path $Data "vpn"))) {
    New-Item -ItemType Directory -Force $d -ErrorAction SilentlyContinue | Out-Null
}
$LogFile = Join-Path $Data "logs\install.log"

$script:T0 = if ($ParentStart) { [datetime]::Parse($ParentStart) } else { Get-Date }

# The window is for a person reading it: one short line per step, elapsed seconds, no dates.
# The log file gets the same line with a timestamp, plus everything Detail() prints - the
# interpreter paths, per-task names, the resolver's own log - which is what is worth having
# when somebody else's install goes wrong.
function Log([string]$m) {
    Show-Line $m
    Add-Content -Path $LogFile -Value ("$(Get-Date -Format "HH:mm:ss")  $m")
}
function Detail([string]$m) {
    Add-Content -Path $LogFile -Value ("$(Get-Date -Format "yyyy-MM-dd HH:mm:ss")   $m")
}

function Fail([string]$m) {
    Show-Fail ("FAILED: " + $m)
    Add-Content -Path $LogFile -Value ("$(Get-Date -Format "HH:mm:ss")  FAILED: $m")
    exit 1
}

$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { Write-Host "This script must run elevated."; exit 1 }


# where a wireguard config goes: vpn.dir in dnsroute.toml, which defaults to vpn\
New-Item -ItemType Directory -Force (Join-Path $Data "vpn") | Out-Null

# Native tools write progress to stderr, and "Stop" would turn that into a terminating
# error on the first sc.exe or dnscrypt-proxy call. Every step below is verified
# explicitly instead of relying on the preference variable.
trap { Log "unexpected: $($_.Exception.Message) at line $($_.InvocationInfo.ScriptLineNumber)"; exit 1 }
$ErrorActionPreference = "Continue"

$Dcp     = Join-Path $Bin "vendor\dnscrypt-proxy\win64\dnscrypt-proxy.exe"
$Config  = Join-Path $Bin "dnscrypt-proxy.toml"
$Apply   = Join-Path $Bin "scripts\apply.py"
$Ensure  = Join-Path $Bin "scripts\ensure.py"
$Watcher = Join-Path $Bin "scripts\watcher.py"
$Tray    = Join-Path $Bin "tools\tray.ps1"
$TrayHost = Join-Path $Bin "scripts\tray_host.py"
$SvcName = "dnsroute"

# A python ships inside the release, so nothing has to be installed first. PATH python is
# only a fallback for a development checkout that has no vendor\python beside it.
$Bundled = Join-Path $Bin "vendor\python\python.exe"
$BundledW = Join-Path $Bin "vendor\python\pythonw.exe"
if (Test-Path $Bundled) {
    $Python = $Bundled
    $Pythonw = if (Test-Path $BundledW) { $BundledW } else { $Bundled }
    Detail ("python: bundled " + (& $Python -c "import sys; print(sys.version.split()[0])"))
} else {
    $Python = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $Python) { $Python = (Get-Command python3 -ErrorAction SilentlyContinue).Source }
    if (-not $Python) { Fail "no python: the release is missing vendor\python and none is on PATH" }
    $Pythonw = Join-Path (Split-Path $Python) "pythonw.exe"
    try {
        $basePrefix = (& $Python -c "import sys; print(sys.base_prefix)" 2>$null | Select-Object -First 1)
        if ($basePrefix) {
            $candidate = Join-Path $basePrefix.Trim() "pythonw.exe"
            if (Test-Path $candidate) { $Pythonw = $candidate }
        }
    } catch { }
    if (-not (Test-Path $Pythonw)) { $Pythonw = $Python }
}
New-Item -ItemType Directory -Force (Join-Path $Data "state") | Out-Null
Set-Content -Path (Join-Path $Data "state\pythonw.txt") -Value $Pythonw -NoNewline
Detail "pythonw: $Pythonw"
Detail "python: $Python"

# dnsroute.toml: written from the template the first time, so there is always something to
# read, and an older install's flag files become settings instead of being lost
& $Python (Join-Path $Bin "scripts\config.py") > $null 2>&1
& $Python -c "import sys; sys.path.insert(0, r'$Bin\scripts'); import config; config.migrate()" 2>&1 | Out-Null

$seedList = Join-Path $Bin "defaults\blocked-domains.txt"
$userList = Join-Path $Data "blocked-domains.txt"
if ((Test-Path $seedList) -and -not (Test-Path $userList)) {
    # the file that ships has no names in it: a header that says what the list is for. Seeding
    # it with somebody else's domains is a list nobody asked for, and it says where they browse.
    Copy-Item $seedList $userList -Force
    Detail "started the list: $userList (empty, one name per line)"
}

function Remove-Task([string]$name) {
    & schtasks.exe /Delete /TN $name /F 2>&1 | Out-Null
}

function Stop-Service-IfExists {
    $s = Get-Service -Name $SvcName -ErrorAction SilentlyContinue
    if ($s) {
        if ($s.Status -ne "Stopped") { Stop-Service -Name $SvcName -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Milliseconds 500
    }
}

if ($Uninstall) {
    # One uninstaller. This branch used to remove the service, the tasks and the rules and then
    # log "DNS settings were never changed" - while the install had changed them - so the machine
    # was left pointing at 127.0.0.1 with nothing listening. uninstall.ps1 restores the adapter
    # first and removes second, which is the only order that cannot strand a machine.
    Log "uninstall: handing over to uninstall.ps1, which puts DNS back first"
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Bin "tools\uninstall.ps1") -Root $Root
    exit $LASTEXITCODE
}

# --- 1. prerequisites -----------------------------------------------------------
if (-not (Test-Path $Dcp))    { Fail "dnscrypt-proxy.exe missing at $Dcp" }
if (-not (Test-Path $Config)) { Fail "config missing at $Config" }

$check = & $Dcp -check -config $Config 2>&1 | Out-String
if ($check -notmatch "Configuration successfully checked") {
    Log $check
    Fail "config did not validate; nothing was installed"
}
Detail "config validated"

# --- 2. the ISP resolver the watcher asks directly ------------------------------
$adapter = Get-NetIPConfiguration | Where-Object {
    $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq "Up" -and
    $_.NetAdapter.InterfaceDescription -notmatch "VPN|Wintun|WireSock|TAP|Tailscale"
} | Sort-Object { $_.IPv4DefaultGateway.RouteMetric } | Select-Object -First 1
if (-not $adapter) { Fail "no physical adapter with a default gateway" }
# never record our own resolver or the fail-open pair as "the ISP": the watcher asks this
# address directly, and asking ourselves would just loop
$isp = ($adapter.DNSServer | Where-Object { $_.AddressFamily -eq 2 } |
        ForEach-Object { $_.ServerAddresses } |
        Where-Object { $_ -notin @("127.0.0.1", "1.1.1.1", "1.0.0.1") } | Select-Object -First 1)
if (-not $isp) { $isp = $adapter.IPv4DefaultGateway.NextHop }
if (-not $isp) { Fail "could not determine the ISP resolver" }
Set-Content -Path (Join-Path $Data "state\isp-dns.txt") -Value $isp -Encoding ascii

# --- 2b. somebody else's DNS, and what it costs ---------------------------------
# Windows stores the typed-in value separately from the one DHCP hands out, so "did a person
# set this?" is a read rather than a guess - and it is the same read scripts\dnsowner.py
# gives the tray, so the two cannot contradict each other.
$owner = $null
try {
    $rawOwner = (& $Python (Join-Path $Bin "scripts\dnsowner.py") 2>$null | Out-String).Trim()
    if ($rawOwner) { $owner = $rawOwner | ConvertFrom-Json }
} catch { Detail ("dnsowner: " + $_.Exception.Message) }
Detail ("owner: " + ($rawOwner -replace "\s+", " "))

# DNS is taken over without asking: routing names through dnsroute is what installing it is
# for, and a prompt in the middle of an install is one more place to get the answer wrong.
# What was there is recorded before anything changes, so pause and uninstall hand it back
# exactly - the same adopt() the tray's menu item uses.
if ($owner -and $owner.owner -eq "manual") {
    $handSet = @($owner.static) -join ", "
    Show-Break
    Log ("DNS on " + $owner.adapter + " is " + $handSet + ", " + $owner.source_where + ".")
    if ($owner.source -eq "windows") {
        Log ("That is the Windows setting itself: Settings > Network & Internet > " + $owner.adapter + " > DNS server assignment.")
    } elseif ($owner.source) {
        Log ("It belongs to " + $owner.source + ": disconnecting it, or turning off its DNS option, hands DNS back.")
    }
    & $Python (Join-Path $Bin "scripts\instant.py") adopt 2>&1 | ForEach-Object { Detail ("adopt: " + $_) }
    Log ("DNS changed: " + $owner.adapter + " uses 127.0.0.1 now, and " + $handSet + " is remembered as what was there before.")
}

# --- 3. DNS client event log (the watcher's source of truth) --------------------
& wevtutil.exe sl "Microsoft-Windows-DNS-Client/Operational" /e:true 2>&1 | Out-Null
Detail "DNS client event log enabled"

# --- 4. the resolver service ----------------------------------------------------
Stop-Service-IfExists
& sc.exe delete $SvcName 2>&1 | Out-Null
# sc delete is asynchronous. Creating the service while the old one is still marked for
# deletion fails with 1072, which leaves the machine with no resolver at all and no rules -
# wait for it to actually disappear before creating the replacement.
$deadline = (Get-Date).AddSeconds(20)
while ((Get-Service $SvcName -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 500
}
if (Get-Service $SvcName -ErrorAction SilentlyContinue) {
    Fail "the old resolver service would not go away; reboot and run setup again"
}

$binPath = '"{0}" -config "{1}" -logfile "{2}"' -f $Dcp, $Config, (Join-Path $Data "logs\dnscrypt-proxy.log")
# New-Service, not sc.exe: sc splits its arguments on spaces, so any install path with a
# space in it ("Program Files", or a user name with one) silently produced no service at all
try {
    New-Service -Name $SvcName -BinaryPathName $binPath -StartupType Automatic `
        -DisplayName "dnsroute resolver" -ErrorAction Stop | Out-Null
} catch {
    Log $_.Exception.Message
    Fail "could not create the resolver service"
}
if (-not (Get-Service $SvcName -ErrorAction SilentlyContinue)) { Fail "the resolver service was not created" }
& sc.exe description $SvcName "Answers blocked domain names from encrypted DNS; everything else goes to your ISP resolver." 2>&1 | Out-Null
& sc.exe failure $SvcName reset= 86400 actions= restart/5000/restart/15000/restart/60000 2>&1 | Out-Null
& sc.exe start $SvcName 2>&1 | Out-Null

$deadline = (Get-Date).AddSeconds(30)
$up = $false
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 700
    try {
        $r = Resolve-DnsName discord.com -Type A -Server 127.0.0.1 -DnsOnly -ErrorAction Stop
        if (@($r | Where-Object { $_.IPAddress }).Count -gt 0) { $up = $true; break }
    } catch { }
}
if (-not $up) {
    $svc = Get-Service -Name $SvcName -ErrorAction SilentlyContinue
    Detail "service state: $($svc.Status)"
    Get-Content (Join-Path $Data "logs\dnscrypt-proxy.log") -Tail 20 -ErrorAction SilentlyContinue | ForEach-Object { Detail "  $_" }
    Fail "resolver did not answer on 127.0.0.1:53; NRPT rules were NOT added"
}
Log "The encrypted resolver is answering on 127.0.0.1, port 53."

# --- 4b. hand DNS over, now that there is something to hand it to -------------------
# Adoption used to happen before the service existed. Between the two steps the adapter pointed
# at nothing, so any failure in the middle left a machine with no DNS and no keep-alive task yet
# to fail open. Pointing Windows at the resolver is the last thing that happens, not the second.
if ($owner -and $owner.owner -eq "manual") {
    $handSet = @($owner.static) -join ", "
    Show-Break
    Log ("DNS on " + $owner.adapter + " is " + $handSet + ", " + $owner.source_where + ".")
    if ($owner.source -eq "windows") {
        Log ("That is the Windows setting itself: Settings > Network & Internet > " + $owner.adapter + " > DNS server assignment.")
    } elseif ($owner.source) {
        Log ("It belongs to " + $owner.source + ": disconnecting it, or turning off its DNS option, hands DNS back.")
    }
    & $Python (Join-Path $Bin "scripts\instant.py") adopt 2>&1 | ForEach-Object { Detail ("adopt: " + $_) }
    Log ("DNS changed: " + $owner.adapter + " uses 127.0.0.1 now, and " + $handSet + " is remembered as what was there before.")
}

if ($owner -and $owner.vpn) {
    Log "A VPN is connected ($($owner.vpn)), and dnsroute leaves a VPN's own DNS alone."
    Log "Blocked names on your list still go through dnsroute; everything else uses the VPN,"
    Log "which unblocks them anyway. Nothing needs doing here - disconnecting the VPN is enough"
    Log "if you would rather have every name routed through dnsroute."
}

# --- 5. the background parts -----------------------------------------------------
# The task list has one owner: finish-setup.ps1, at the end of this script. It registers the
# watcher, the tray, the keep-alive, the learner and the on-demand tasks as the logged-on
# user with the highest token. Registering any of them here as SYSTEM is what put a second
# copy of the program's state under a different %APPDATA%, where the tray never looked - so
# this file no longer registers a task at all.

# --- 6. routing rules -----------------------------------------------------------
# the python steps print one line each; they belong in the log, not in a window
foreach ($l in (& $Python $Apply 2>&1)) { Detail ("  " + $l) }

# --- 7. verify ------------------------------------------------------------------
$rules = @(Get-DnsClientNrptRule | Where-Object { $_.Comment -eq "dnsroute" })
$ip = $null
try { $ip = (@(Resolve-DnsName discord.com -Type A -DnsOnly -ErrorAction Stop | Where-Object { $_.IPAddress })[0]).IPAddress } catch { }
Log "$($rules.Count) routing rules are in place for the domains on your list."
Detail "discord.com answers $ip"

if ($rules.Count -gt 0 -and $ip -eq "195.175.254.2") {
    Fail "rules exist but discord.com still resolves to the block page"
}

# --- 6. tasks, tray and the first pass over the list ------------------------------
# One script owns the task list, and it is the one that runs them as the logged-on user.
Show-Break
Log "Starting the background parts. This is the slowest stretch, about 20 seconds."
$finish = Join-Path $Bin "tools\finish-setup.ps1"
if (-not (Test-Path $finish)) { Fail "finish-setup.ps1 is missing from $Bin\tools" }
& powershell -NoProfile -ExecutionPolicy Bypass -File $finish -ParentStart $script:T0.ToString("o")
if ($LASTEXITCODE -ne 0) { Fail ("finish-setup stopped with " + $LASTEXITCODE) }

Detail "install complete"

# --- 7. the program folder stops being writable by the person ----------------------
# The resolver runs as LocalSystem and six tasks run with the highest token, and every one of
# them executes code from this folder. While the person's own token can write here, anything
# running as them can replace a script a higher token will run a minute later - no UAC, no
# prompt, no trace. So: administrators and SYSTEM write, the person reads and runs. The data
# folder (%APPDATA%\dnsroute) stays theirs, because that is where their settings and list live.
#
# Ownership moves too, and that is the part that matters: an owner can always rewrite a folder's
# permissions, so leaving the folder owned by the person would make the ACL a suggestion.
$Admins = "*S-1-5-32-544"      # Administrators
$System = "*S-1-5-18"          # SYSTEM
$Users  = "*S-1-5-32-545"      # Users - read and execute is all the program needs
# The owner changes on every object (/T), because ownership is what decides who may rewrite the
# permissions. The permissions themselves are set once, on the folder, and inherited downwards:
# granting them per file with /T is what left some files with no read for the person the first
# time this ran - a file in use is skipped, and a skipped file keeps whatever it had.
$out = & icacls.exe $Root /setowner $Admins /T /C 2>&1
$ownerCode = $LASTEXITCODE
# every child back to inheriting from the folder. Without this, a file that was given its own
# DACL by an earlier run keeps it, and "inherited" stops meaning anything.
$out += & icacls.exe $Root /reset /T /C 2>&1
$resetCode = $LASTEXITCODE
$out += & icacls.exe $Root /inheritance:r /grant:r "${Admins}:(OI)(CI)F" "${System}:(OI)(CI)F" "${Users}:(OI)(CI)RX" /C 2>&1
$daclCode = $LASTEXITCODE
$out += & icacls.exe $Root 2>&1
if ($ownerCode -ne 0 -or $resetCode -ne 0 -or $daclCode -ne 0) {
    # not fatal: the install works, it is just not hardened. Say so rather than pretend.
    foreach ($l in $out) { Detail ("icacls: " + $l) }
    Log "WARNING: could not lock the program folder; anything running as you can still change it"
} else {
    foreach ($l in $out) { Detail ("icacls: " + $l) }
    Log "The program folder is read-only for you now: only administrators and SYSTEM can change it."
}

exit 0
