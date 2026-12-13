# tools/tray.ps1 - dnsroute tray icon (PowerShell + WinForms, nothing to install).
#
# The icon is the answer to "is my bypass working right now":
#   bird + green dot  = active   - resolver up, names routed, discord answers a real IP
#   bird + green ring = idle     - resolver up, nothing routed yet
#   bird + amber dot  = degraded - resolver up but discord still returns the block page
#   bird + amber ring = paused   - bypass switched off from this menu
#   bird + grey dot   = down     - the resolver service is not running
#   proton is shown in the menu but never changes the icon: per-name rules outrank its
#   catch-all rule, so the bypass keeps working while the tunnel is up.
#
# Speed: the UI thread never does I/O. A 1 s timer checks whether a background runspace
# (~200-400 ms: service state, one DNS query, route table, two files) has finished.
# `-Once` prints the current state and exits, so every state is testable without pixels.

param(
    [string]$Root = "",
    [switch]$Once,
    [switch]$DumpMenu,
    # a menu screenshot for the README, from this menu and not a mock: show it, copy the pixels
    # off the screen, close it, exit. -Once is the same state as text.
    [string]$ShotMenu = "",
    # every badge at every size into one PNG, from the same function the tray uses: a change to
    # the icon can be looked at without a tray
    [string]$DumpIcons = ""
)

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

# The version line is an enabled menu item, and Windows draws an enabled item's hover as a filled
# accent row - while every status line is disabled and gets a 1 px outline instead. This renderer
# draws the outline for that one item and leaves the rest to the stock renderer, so the whole
# block looks the same.
Add-Type -ReferencedAssemblies System.Windows.Forms, System.Drawing -TypeDefinition @"
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Windows.Forms;

public class DnsRouteVersionRenderer : ToolStripProfessionalRenderer {
    private readonly ToolStripItem versionItem;

    public DnsRouteVersionRenderer(ToolStripItem item) { versionItem = item; }

    // Is the pointer over this strip right now? The strip keeps its last hot item after the
    // pointer leaves, and a repaint would otherwise draw that outline again. The answer cannot
    // be a flag the menu sets on MouseLeave: a drop-down is a strip of its own and shares this
    // renderer, so moving into the Tools submenu - which is a MouseLeave for the menu - blanked
    // every item in it.
    private static bool PointerOver(ToolStrip strip) {
        return strip.ClientRectangle.Contains(strip.PointToClient(Cursor.Position));
    }

    protected override void OnRenderMenuItemBackground(ToolStripItemRenderEventArgs e) {
        if (!PointerOver(e.ToolStrip)) {
            // an item whose own submenu is open stays lit while the pointer is in that submenu
            ToolStripMenuItem mi = e.Item as ToolStripMenuItem;
            if (mi == null || !mi.HasDropDown || mi.DropDown == null || !mi.DropDown.Visible) { return; }
        }

        if (e.Item != versionItem) { base.OnRenderMenuItemBackground(e); return; }
        if (!e.Item.Selected) { return; }
        // the stock hot rectangle sits 1 px in on the left and 13 px in on the right of a 380 px
        // menu (measured from a screenshot of a hovered status line); a rectangle that reaches
        // the edge loses its right vertical to the menu border
        using (var pen = new Pen(Color.FromArgb(0, 120, 212))) {
            e.Graphics.DrawRectangle(pen, 1, 0, e.ToolStrip.Width - 14, e.Item.Height - 1);
        }
    }
}

// The dove art is two tones: a near-black stroke and a white fill, with antialiased edges in
// between. Tint maps every pixel between the stroke colour and the body colour by its
// luminance, so the shape and its antialiasing survive and only the fill changes; the alpha is
// kept as it was, so the icon still has no background of its own.
public static class DnsRouteIcon {
    public static Bitmap Tint(Bitmap src, Color body, Color stroke) {
        Bitmap dst = new Bitmap(src.Width, src.Height, PixelFormat.Format32bppArgb);
        for (int y = 0; y < src.Height; y++) {
            for (int x = 0; x < src.Width; x++) {
                Color p = src.GetPixel(x, y);
                if (p.A == 0) { continue; }
                double lum = (0.299 * p.R + 0.587 * p.G + 0.114 * p.B) / 255.0;
                double t = (lum - 0.03) / 0.94;
                if (t < 0) { t = 0; }
                if (t > 1) { t = 1; }
                dst.SetPixel(x, y, Color.FromArgb(p.A,
                    (int)Math.Round(stroke.R + (body.R - stroke.R) * t),
                    (int)Math.Round(stroke.G + (body.G - stroke.G) * t),
                    (int)Math.Round(stroke.B + (body.B - stroke.B) * t)));
            }
        }
        return dst;
    }
}
"@ | Out-Null

. (Join-Path $PSScriptRoot "paths.ps1")

$IcoPath   = Join-Path $Bin "assets\bird.ico"
$PidFile   = Join-Path $Data "state\tray.pid"
$LogFile   = Join-Path $Data "logs\tray-events.log"
$Blocked   = Join-Path $Data "blocked-domains.txt"
$BlockIps  = Join-Path $Bin "known_block_ips.txt"
$Toml      = Join-Path $Data "dnsroute.toml"
$ConfigPy  = Join-Path $Bin "scripts\config.py"
# pythonw.exe keeps every helper windowless. install.ps1 records the path it found.
$Pythonw = Join-Path $Data "state\pythonw.txt"
if (Test-Path $Pythonw) { $Pythonw = (Get-Content $Pythonw -Raw).Trim() }
if (-not $Pythonw -or -not (Test-Path $Pythonw)) { $Pythonw = "python.exe" }

$Heartbeat = Join-Path $Data "state\watcher.json"
$InstantFile = Join-Path $Data "state\instant.json"
# pythonw keeps the helpers windowless; a console python is only needed for the report window
$PythonExe = $Pythonw -replace 'pythonw\.exe$', 'python.exe'
if (-not (Test-Path $PythonExe)) { $PythonExe = $Pythonw }
$Bat       = Join-Path $Root "dnsroute.bat"
# the version this install is running: the update line and its tooltip both quote it.
# $Bin, not $Root: a release keeps VERSION in bin\ beside the program, and a checkout has it
# at the root, which is the same folder there.
$Version = ""
$VersionFile = Join-Path $Bin "VERSION"
if (Test-Path $VersionFile) { $Version = (Get-Content $VersionFile -Raw).Trim() }

function Write-TrayLog([string]$msg) {
    try { "$(Get-Date -Format s) $msg" | Add-Content $LogFile } catch { }
}

# --- settings: one file, read through scripts\config.py so the menu and the python parts
# always agree on what is set -------------------------------------------------------
$script:cfg = $null
$script:cfgStamp = [datetime]::MinValue

function Sync-Settings([switch]$Force) {
    $stamp = if (Test-Path $Toml) { (Get-Item $Toml).LastWriteTimeUtc } else { [datetime]::MinValue }
    if (-not $Force -and $script:cfg -and $stamp -eq $script:cfgStamp) { return $script:cfg }
    $raw = $null
    try { $raw = (& $PythonExe $ConfigPy --json 2>$null | Out-String).Trim() } catch { }
    if ($raw) { try { $script:cfg = $raw | ConvertFrom-Json } catch { } }
    if (-not $script:cfg) {
        # never leave the menu without an answer: these are config.py's own defaults
        $script:cfg = [pscustomobject]@{
            'route.scope' = 'all'; 'route.dns' = 'dnsroute'; 'background.watcher' = 'on'
            'background.keepalive' = 'on'; 'background.record' = 'on'; 'background.learn' = 'on'
            'vpn.show' = 'auto'; 'vpn.dir' = 'vpn'; 'vpn.config' = ''
        }
    }
    $script:cfgStamp = $stamp
    return $script:cfg
}

function Set-Setting([string]$key, [string]$value) {
    $out = (& $PythonExe $ConfigPy $key $value 2>&1 | Out-String)
    Write-TrayLog ("set " + $key + " = " + $value + " -> " + ($out -replace "\s+", " ").Trim())
    Sync-Settings -Force | Out-Null
    return ($out -notmatch "could not write")
}

function Cfg([string]$key, [string]$fallback = "") {
    if (-not $script:cfg) { Sync-Settings | Out-Null }
    $v = $script:cfg.$key
    if ($null -eq $v -or "$v" -eq "") { return $fallback }
    return [string]$v
}

function Get-VpnDir {
    $d = Cfg "vpn.dir" "vpn"
    if ([System.IO.Path]::IsPathRooted($d)) { $d } else { Join-Path $Data $d }
}

function Get-VpnConfigs {
    $dir = Get-VpnDir
    if (-not (Test-Path $dir)) { return @() }
    return @(Get-ChildItem $dir -Filter *.conf -ErrorAction SilentlyContinue |
             Where-Object { $_.BaseName -notlike 'dnsroute-*' })
}

# auto: only when a config exists. always / never come from the file, never from the menu.
function Show-Vpn {
    switch ((Cfg "vpn.show" "auto").ToLower()) {
        "never"  { return $false }
        "always" { return $true }
        default  { return ((Get-VpnConfigs).Count -gt 0) }
    }
}

# --- the one probe: everything slow lives here, and it runs off the UI thread -----
$FetchScript = {
    param($root, $blocked, $blockIps, $heartbeat, $py, $paused, $listed)

    $svc = "missing"
    try {
        $s = Get-Service -Name "dnsroute" -ErrorAction SilentlyContinue
        if ($s) { $svc = [string]$s.Status }
    } catch { }

    $rules = 0
    try {
        if (Test-Path $blocked) {
            $rules = @(Get-Content $blocked | Where-Object { $_ -and $_ -notmatch '^\s*#' }).Count
        }
    } catch { }

    $blocked_ips = @()
    try {
        if (Test-Path $blockIps) {
            $blocked_ips = @(Get-Content $blockIps | ForEach-Object {
                if ($_ -match '^\s*(\d{1,3}(\.\d{1,3}){3})') { $Matches[1] }
            })
        }
    } catch { }

    $ip = $null
    $ms = 0
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $r = Resolve-DnsName discord.com -Type A -Server 127.0.0.1 -DnsOnly -ErrorAction Stop
        $ip = @($r | Where-Object { $_.IPAddress } | ForEach-Object { $_.IPAddress })[0]
    } catch { }
    $ms = [int]$sw.ElapsedMilliseconds

    # Who owns DNS, asked once and shared: scripts\dnsowner.py is the same answer apply.py
    # acts on, so the menu can never claim one thing while the routing does another.
    $owner = $null
    $ownerFile = Join-Path $root "state\owner.json"
    try {
        if (Test-Path $ownerFile) {
            $age = (Get-Date) - (Get-Item $ownerFile).LastWriteTime
            # fresh enough to trust: the probe behind it costs about a second, and this runs
            # on a one-second timer
            if ($age.TotalSeconds -lt 120) { $owner = Get-Content $ownerFile -Raw | ConvertFrom-Json }
        }
    } catch { }
    if (-not $owner) {
        try {
            # installed layout keeps scripts under bin\; the source tree does not
        $scripts = if (Test-Path (Join-Path $root "bin\scripts")) { Join-Path $root "bin\scripts" } else { Join-Path $root "scripts" }
        $json = (& $py (Join-Path $scripts "dnsowner.py") 2>$null | Out-String).Trim()
            if ($json) { $owner = $json | ConvertFrom-Json }
        } catch { }
    }
    $dnsServers = @()
    if ($owner) { $dnsServers = @($owner.addresses) }

    $proton = $null
    try {
        $proton = Get-NetRoute -DestinationPrefix "0.0.0.0/0" -ErrorAction SilentlyContinue | ForEach-Object {
            $a = Get-NetAdapter -InterfaceIndex $_.InterfaceIndex -ErrorAction SilentlyContinue
            if ($a -and $a.InterfaceDescription -match "VPN|Wintun|WireSock|TAP") { $a.InterfaceDescription }
        } | Select-Object -First 1
    } catch { }

    $age = 9999
    $promoted = 0
    try {
        if (Test-Path $heartbeat) {
            $age = [int]((Get-Date) - (Get-Item $heartbeat).LastWriteTime).TotalMinutes
            $promoted = [int](Get-Content $heartbeat -Raw | ConvertFrom-Json).promoted_total
        }
    } catch { }

    return @{ svc = $svc; rules = $rules; ip = $ip; ms = $ms; proton = $proton
              age = $age; promoted = $promoted; paused = $paused; listed = $listed
              dns = $dnsServers; blocked = $blocked_ips; owner = $owner }
}

# --- formatting: pure, microseconds, safe on the UI thread ------------------------
function Format-Summary($raw) {
    $state = "down"
    if ($raw.svc -eq "Running") {
        if ($raw.paused) { $state = "paused" }
        elseif ($raw.ip -and ($raw.blocked -contains $raw.ip)) { $state = "degraded" }
        elseif (-not $raw.ip) { $state = "degraded" }
        elseif ($raw.rules -eq 0) { $state = "idle" }
        else { $state = "active" }
    }

    # Who owns DNS, named rather than described as "ours": dnsroute, the network, a VPN, or a
    # value somebody typed in. The owner comes from scripts\dnsowner.py, the same answer
    # apply.py acts on.
    $ownerName = if ($raw.owner) { [string]$raw.owner.owner } else { "unknown" }
    $ownerAddrs = if ($raw.owner -and $raw.owner.addresses) { @($raw.owner.addresses) -join ', ' } else { "" }
    $staticAddrs = if ($raw.owner -and $raw.owner.static) { @($raw.owner.static) -join ', ' } else { "" }
    $vpnName = if ($raw.owner) { [string]$raw.owner.vpn } else { "" }
    $manual = ($ownerName -eq "manual")
    $ownerSource = if ($raw.owner) { [string]$raw.owner.source_where } else { "" }
    $dnsline = switch ($ownerName) {
        "ours"     { "dns: dnsroute (127.0.0.1)" }
        "fallback" { "dns: " + $ownerAddrs + " - routing paused" }
        "manual"   { "dns: " + $staticAddrs + " - set by hand" }
        "dhcp"     { "dns: " + $ownerAddrs + " - from your network" }
        "vpn"      { "dns: " + $vpnName + " (the VPN)" }
        default    { "dns: unknown" }
    }
    # paused says so on the dns line whatever the address now is, because "dns: 9.9.9.9 -
    # set by hand" on its own reads like dnsroute lost the adapter rather than let go of it
    if ($raw.paused -and $dnsline -notmatch "paused") { $dnsline = $dnsline + " - routing paused" }
    $external = $manual

    $resolver = switch ($raw.svc) {
        "Running" { "resolver: up on 127.0.0.1:53" }
        "missing" { "resolver: NOT INSTALLED" }
        default   { "resolver: $($raw.svc.ToLower())" }
    }

    $discord = if ($raw.ip) { "discord: $($raw.ip) - $($raw.ms) ms" }
               elseif ($raw.svc -eq "Running") { "discord: no answer" }
               else { "discord: -" }
    if ($raw.ip -and ($raw.blocked -contains $raw.ip)) { $discord = "discord: BLOCK PAGE $($raw.ip)" }

    $watch = if ($raw.age -gt 10) { "watcher: no heartbeat for $($raw.age) min" }
             else { "watcher: $($raw.promoted) promoted, alive" }
    $inst  = if ($raw.listed) { "route: only listed" } else { "route: all domains" }
    $proton = if ($raw.proton) { "proton: connected (rules still apply)" } else { "proton: off" }

    $tip = switch ($state) {
        "active"   { "dnsroute: active" }
        "idle"     { "dnsroute: idle" }
        "degraded" { "dnsroute: degraded" }
        "paused"   { "dnsroute: paused" }
        default    { "dnsroute: resolver down" }
    }

    return @{ state = $state; resolver = $resolver; discord = $discord; watch = $watch; inst = $inst
              dns = $dnsline; external = $external; ownerName = $ownerName; ownerSource = $ownerSource
              proton = $proton; tip = $tip; rules = $raw.rules
              paused = $raw.paused; listed = $raw.listed }
}

function Get-Summary {
    Sync-Settings | Out-Null
    $paused = (Cfg "route.dns" "dnsroute").ToLower() -eq "cloudflare"
    $listed = (Cfg "route.scope" "all").ToLower() -eq "listed"
    return Format-Summary (& $FetchScript $Root $Blocked $BlockIps $Heartbeat $PythonExe $paused $listed)
}

if ($Once) {
    $s = Get-Summary
    "{0} | {1} | {2} | {3} | {4}" -f $s.state, $s.resolver, $s.dns, $s.watch, $s.inst
    exit 0
}

# --- one icon per session --------------------------------------------------------
# a dump or a screenshot is a read-only inspection and must work while the real tray is running
$Inspect = [bool]($DumpMenu -or $ShotMenu -or $DumpIcons)
$mutex = New-Object System.Threading.Mutex($false, "Local\dnsroute-tray")
if (-not $Inspect -and -not $mutex.WaitOne(0)) { exit 0 }
New-Item -ItemType Directory -Force (Split-Path $PidFile) | Out-Null
# ...and it must not claim the pid file either: this is what uninstall and setup read to find
# the tray, and a screenshot run writing its own pid would leave them pointing at nothing
if (-not $Inspect) { $PID | Set-Content -Path $PidFile -Encoding ascii }

# --- icons: the dove itself is the status, with a corner badge as the alternative ----------
function Dim-Colour([string]$hex, [double]$f) {
    # what the badge calls a ring, the dove calls a duller fill: mixing towards mid grey keeps
    # the stroke dark, so the bird still reads as a bird while the colour stops shouting
    $c = [System.Drawing.ColorTranslator]::FromHtml($hex)
    return [System.Drawing.Color]::FromArgb(
        [int]($c.R + (128 - $c.R) * $f), [int]($c.G + (128 - $c.G) * $f), [int]($c.B + (128 - $c.B) * $f))
}

function New-BirdIcon([string]$hex, [bool]$filled, [int]$size = 0, [string]$style = "") {
    # the size the notification area asks for, unless one is named (the dump renders all of them)
    if ($size -le 0) { $size = [System.Windows.Forms.SystemInformation]::SmallIconSize.Width }
    if ($size -lt 16) { $size = 16 }
    if ($size -gt 48) { $size = 48 }
    if (-not $style) { $style = $script:iconStyle }

    $png = Join-Path $Bin "assets\bird-tray-$size.png"
    if (-not (Test-Path $png)) { $png = Join-Path $Bin "assets\bird-tray-32.png" }
    if (-not (Test-Path $png)) { $png = $IcoPath }

    $bmp = New-Object System.Drawing.Bitmap $size, $size
    $g   = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode     = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.Clear([System.Drawing.Color]::Transparent)

    if (Test-Path $png) {
        try {
            $fs  = [System.IO.File]::OpenRead($png)
            $img = [System.Drawing.Image]::FromStream($fs)
            $src = [System.Drawing.Bitmap]::new($img)
            $img.Dispose(); $fs.Dispose()
            if ($style -eq "badge") {
                $art = $src
            } else {
                # the fill is the state; the art's own dark stroke is kept, which is what holds
                # the shape together at 16 px without a badge on top of it
                $body = if ($filled) { [System.Drawing.ColorTranslator]::FromHtml($hex) } else { Dim-Colour $hex 0.55 }
                $art = [DnsRouteIcon]::Tint($src, $body, [System.Drawing.ColorTranslator]::FromHtml("#061A23"))
                $src.Dispose()
            }
            $g.DrawImage($art, 0, 0, $size, $size)
            $art.Dispose()
        } catch { }
    }

    if ($style -eq "badge") {
        # status badge, bottom right and flush with the corner: a dark rim, a white separation
        # ring (readable on a light taskbar as well as a dark one), the colour. Every radius is a
        # fraction of the icon so all five sizes look alike, and the badge is a little under half
        # the icon - any bigger and it swallows the bird at the 20 px a 125% display asks for.
        $rim   = $size * 0.27
        $white = $size * 0.225
        $core  = $size * 0.175
        # half a pixel in, so the antialiased edge lands on the last column instead of clipped
        $cx = $size - $rim - 0.5
        $cy = $cx

        $dark = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml("#061A23"))
        $g.FillEllipse($dark, ($cx - $rim), ($cy - $rim), (2 * $rim), (2 * $rim))
        $dark.Dispose()

        $whiteB = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::White)
        $g.FillEllipse($whiteB, ($cx - $white), ($cy - $white), (2 * $white), (2 * $white))
        $whiteB.Dispose()

        $c = [System.Drawing.ColorTranslator]::FromHtml($hex)
        if ($filled) {
            $b = New-Object System.Drawing.SolidBrush $c
            $g.FillEllipse($b, ($cx - $core), ($cy - $core), (2 * $core), (2 * $core))
            $b.Dispose()
        } else {
            $pen = New-Object System.Drawing.Pen $c, ([float]([Math]::Max(1.0, $size * 0.07)))
            $g.DrawEllipse($pen, ($cx - $core), ($cy - $core), (2 * $core), (2 * $core))
            $pen.Dispose()
        }
    }

    $g.Dispose()
    $ico = [System.Drawing.Icon]::FromHandle($bmp.GetHicon())
    $bmp.Dispose()
    return $ico
}

# One set of five, rebuilt when tray.icon changes: the icons are handles, so the old ones are
# disposed rather than left to the finalizer.
$script:iconStyle = ""
function New-IconSet {
    $want = Cfg "tray.icon" "bird"
    $script:iconStyle = if ("$want" -match "badge") { "badge" } else { "bird" }
    foreach ($old in @($script:icoDown, $script:icoActive, $script:icoIdle, $script:icoDegraded, $script:icoPaused)) {
        if ($old) { try { $old.Dispose() } catch { } }
    }
    $script:icoDown     = New-BirdIcon "#6b7280" $true
    $script:icoActive   = New-BirdIcon "#22c55e" $true
    $script:icoIdle     = New-BirdIcon "#22c55e" $false
    $script:icoDegraded = New-BirdIcon "#f59e0b" $true
    $script:icoPaused   = New-BirdIcon "#f59e0b" $false
}
New-IconSet

# --- the icons as a picture ----------------------------------------------------------------
# One row per state and per style: every size the tray can ask for on a dark band, then on a
# light one, then the 20 px icon at 4x because the edges are the thing to judge. Drawn by
# New-BirdIcon itself, so the picture cannot drift from the icon.
function Save-IconSheet([string]$path) {
    $states = @(
        @{ Name = "active";   Hex = "#22c55e"; Filled = $true  }
        @{ Name = "idle";     Hex = "#22c55e"; Filled = $false }
        @{ Name = "degraded"; Hex = "#f59e0b"; Filled = $true  }
        @{ Name = "paused";   Hex = "#f59e0b"; Filled = $false }
        @{ Name = "down";     Hex = "#6b7280"; Filled = $true  }
    )
    $styles = @("bird", "badge")
    $sizes = @(16, 20, 24, 32, 48)
    $zoom  = 4
    $label = 108
    $pad   = 12
    $band  = 92

    $cols = 0
    foreach ($s in $sizes) { $cols += $s + $pad }
    $cols += 20 * $zoom + $pad
    $w = $label + 2 * $cols + $pad
    $h = $pad + $band * $states.Count * $styles.Count

    $bmp = New-Object System.Drawing.Bitmap $w, $h
    $g   = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $font    = New-Object System.Drawing.Font "Segoe UI", 9
    $darkBg  = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml("#202020"))
    $lightBg = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml("#f3f3f3"))
    $onDark  = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml("#e6e6e6"))
    $onLight = New-Object System.Drawing.SolidBrush ([System.Drawing.ColorTranslator]::FromHtml("#1a1a1a"))

    $y = $pad
    foreach ($style in $styles) {
        foreach ($st in $states) {
            $g.DrawString(("{0} {1}" -f $style, $st.Name), $font, $onDark, [float]($pad / 2), [float]($y + $band / 2 - 8))
            foreach ($dark in @($true, $false)) {
                $bg  = if ($dark) { $darkBg } else { $lightBg }
                $x0  = if ($dark) { $label } else { $label + $cols }
                $g.FillRectangle($bg, $x0, $y, $cols - $pad, $band - 4)
                $x = $x0 + $pad / 2
                foreach ($s in $sizes) {
                    $ico  = New-BirdIcon $st.Hex $st.Filled $s $style
                    $art  = $ico.ToBitmap()
                    $g.DrawImage($art, (New-Object System.Drawing.Rectangle $x, ($y + ($band - 4 - $s) / 2), $s, $s))
                    $art.Dispose(); $ico.Dispose()
                    $x += $s + $pad
                }
                # DrawIcon ignores InterpolationMode and does not land on the pixel grid, so the
                # bitmap is drawn instead: a 4x copy is the only way to see where the edge falls
                $ico = New-BirdIcon $st.Hex $st.Filled 20 $style
                $art = $ico.ToBitmap()
                $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::NearestNeighbor
                $g.PixelOffsetMode   = [System.Drawing.Drawing2D.PixelOffsetMode]::Half
                $g.DrawImage($art, (New-Object System.Drawing.Rectangle $x, ($y + ($band - 4 - 20 * $zoom) / 2), (20 * $zoom), (20 * $zoom)))
                $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
                $art.Dispose(); $ico.Dispose()
            }
            $y += $band
        }
    }

    $font.Dispose()
    $darkBg.Dispose(); $lightBg.Dispose(); $onDark.Dispose(); $onLight.Dispose()
    $g.Dispose()
    # a dump into a folder that does not exist yet is a normal thing to ask for; GDI+ would
    # throw rather than create it
    $parent = Split-Path -Parent $path
    if ($parent -and -not (Test-Path $parent)) { New-Item -ItemType Directory -Force $parent | Out-Null }
    $bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
    Write-Host $path
}

if ($DumpIcons) {
    # a read-only inspection like -ShotMenu: no icon, no pid file, nothing applied
    Save-IconSheet $DumpIcons
    exit 0
}

# --- actions: each one asks the elevated helper task, then reports the result -----
function Invoke-Task([string]$name) {
    # Through the scheduler COM API: schtasks.exe is a console app and flashes a window
    # even when started hidden.
    try {
        $svc = New-Object -ComObject Schedule.Service
        $svc.Connect()
        $svc.GetFolder("\").GetTask($name).Run(0) | Out-Null
        return $true
    } catch {
        Write-TrayLog "task $name failed: $($_.Exception.Message)"
        return $false
    }
}

function Set-Bypass([bool]$on) {
    # one setting decides it: route.dns = dnsroute (on) or cloudflare (paused)
    $before = Cfg "route.dns" "dnsroute"
    if (-not (Set-Setting "route.dns" $(if ($on) { "dnsroute" } else { "cloudflare" }))) {
        $notify.ShowBalloonTip(4000, "dnsroute", "could not write dnsroute.toml", "Warning")
        return
    }
    # the tick follows the flag at once: the apply task needs a few seconds to restore the
    # adapter, and waiting for it would make the click look like it did nothing
    $miBypass.Checked = $on
    # Turning routing on points the adapter at 127.0.0.1, so the resolver has to be answering
    # before the rules go back: a restart on a running service is a no-op (sc returns 1056), and
    # on one that was stopped - dnsroute.bat stop, then a logon - it is the difference between
    # routing and a minute of dead DNS.
    if ($on) { Invoke-Task "dnsroute-restart" | Out-Null; Start-Sleep -Milliseconds 700 }
    if (-not (Invoke-Task "dnsroute-apply")) {
        $miBypass.Checked = -not $on
        Set-Setting "route.dns" $before | Out-Null
        $notify.ShowBalloonTip(4000, "dnsroute", "could not reach the apply task", "Warning")
        return
    }
    $notify.ShowBalloonTip(2500, "dnsroute", $(if ($on) { "routing on" } else { "routing paused - adapter restored" }), "None")
    # the cached answer about who owns DNS is stale the moment the adapter changes
    Remove-Item (Join-Path $Data "state\owner.json") -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 1200
    Update-Tray
}

function Set-TakeDns {
    # The user typed a resolver into Windows. Taking it over is one click, and it is recorded
    # so "give it back" can restore exactly what was there.
    $out = & $PythonExe (Join-Path $Bin "scripts\instant.py") status 2>&1 | Out-String
    Write-TrayLog ("take dns over, before: " + (($out -replace "\s+", " ").Trim()))
    if (-not (Invoke-Task "dnsroute-instant-on")) {
        $notify.ShowBalloonTip(4000, "dnsroute", "could not reach the task that changes DNS", "Warning")
        return
    }
    Start-Sleep -Milliseconds 1500
    if (Invoke-Task "dnsroute-apply") { Start-Sleep -Seconds 2 }
    Remove-Item (Join-Path $Data "state\owner.json") -Force -ErrorAction SilentlyContinue
    $notify.ShowBalloonTip(3000, "dnsroute", "DNS is dnsroute now, every name goes through it", "None")
    Start-Sleep -Milliseconds 800
    Update-Tray
}

function Add-Domain {
    Add-Type -AssemblyName Microsoft.VisualBasic
    $name = [Microsoft.VisualBasic.Interaction]::InputBox(
        "Domain to send to encrypted DNS (for example example.com):", "dnsroute - add domain", "")
    if (-not $name) { return }
    $name = $name.Trim().ToLower()
    if ($name -notmatch '^[a-z0-9][a-z0-9.-]*\.[a-z]{2,}$') {
        $notify.ShowBalloonTip(4000, "dnsroute", "'$name' does not look like a domain", "Warning")
        return
    }
    Add-Content -Path $Blocked -Value $name
    if (Invoke-Task "dnsroute-apply") {
        $notify.ShowBalloonTip(3000, "dnsroute", "routed $name through encrypted DNS", "None")
    } else {
        $notify.ShowBalloonTip(4000, "dnsroute", "added $name but could not apply it", "Warning")
    }
    Start-Sleep -Milliseconds 800
    Update-Tray
}

# --- menu ------------------------------------------------------------------------
$menu = New-Object System.Windows.Forms.ContextMenuStrip
$menu.MinimumSize = New-Object System.Drawing.Size 380, 0

function New-StatusItem([string]$text) {
    $i = New-Object System.Windows.Forms.ToolStripMenuItem $text
    $i.Enabled = $false
    return $i
}

# Which lines are meant to be hidden. A menu that has never been opened reports every item
# as not visible, so the intent is kept here and the dump reads this instead.
$script:hidden = @{}
function Set-ItemShown($item, [bool]$show) {
    $item.Visible = $show
    $script:hidden[$item] = -not $show
}

# --- status: what each component is doing, not clickable -------------------------
$miResolver = New-StatusItem "resolver: -"
$miDns      = New-StatusItem "dns: -"
$miNames    = New-StatusItem "names: -"
$miKeep     = New-StatusItem "background: -"
$miVpn      = New-StatusItem "vpn: -"
# One line for both: the version this install runs, and whether there is a newer one. It is
# also the updater's only control - the times live in the tooltip, so the block stays a line
# shorter than two items would be.
#
# It is an ordinary menu item, so the strip draws its own hover rectangle around the whole
# row and the line looks like every other one. A menu item closes the drop-down on click by
# design, so that close is cancelled while $script:holdMenu is set - see the handlers below.
$miVersion = New-Object System.Windows.Forms.ToolStripMenuItem ("version: " + $(if ($Version) { $Version } else { "-" }))
$miVersion.ToolTipText = "The release this install is running."
$script:renderer = [DnsRouteVersionRenderer]::new($miVersion)
$menu.Renderer = $script:renderer

# --- routing scope: one at a time, like a radio group ----------------------------
$miBypass      = New-Object System.Windows.Forms.ToolStripMenuItem "Enable DNS routing"
$miScopeListed = New-Object System.Windows.Forms.ToolStripMenuItem "Route listed domains"
$miScopeAll    = New-Object System.Windows.Forms.ToolStripMenuItem "Route all domains"

# The vpn lines are rebuilt every time the menu opens, so a .conf dropped in while the tray
# is running shows up without a restart. With none there is nothing a tunnel could route
# through, so they are left out entirely - vpn.show in dnsroute.toml is the override.
$script:miVpnScopes = @()

$miTakeDns = New-Object System.Windows.Forms.ToolStripMenuItem "Use dnsroute for DNS instead"
Set-ItemShown $miTakeDns $false
$miRules  = New-Object System.Windows.Forms.ToolStripMenuItem "Open rules file"
$miIni    = New-Object System.Windows.Forms.ToolStripMenuItem "Open settings file"
$miVpnDir = New-Object System.Windows.Forms.ToolStripMenuItem "Open VPN configs folder"
$miCheck  = New-Object System.Windows.Forms.ToolStripMenuItem "Run nettest"
$miSpeed  = New-Object System.Windows.Forms.ToolStripMenuItem "Run speedtest"
$miLog    = New-Object System.Windows.Forms.ToolStripMenuItem "Open activity log"
# The icon is the one item here that is only about how the tray looks, and the two shapes are
# a choice rather than a switch - so a pair of ticks, the same idiom as the routing scope.
$miIconBird  = New-Object System.Windows.Forms.ToolStripMenuItem "Icon: coloured dove"
$miIconBadge = New-Object System.Windows.Forms.ToolStripMenuItem "Icon: dot in the corner"
$miQuit   = New-Object System.Windows.Forms.ToolStripMenuItem "Stop everything and exit"

# The things you do less often live behind one heading: the menu stays three decisions long,
# and the reports are still one click away.
$miTools  = New-Object System.Windows.Forms.ToolStripMenuItem "Tools"

$miTools.DropDownItems.AddRange(@($miCheck, $miSpeed)) | Out-Null
[void]$miTools.DropDownItems.Add((New-Object System.Windows.Forms.ToolStripSeparator))
$miTools.DropDownItems.AddRange(@($miRules, $miIni, $miLog)) | Out-Null
[void]$miTools.DropDownItems.Add((New-Object System.Windows.Forms.ToolStripSeparator))
$miTools.DropDownItems.AddRange(@($miIconBird, $miIconBadge)) | Out-Null

foreach ($item in @($miBypass, $miTakeDns, $miScopeListed, $miScopeAll, $miRules, $miIni, $miVpnDir,
                    $miCheck, $miSpeed, $miLog, $miIconBird, $miIconBadge, $miTools, $miQuit, $miVersion)) {
    if ($null -eq $item) { Write-TrayLog "BUG: a menu item was not created" }
}

$miBypass.add_Click({ Set-Bypass ((Cfg "route.dns" "dnsroute").ToLower() -eq "cloudflare") })
$miTakeDns.add_Click({ Set-TakeDns })

function Set-VpnScope([string]$name) {
    # the tunnel is installed by scripts\vpn.py, which refuses loudly when the WireGuard
    # client is missing rather than pretending the mode is on
    $out = & $PythonExe (Join-Path $Bin "scripts\vpn.py") set $name 2>&1
    Write-TrayLog ("vpn set " + $name + " -> " + ($out -join " "))
    if ($LASTEXITCODE -ne 0) {
        $notify.ShowBalloonTip(6000, "dnsroute", (($out -join " ") -replace "\s+", " "), "Warning")
        Update-Tray
        return
    }
    Set-Setting "route.dns" "dnsroute" | Out-Null
    if (-not (Invoke-Task "dnsroute-apply")) {
        $notify.ShowBalloonTip(4000, "dnsroute", "tunnel started, but the apply task did not run", "Warning")
    }
    $notify.ShowBalloonTip(2500, "dnsroute", ("blocked names through " + $name), "None")
    Start-Sleep -Milliseconds 1200
    Update-Tray
}

function Set-Scope([bool]$listed) {
    # leaving a vpn scope removes its tunnel; the two cannot both be the answer
    if (Cfg "vpn.config") {
        & $PythonExe (Join-Path $Bin "scripts\vpn.py") off 2>&1 | Out-Null
    }
    $before = Cfg "route.scope" "all"
    if (-not (Set-Setting "route.scope" $(if ($listed) { "listed" } else { "all" }))) {
        $notify.ShowBalloonTip(4000, "dnsroute", "could not write dnsroute.toml", "Warning")
        return
    }
    $miScopeListed.Checked = $listed
    $miScopeAll.Checked = -not $listed
    if (-not (Invoke-Task "dnsroute-apply")) {
        Set-Setting "route.scope" $before | Out-Null
        $miScopeListed.Checked = -not $listed
        $miScopeAll.Checked = $listed
        $notify.ShowBalloonTip(4000, "dnsroute", "could not reach the apply task", "Warning")
        return
    }
    $notify.ShowBalloonTip(2500, "dnsroute", $(if ($listed) { "routing only listed names" } else { "routing every name" }), "None")
    Start-Sleep -Milliseconds 1200
    Update-Tray
}

$miScopeListed.add_Click({ Set-Scope $true })
$miScopeAll.add_Click({ Set-Scope $false })

# The icon style is a setting like any other, so it goes through Set-Setting and is written to
# dnsroute.toml - a rebuild is all this needs, no task and no adapter.
function Set-IconStyle([string]$style) {
    if ($script:iconStyle -eq $style) { return }
    if (-not (Set-Setting "tray.icon" $style)) {
        $notify.ShowBalloonTip(4000, "dnsroute", "could not write dnsroute.toml", "Warning")
        return
    }
    New-IconSet
    $miIconBird.Checked  = ($script:iconStyle -eq "bird")
    $miIconBadge.Checked = ($script:iconStyle -eq "badge")
    # the state itself has not changed, so the probe key is unchanged and Apply-Summary would
    # return before handing over the new icon
    $script:lastKey = ""
    Update-Tray
}

$miIconBird.add_Click({ Set-IconStyle "bird" })
$miIconBadge.add_Click({ Set-IconStyle "badge" })

$miRules.add_Click({ Start-Process notepad.exe $Blocked })
$miLog.add_Click({ Start-Process notepad.exe $LogFile })
$miIni.add_Click({
    Sync-Settings | Out-Null
    Start-Process notepad.exe $Toml
})
$miVpnDir.add_Click({
    $dir = Get-VpnDir
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force $dir | Out-Null }
    Start-Process explorer.exe $dir
})
# results are read where they are produced, and kept in logs\ for later
$miCheck.add_Click({ Start-Process powershell.exe -ArgumentList "-NoProfile","-ExecutionPolicy","Bypass","-File","`"$Bin\tools\report.ps1`"","-Script","nettest.py" })
$miSpeed.add_Click({ Start-Process powershell.exe -ArgumentList "-NoProfile","-ExecutionPolicy","Bypass","-File","`"$Bin\tools\report.ps1`"","-Script","speedtest.py" })

# One control for the updater: it asks when it does not know, and installs when it does.
# A click that only checks keeps the menu open and says nothing in a balloon - the answer is
# written on this line, which is the whole point of the line.
$script:updateTip = ""

# The check runs in its own process. It used to run on the UI thread, which froze the menu for
# the second the request takes and queued a second click behind the first; now a click returns
# at once, and a click while one is running is ignored.
$script:checkProc = $null
function Start-UpdateCheck {
    if ($script:checkProc) {
        try { if (-not $script:checkProc.HasExited) { return } } catch { }
        try { $script:checkProc.Dispose() } catch { }
        $script:checkProc = $null
    }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $PythonExe
    $psi.Arguments = '"' + (Join-Path $Bin "scripts\update.py") + '" --check'
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    try { $script:checkProc = [System.Diagnostics.Process]::Start($psi) } catch { $script:checkProc = $null }
    # say so at once: the line is what the person is looking at while the request is in flight
    if ($script:checkProc) { Update-VersionLine }
}

$miVersion.add_Click({
    if ($miVersion.Text -like "*(update available)*") {
        # this one is meant to close: a console opens and the installer takes over
        $script:holdMenu = $false
        $menu.Close()
        Start-Process -FilePath $Bat -ArgumentList "update"
        return
    }
    Start-UpdateCheck
})

$miQuit.add_Click({
    # Leave the machine as it was found: rules gone, adapter back to what Windows had. The
    # resolver keeps running, and that is deliberate. The tray cannot stop a service - it runs
    # with a limited token and the service's DACL allows query only, so the old `sc.exe stop`
    # here never did anything except print a balloon claiming it had. Leaving it running is also
    # the safer state: a stopped resolver behind a restored adapter is dead DNS at the next
    # logon, when apply points the adapter back at 127.0.0.1 before anything has started it.
    # `dnsroute.bat stop` is the verb that really stops it.
    try {
        Set-Setting "route.dns" "cloudflare" | Out-Null
        if (Invoke-Task "dnsroute-apply") { Start-Sleep -Seconds 4 }
        $notify.ShowBalloonTip(2500, "dnsroute", "paused - DNS restored", "None")
        Start-Sleep -Milliseconds 900
    } finally {
        $notify.Visible = $false
        [System.Windows.Forms.Application]::Exit()
    }
})

# --- assemble --------------------------------------------------------------------
foreach ($i in @($miResolver, $miDns, $miNames, $miKeep, $miVpn, $miVersion)) { [void]$menu.Items.Add($i) }
[void]$menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
[void]$menu.Items.Add($miBypass)
[void]$menu.Items.Add($miTakeDns)
[void]$menu.Items.Add($miScopeListed)
[void]$menu.Items.Add($miScopeAll)
[void]$menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
[void]$menu.Items.Add($miVpnDir)
[void]$menu.Items.Add($miTools)
[void]$menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
[void]$menu.Items.Add($miQuit)

function Update-VpnItems {
    foreach ($mi in $script:miVpnScopes) {
        try { [void]$menu.Items.Remove($mi); $mi.Dispose() } catch { }
    }
    $script:miVpnScopes = @()
    $show = Show-Vpn
    Set-ItemShown $miVpn $show
    Set-ItemShown $miVpnDir $show
    if (-not $show) { return }

    $configs = Get-VpnConfigs
    $active = Cfg "vpn.config"
    $idx = $menu.Items.IndexOf($miScopeAll) + 1
    if ($configs.Count -eq 0) {
        $mi = New-StatusItem ("no .conf files in " + (Split-Path -Leaf (Get-VpnDir)))
        $menu.Items.Insert($idx, $mi)
        $script:miVpnScopes += $mi
        return
    }
    foreach ($c in $configs) {
        $mi = New-Object System.Windows.Forms.ToolStripMenuItem ("Route listed domains + vpn: " + $c.BaseName)
        $mi.Tag = $c.BaseName
        $mi.Checked = ($active -eq $c.BaseName)
        $mi.add_Click({ Set-VpnScope $this.Tag })
        $mi.ToolTipText = "Blocked names go through this WireGuard config; every other name keeps the normal route."
        $menu.Items.Insert($idx, $mi)
        $idx++
        $script:miVpnScopes += $mi
    }
}

Update-VpnItems

# `-DumpMenu` prints the menu exactly as it would be drawn and exits, so a menu change can
# be checked without opening it by hand.
if ($DumpMenu) {
    Sync-Settings | Out-Null
    Update-VpnItems
    function Show-Items($items, [string]$indent) {
        foreach ($i in $items) {
            if ($i.GetType().Name -like "*Separator*") { $indent + "----"; continue }
            if ($script:hidden[$i]) { $indent + "(hidden) " + $i.Text; continue }
            $indent + ("[{0}] {1}" -f $(if ($i.Checked) { "x" } else { " " }), $i.Text)
            if ($i.DropDownItems.Count) { Show-Items $i.DropDownItems ($indent + "    ") }
        }
    }
    Show-Items $menu.Items ""
    exit 0
}

# --- icon ------------------------------------------------------------------------
$notify = New-Object System.Windows.Forms.NotifyIcon
$notify.Icon = $icoDown
$notify.Text = "dnsroute"
$notify.ContextMenuStrip = $menu
# a screenshot run draws the menu off screen and must not add an icon to the notification area
$notify.Visible = -not $Inspect

# Starting the app means on. A pause (or "stop everything") from an earlier session is not
# carried into this one, so launching it always leaves the machine in the state the ticked
# settings describe instead of silently staying paused.
if ((Cfg "route.dns" "dnsroute").ToLower() -eq "cloudflare" -and -not $Once -and -not $ShotMenu) {
    # Starting the app means on: a pause from an earlier session is not carried into this one.
    # Restart first, for the same reason the pause toggle does: apply points the adapter at
    # 127.0.0.1 and nothing guarantees the resolver is running after `dnsroute.bat stop`.
    Set-Setting "route.dns" "dnsroute" | Out-Null
    Write-TrayLog "cleared the pause left by a previous session"
    Invoke-Task "dnsroute-restart" | Out-Null
    Start-Sleep -Milliseconds 700
    Invoke-Task "dnsroute-apply" | Out-Null
}

# --- refresh: copy a finished probe into the widgets (no I/O on this thread) ------
$script:lastState = ""
$script:lastKey   = ""
$script:lastApply = [datetime]::MinValue
$script:job       = $null
$script:lastStart = [datetime]::MinValue

function Test-Newer([string]$candidate, [string]$current) {
    # The state file can be stale: it was written before an update landed, and nothing rewrites
    # it until the next daily check. The menu must not offer the version it is already running,
    # so the comparison is made here, against the VERSION this install actually has.
    try {
        if (-not $current) { return $true }   # nothing to compare against: trust the file
        $a = [version]($candidate -replace '[^0-9.].*$', '')
        $b = [version]($current -replace '[^0-9.].*$', '')
        return ($a -gt $b)
    } catch { return $false }
}

function Update-VersionLine {
    # --- version and update in one line. It is the updater's only control; the two times it
    # knows - when it last asked, when it will ask again - live in the tooltip.
    $upd = $null
    $updFile = Join-Path $Data "state\update.json"
    if (Test-Path $updFile) { try { $upd = Get-Content $updFile -Raw | ConvertFrom-Json } catch { } }
    $when = "never checked"
    $next = ""
    if ($upd -and $upd.checked) {
        try {
            $age = (Get-Date) - [datetime]$upd.checked
            $when = if ($age.TotalMinutes -lt 2) { "checked just now" }
                    elseif ($age.TotalHours -lt 1) { "checked " + [int]$age.TotalMinutes + " min ago" }
                    elseif ($age.TotalHours -lt 48) { "checked " + [int]$age.TotalHours + " h ago" }
                    else { "checked " + [int]$age.TotalDays + " d ago" }
            $left = [int][Math]::Max(0, 24 - $age.TotalHours)
            $next = if ($left -le 0) { "the next check is due now" } else { "the next check is in about $left h" }
        } catch { }
    }
    $head = "version: " + $(if ($Version) { $Version } else { "-" })
    $tip = ""
    $asking = $false
    if ($script:checkProc) { try { $asking = -not $script:checkProc.HasExited } catch { } }
    if ($asking) {
        # the answer is a second away; "(up to date)" while it asks reads as if the click did
        # nothing, so the line says what it is doing
        $miVersion.Text = $head + " (checking...)"
        $miVersion.ForeColor = [System.Drawing.SystemColors]::GrayText
        $miVersion.Font = $menu.Font
        $tip = "Asking GitHub whether a newer release exists."
    } elseif ($upd -and $upd.newer -and (Test-Newer $upd.latest $Version)) {
        if (-not $script:updateFont) {
            $script:updateFont = New-Object System.Drawing.Font($menu.Font, [System.Drawing.FontStyle]::Bold)
        }
        $miVersion.Text = $head + " (update available)"
        $miVersion.ForeColor = [System.Drawing.Color]::FromArgb(0, 145, 0)
        $miVersion.Font = $script:updateFont
        $tip = $upd.latest + " is available. Click to install it - one admin prompt, and the settings, the list and the tunnels are kept. Last " + $when + "; " + $next + "."
    } elseif ($upd -and $upd.error) {
        $miVersion.Text = $head + " (check failed)"
        $miVersion.ForeColor = [System.Drawing.SystemColors]::GrayText
        $miVersion.Font = $menu.Font
        $tip = "GitHub could not be reached: " + $upd.error + ". Last " + $when + "; " + $next + ". Click to try again."
    } elseif ($upd) {
        $miVersion.Text = $head + " (up to date)"
        $miVersion.ForeColor = [System.Drawing.SystemColors]::GrayText
        $miVersion.Font = $menu.Font
        $tip = "The newest release. Last " + $when + "; " + $next + ". Click to check now."
    } else {
        $miVersion.Text = $head + " (not checked yet)"
        $miVersion.ForeColor = [System.Drawing.SystemColors]::GrayText
        $miVersion.Font = $menu.Font
        $tip = "Asks GitHub once a day whether a newer release exists. Click to check now."
    }
    $script:updateTip = $tip
    $miVersion.ToolTipText = $tip
}

function Apply-Summary($sum) {
    $script:lastApply = Get-Date

    Update-VersionLine

    if ($sum.state -ne $script:lastState) {
        Write-TrayLog "state $($sum.state)  $($sum.discord)"
        $script:lastState = $sum.state
    }

    $key = "$($sum.state)|$($sum.resolver)|$($sum.dns)|$($sum.rules)|$($sum.paused)|$($sum.age)"
    if ($key -eq $script:lastKey) { return }
    $script:lastKey = $key

    switch ($sum.state) {
        "active"   { $notify.Icon = $script:icoActive }
        "idle"     { $notify.Icon = $script:icoIdle }
        "degraded" { $notify.Icon = $script:icoDegraded }
        "paused"   { $notify.Icon = $script:icoPaused }
        default    { $notify.Icon = $script:icoDown }
    }

    $miResolver.Text = $sum.resolver
    $miDns.Text      = $sum.dns

    # every component gets a line, so a broken one is visible instead of silent
    $miNames.Text = "names: " + $sum.rules + " routed"
    $miNames.ToolTipText = "How many names the routing table sends to Cloudflare. The list file itself can hold more."

    # one health line instead of two: the keep-alive restarts the resolver, the watcher puts
    # the rules back after a VPN or a network change. Both are "the background parts".
    # the heartbeat, not the log: ensure only writes to its log when it changes something,
    # so a quiet hour read as a dead task
    $ensureBeat = Join-Path $Data "state\ensure.json"
    $ageK = 9999
    if (Test-Path $ensureBeat) { $ageK = [int]((Get-Date) - (Get-Item $ensureBeat).LastWriteTime).TotalSeconds }
    elseif (Test-Path (Join-Path $Data "logs\ensure.log")) {
        $ageK = [int]((Get-Date) - (Get-Item (Join-Path $Data "logs\ensure.log")).LastWriteTime).TotalSeconds
    }
    $beatMin = $sum.age
    if ($ageK -lt 150 -and $beatMin -lt 10) {
        $miKeep.Text = "background: ok, checked " + $ageK + " s ago"
    } elseif ($ageK -ge 150) {
        $miKeep.Text = "background: last check " + [int]($ageK / 60) + " min ago"
    } else {
        $miKeep.Text = "background: watcher silent for " + $beatMin + " min"
    }
    $miKeep.ToolTipText = "Runs every minute: restarts the resolver if it stops answering, and puts the routing rules back when Windows or a VPN wipes them. If neither works it hands DNS back to 1.1.1.1 - the dead man's switch."

    if (Show-Vpn) {
        $conf = @(Get-VpnConfigs)
        $vpnOn = Cfg "vpn.config"
        $miVpn.Text = if ($vpnOn) { "vpn: " + $vpnOn + " (blocked names only)" }
                      elseif ($conf.Count -eq 0) { "vpn: no configs in " + (Split-Path -Leaf (Get-VpnDir)) }
                      else { "vpn: " + $conf.Count + " config(s) ready" }
        $miVpn.ToolTipText = "WireGuard configs found in " + (Get-VpnDir) + ". One can be active at a time."
    }
    foreach ($mi in $script:miVpnScopes) {
        if ($mi.Tag) { $mi.Checked = ((Cfg "vpn.config") -eq $mi.Tag) }
    }


    $miScopeListed.Checked = $listed
    $miScopeAll.Checked = -not $listed
    $miIconBird.Checked = ($script:iconStyle -eq "bird")
    $miIconBadge.Checked = ($script:iconStyle -eq "badge")
    $miIconBird.ToolTipText = "The dove itself takes the state colour: green routing, amber paused or degraded, grey down. The default."
    $miIconBadge.ToolTipText = "A white dove with a dot in the bottom-right corner, the way the icon looked before the dove was coloured."
    $miScopeListed.ToolTipText = "Only the names in the list go to Cloudflare. A blocked site you have never opened shows the block page once, then it is added."
    $miScopeAll.ToolTipText = "Every name goes to Cloudflare, so nothing is blocked even on a first visit. Your other lookups leave the ISP's resolver too."
    $miVpnDir.ToolTipText = "Where WireGuard configs go. One file per tunnel; each one becomes a routing scope of its own."
    $miIni.ToolTipText = "dnsroute.toml: every setting in one place. A command line flag overrides it for one run."

    $miBypass.Checked = -not $sum.paused
    # never a dead control: if DNS belongs to somebody else the tooltip says who, and the
    # line below the switch offers to take it back
    $miBypass.Enabled = $true
    # What unticking does depends on what the adapter had before dnsroute took it, so the
    # sentence names the actual address instead of promising "the ISP resolver" or
    # "Cloudflare" and being wrong half the time.
    # instant.json carries the address dnsroute found, and whether going back to it would
    # put the blocks back - decided once when it was recorded, so this costs a file read
    $saved, $safeBack = @(), $false
    try {
        if (Test-Path $InstantFile) {
            $inst = Get-Content $InstantFile -Raw | ConvertFrom-Json
            $saved = @($inst.servers | Where-Object { $_ })
            $safeBack = [bool]$inst.safe
        }
    } catch { }
    $backTo = if ($sum.paused) { ($sum.dns -replace '^dns: ', '' -replace ' - .*$', '') }
              elseif ($saved.Count -and $safeBack) { $saved -join ", " }
              else { "1.1.1.1, 1.0.0.1" }
    $miBypass.ToolTipText = "Ticked: every lookup goes to dnsroute on 127.0.0.1, so blocked names resolve. " +
        "Unticked: the rules are removed and DNS goes back to " + $backTo + "."
    Set-ItemShown $miTakeDns ($sum.ownerName -eq "manual")
    $miTakeDns.Text = "Use dnsroute instead of " + ($sum.dns -replace '^dns: ', '' -replace ' - set by hand$', '')
    $miTakeDns.ToolTipText = "Sets this adapter to 127.0.0.1 and routes every name. What was there is remembered in state\manual-dns.txt."
    $tip = $sum.tip
    if ($tip.Length -gt 63) { $tip = $tip.Substring(0, 63) }
    $notify.Text = $tip
}

$script:toldAboutManualDns = $false

# A save of dnsroute.toml is noticed within a second and applied without a menu item. The
# check is a stat of one file on a timer that is already running; a FileSystemWatcher would
# need PowerShell's event queue to be pumped inside the WinForms loop, which is the flaky
# part of that approach and buys nothing at this size.
$script:tomlSeen = [datetime]::MinValue
function Watch-Settings {
    $stamp = if (Test-Path $Toml) { (Get-Item $Toml).LastWriteTimeUtc } else { [datetime]::MinValue }
    if ($stamp -eq $script:tomlSeen) { return }
    $first = ($script:tomlSeen -eq [datetime]::MinValue)
    $script:tomlSeen = $stamp
    if ($first) { return }
    Write-TrayLog "dnsroute.toml changed"
    # A setting this version added, renamed or dropped is put right before the menu reads the
    # file: what a person edits has to be what the program reads. It is a no-op when the file
    # is already in the shape this version writes, which is the usual case.
    $null = (& $PythonExe $ConfigPy --reconcile 2>&1 | Out-String)
    if (Test-Path $Toml) { $script:tomlSeen = (Get-Item $Toml).LastWriteTimeUtc }
    Sync-Settings -Force | Out-Null
    # the icon style is a setting like any other: an edit to the file shows up without a
    # restart. No Update-Tray here - it runs the whole probe on this thread - so the probe key
    # is cleared instead and the next poll, at most 2.5 s away, hands the new icon over.
    $wantIcon = Cfg "tray.icon" "bird"
    $wantIcon = if ("$wantIcon" -match "badge") { "badge" } else { "bird" }
    if ($wantIcon -ne $script:iconStyle) { New-IconSet; $script:lastKey = "" }
    # a settings change can move DNS, and the cached answer about who owns it would then be
    # the previous owner
    Remove-Item (Join-Path $Data "state\owner.json") -Force -ErrorAction SilentlyContinue
    # no balloon on success: a hot setting is meant to be invisible. A failure is the one
    # thing worth interrupting for, because the file now says something the machine is not doing.
    if (-not (Invoke-Task "dnsroute-apply")) {
        $notify.ShowBalloonTip(4000, "dnsroute", "settings saved, but the apply task did not run", "Warning")
    }
    # no Update-Tray here: that runs the whole probe on this thread. The next poll is at most
    # 2.5 s away and the menu is closed while this runs, so there is nothing to repaint yet.
}

function Update-Tray {
    $sum = Get-Summary
    Apply-Summary $sum
    # A hand-set DNS is worth one balloon: the installer asks, but it can be answered "no",
    # missed, or the value can be set afterwards by a VPN that has since been closed.
    if (-not $script:toldAboutManualDns -and $sum.ownerName -eq "manual") {
        $script:toldAboutManualDns = $true
        $where = if ($sum.ownerSource) { $sum.ownerSource } else { "set outside dnsroute" }
        $notify.ShowBalloonTip(6000, "dnsroute",
            ("DNS is " + ($sum.dns -replace '^dns: ', '') + " - " + $where + ". Open this menu to take it over."),
            "Info")
    }
}

$script:pool = $null
try {
    $script:pool = [runspacefactory]::CreateRunspacePool(1, 1)
    $script:pool.Open()
} catch { $script:pool = $null }

function Start-Poll {
    if ($script:job) { return }
    try {
        $ps = [powershell]::Create()
        if ($script:pool) { $ps.RunspacePool = $script:pool }
        [void]$ps.AddScript($FetchScript.ToString())
        [void]$ps.AddArgument($Root)
        [void]$ps.AddArgument($Blocked)
        [void]$ps.AddArgument($BlockIps)
        [void]$ps.AddArgument($Heartbeat)
        [void]$ps.AddArgument($PythonExe)
        [void]$ps.AddArgument((Cfg "route.dns" "dnsroute").ToLower() -eq "cloudflare")
        [void]$ps.AddArgument((Cfg "route.scope" "all").ToLower() -eq "listed")
        $script:job = @{ PS = $ps; Handle = $ps.BeginInvoke(); Started = Get-Date }
        $script:lastStart = Get-Date
    } catch { $script:job = $null }
}

function Poll-Done {
    if (-not $script:job) { return $false }
    if (-not $script:job.Handle.IsCompleted) { return $false }

    $job = $script:job
    $script:job = $null
    $raw = $null
    try {
        $r = $job.PS.EndInvoke($job.Handle)
        if ($r.Count) { $raw = $r[$r.Count - 1] }
    } catch {
        Write-TrayLog "poll: $($_.Exception.Message)"
    }
    try { $job.PS.Dispose() } catch { }

    if ($raw -isnot [hashtable]) {
        if ($null -ne $raw) { Write-TrayLog "poll: unexpected result $($raw.GetType().Name)" }
        return $false
    }
    if ($job.Started -lt $script:lastApply) { return $false }
    Apply-Summary (Format-Summary $raw)
    return $true
}

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 1000
$timer.add_Tick({
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        # the check finished: the answer is in state\update.json, so one line repaints - and it
        # repaints while the menu is open, which is where the person is looking
        if ($script:checkProc -and $script:checkProc.HasExited) {
            try { $script:checkProc.Dispose() } catch { }
            $script:checkProc = $null
            Update-VersionLine
        }
        if ($menu.Visible) { return }
        Watch-Settings
        if (Poll-Done) { return }
        $every = if ($script:lastState -eq "down") { 6000 } else { 2500 }
        if (-not $script:job -and ((Get-Date) - $script:lastStart).TotalMilliseconds -ge $every) { Start-Poll }
    } catch {
        Write-TrayLog "tray tick: $($_.Exception.Message)"
    } finally {
        if ($sw.ElapsedMilliseconds -gt 200) { Write-TrayLog "slow tick: $($sw.ElapsedMilliseconds) ms" }
    }
})
$timer.Start()

$menu.add_Opening({
    try { Sync-Settings | Out-Null; Update-VpnItems } catch { }
    # Closing clears the tooltip text to get rid of a lingering tip; the last computed one is
    # put back here, without probing anything
    try { $miVersion.ToolTipText = $script:updateTip } catch { }
    try { Poll-Done } catch { }
})

# The version line is an ordinary menu item, and a menu item closes the drop-down on click by
# design. That close is cancelled while $script:holdMenu is set, so the answer can appear on the
# line with the menu still open. The flag is cleared when the pointer leaves the menu (an outside
# click closes as usual) and when any other item is clicked; Esc is handled so the menu can
# always be dismissed while the pointer sits on the version line.
$script:holdMenu = $false
$miVersion.add_MouseDown({ $script:holdMenu = $true })
$menu.add_ItemClicked({
    param($s, $e)
    if ($e.ClickedItem -ne $miVersion) { $script:holdMenu = $false }
})
$menu.add_MouseLeave({
    $script:holdMenu = $false
    # leaving the menu takes the hot state with it: the strip keeps its last hot item when the
    # pointer leaves upward from the first row, so the menu is repainted and the renderer
    # decides from where the pointer actually is
    $menu.Invalidate()
})
$menu.add_MouseEnter({
    $menu.Invalidate()
})
# a row that is no longer hot must not keep its outline: when the pointer is anywhere else in
# the menu, repaint just that one row - the strip usually does it, this makes sure
$menu.add_MouseMove({
    param($s, $e)
    if (-not $miVersion.Bounds.Contains($e.Location)) { $menu.Invalidate($miVersion.Bounds) }
})
$menu.add_KeyDown({
    param($s, $e)
    if ($e.KeyCode -eq [System.Windows.Forms.Keys]::Escape) { $script:holdMenu = $false; $menu.Close() }
})

$menu.add_Closing({
    param($s, $e)
    if ($script:holdMenu) { $e.Cancel = $true; return }
    # a ToolStrip tooltip outlives the menu that showed it; clearing the text does not hide one
    # already on screen, so the strip's own ToolTip is told to go
    $miVersion.ToolTipText = ""
    try {
        $tipProp = [System.Windows.Forms.ToolStrip].GetProperty("ToolTip",
            [System.Reflection.BindingFlags]"NonPublic,Instance")
        $tip = $tipProp.GetValue($menu)
        if ($tip) { $tip.Hide($menu) }
    } catch { }
})

$script:ctx = New-Object System.Windows.Forms.ApplicationContext
Update-Tray

if ($ShotMenu) {
    # Off screen and drawn into a bitmap, not copied off the screen: nothing appears over
    # whatever the person is doing, and the result is the same menu the tray shows.
    try {
        $menu.Show((New-Object System.Drawing.Point -4000, -4000))
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 350
        $bmp = New-Object System.Drawing.Bitmap $menu.Width, $menu.Height
        $menu.DrawToBitmap($bmp, (New-Object System.Drawing.Rectangle 0, 0, $menu.Width, $menu.Height))
        $bmp.Save($ShotMenu, [System.Drawing.Imaging.ImageFormat]::Png)
        $bmp.Dispose(); $menu.Close()
    } catch {
        Write-Host "screenshot failed: $($_.Exception.Message)"
    }
    exit 0
}

[System.Windows.Forms.Application]::Run($script:ctx)
