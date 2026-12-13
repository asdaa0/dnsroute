# console.ps1 - how the setup window reads.
#
# The time, then the sentence wrapped to a measure that is comfortable at any window width.
# Unwrapped, a long sentence runs to the window edge, the next one starts under it, and a whole
# install looks like one block of text with no seams. Phases are separated by a rule, not by a
# gap: a gap is invisible in a scrolled-back log and costs a line of height for nothing.
#
# Dot-sourced by setup.ps1, install.ps1 and finish-setup.ps1, so all three read the same.

function Get-ConsoleWidth {
    $w = 0
    # the preview harness sets this so a width can be reviewed without resizing a window
    try { $w = [int]$env:DNSROUTE_CONSOLE_WIDTH } catch { }
    if (-not $w) { try { $w = [int]$Host.UI.RawUI.WindowSize.Width } catch { } }
    if ($w -lt 40) { $w = 100 }     # no console to ask, or something odd: a sane default
    if ($w -gt 96) { $w = 96 }      # past this a line is hard to track back to its start
    return $w
}

function Split-ForConsole([string]$Text) {
    $width = Get-ConsoleWidth
    $lines = @()
    $line = ""
    foreach ($word in ($Text -split '\s+')) {
        if (-not $word) { continue }
        if (-not $line) { $line = $word }
        elseif (($line.Length + 1 + $word.Length) -le $width) { $line = $line + " " + $word }
        else { $lines += $line; $line = $word }
    }
    if ($line) { $lines += $line }
    if ($lines.Count -eq 0) { $lines = @("") }
    return $lines
}

# whether anything has been printed yet, so the first step does not open with a blank line
$script:ConsoleStarted = $false

# Colour and glyphs are additions to the text, never the message. Four colours, four meanings,
# and nothing decorative: if every line is coloured, none of them is. NO_COLOR or a redirected
# stream turns the colour off; DNSROUTE_ASCII swaps the four glyphs for words, for a console
# whose font cannot draw them.
$script:UseColor = $true
if ($env:NO_COLOR) { $script:UseColor = $false }
try { if ([Console]::IsOutputRedirected) { $script:UseColor = $false } } catch { }
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$script:G = @{ ok = [char]0x2713; warn = [char]0x26A0; fail = [char]0x2717; next = [char]0x2192 }
if ($env:DNSROUTE_ASCII) { $script:G = @{ ok = "ok"; warn = "!"; fail = "x"; next = "->" } }

# the time in front of the first line, eight spaces under it for the rest, so a wrapped
# sentence still reads as one thing
function Show-Line {
    param([string]$Message, [string]$Color = "", [string]$Glyph = "")
    if ($Glyph) { $Message = $Glyph + " " + $Message }
    if (-not $script:UseColor) { $Color = "" }
    $stamp = (Get-Date -Format "HH:mm:ss") + "  "
    $hang = " " * 8
    $lines = @(Split-ForConsole $Message)
    for ($i = 0; $i -lt $lines.Count; $i++) {
        $prefix = if ($i -eq 0) { $stamp } else { $hang }
        if ($Color) { Write-Host ($prefix + $lines[$i]) -ForegroundColor $Color }
        else { Write-Host ($prefix + $lines[$i]) }
    }
    $script:ConsoleStarted = $true
}

# A rule, and only where a phase starts - three or four per install, not between every line.
# A rule survives being copied into a log or a bug report, where a blank line does not; it also
# says "the thing above is finished" without spending a line of height on saying it.
function Show-Break {
    if (-not $script:ConsoleStarted) { return }
    $rule = "-" * [Math]::Min((Get-ConsoleWidth), 96)
    Write-Host $rule -ForegroundColor DarkGray
}

function Show-Ok([string]$Message)   { Show-Line $Message "Green"  $script:G.ok }
function Show-Warn([string]$Message) { Show-Line $Message "Yellow" $script:G.warn }
function Show-Fail([string]$Message) { Show-Line $Message "Red"    $script:G.fail }
function Show-Next([string]$Message) { Show-Line $Message ""       $script:G.next }
