# A throwaway Chromium profile for testing rules with a guaranteed cold DNS cache.
#
# Chrome caches resolved names in memory for about a minute, which is why an edited rule
# looks like it "hasn't taken" until you wait. This kills the test instance, flushes the
# Windows cache and starts again, so every run is a true first visit. It uses its own
# profile directory, so your real Chrome - history, logins, extensions - is never touched.
#
#   tools\testbrowser.ps1 [-Url https://...] [-Keep] [-Flush:$false]

param(
    [string]$Url = "",
    [switch]$Keep,
    [bool]$Flush = $true
)

# Where things are comes from paths.ps1: in a checkout everything is beside the code, in an
# install the program is under bin\ and the list, the logs and the test profile are in
# %APPDATA%\dnsroute. Reading the list from the program folder is what made this page empty
# on a real install.
. (Join-Path $PSScriptRoot "paths.ps1")

$Profile = Join-Path $Data "state\test-profile"
$Bench   = Join-Path $Data "state\bench.html"

function Log($msg) {
    $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-ddTHH:mm:ss"), $msg
    New-Item -ItemType Directory -Force (Join-Path $Data "logs") | Out-Null
    Add-Content -Path (Join-Path $Data "logs\testbrowser.log") -Value $line
    Write-Host $msg
}

$candidates = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    (Join-Path $Bin "vendor\chromium\chrome.exe")
)
$exe = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $exe) { Log "no chromium binary found"; exit 1 }

# one instance at a time: this is what makes the DNS cache cold on every run
Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*$Profile*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 400

if ($Flush) {
    & ipconfig /flushdns 2>&1 | Out-Null
    Log "windows dns cache flushed"
}

if (-not $Url) {
    # a bench page with the current rules, so a rule edit can be checked in one click
    $domains = Get-Content (Join-Path $Data "blocked-domains.txt") |
        ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith("#") } | Sort-Object -Unique
    $rows = ($domains | ForEach-Object {
        "<tr><td><a href='https://$_' target='_blank'>$_</a></td><td class='t' data-host='$_'>-</td></tr>"
    }) -join "`n"
    $html = @"
<!doctype html><meta charset='utf-8'><title>dnsroute bench</title>
<style>
 body{font:14px/1.5 system-ui;margin:24px;background:#111;color:#eee}
 table{border-collapse:collapse;min-width:420px}
 td,th{padding:6px 10px;border-bottom:1px solid #333;text-align:left}
 a{color:#7dd3fc} .t{font-variant-numeric:tabular-nums;color:#a3e635}
 button{font:inherit;padding:6px 14px;border-radius:6px;border:1px solid #444;background:#1d1d1d;color:#eee;cursor:pointer}
 small{color:#888}
</style>
<h3>dnsroute bench</h3>
<p><small>Generated $(Get-Date -Format 'HH:mm:ss') from blocked-domains.txt. Each row is fetched with cache disabled; the number is the time to a response.</small></p>
<button id='run'>Time every domain</button>
<table><thead><tr><th>domain</th><th>ms</th></tr></thead><tbody>
$rows
</tbody></table>
<script>
document.getElementById('run').onclick = async () => {
  for (const cell of document.querySelectorAll('td.t')) {
    const host = cell.dataset.host; cell.textContent = '...';
    const t0 = performance.now();
    try {
      await fetch('https://' + host + '/favicon.ico?_=' + Date.now(), {mode:'no-cors', cache:'no-store'});
      cell.textContent = Math.round(performance.now() - t0);
    } catch (e) { cell.textContent = 'fail'; }
  }
};
</script>
"@
    Set-Content -Path $Bench -Value $html -Encoding UTF8
    $Url = "file:///" + ($Bench -replace "\\", "/")
    Log "opening bench page"
}

$args = @(
    "--user-data-dir=$Profile",
    "--no-first-run", "--no-default-browser-check", "--disable-sync",
    "--disable-background-networking", "--disable-component-update",
    "--disable-default-apps", "--disable-extensions",
    "--disk-cache-size=1", "--media-cache-size=1", "--dns-prefetch-disable",
    "--disable-features=AsyncDns,DnsOverHttps,UseDnsHttpsSvcb",
    "--new-window", $Url
)
if (-not $Keep) { Log ("launching " + (Split-Path -Leaf $exe) + " -> " + $Url) }
Start-Process -FilePath $exe -ArgumentList $args
