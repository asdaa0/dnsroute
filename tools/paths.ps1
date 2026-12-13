# paths.ps1 - where everything lives, in one place, dot-sourced by the scripts in tools\.
#
#   $Root   the program            %LOCALAPPDATA%\Programs\dnsroute
#   $Bin    the read-only parts    $Root\bin   (a checkout has everything in $Root)
#   $Data   everything of yours    %APPDATA%\dnsroute
#
# The split is what an uninstall has to respect: the program goes, and inside $Data only
# logs\ and state\ go with it. The settings, the list and the tunnels stay.
#
# A checkout keeps $Data beside the code, so developing never writes into the user profile.
# A caller that already knows where it is installing to (setup.ps1) sets $Root first.

if (-not $Root) {
    $Root = Split-Path -Parent $PSScriptRoot
    if ((Split-Path -Leaf $Root) -ieq "bin") { $Root = Split-Path -Parent $Root }
}

$Bin = if (Test-Path (Join-Path $Root "bin")) { Join-Path $Root "bin" } else { $Root }
$Installed = $Bin -ne $Root

$Data = if ($Installed) {
    Join-Path ([Environment]::GetFolderPath("ApplicationData")) "dnsroute"
} else {
    Join-Path $Root "data"
}
