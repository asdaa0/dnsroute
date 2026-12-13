# tools/probe-suffix.ps1 - does an NRPT namespace cover subdomains, and in which form?
$out = Join-Path (Split-Path $PSScriptRoot -Parent) "logs\suffix-probe.log"
function Say($m) { Add-Content -Path $out -Value $m; Write-Host $m }
Set-Content -Path $out -Value "probe $(Get-Date -Format s)"
function Test($ns) {
    $r = $null
    try { $r = Add-DnsClientNrptRule -Namespace $ns -NameServers "127.0.0.1" -Comment "probe" -ErrorAction Stop } catch { Say ("add $ns FAILED: " + $_.Exception.Message); return }
    Start-Sleep -Milliseconds 500
    ipconfig /flushdns | Out-Null
    $a = (Resolve-DnsName "i.4cdn.org" -Type A -ErrorAction SilentlyContinue).IPAddress -join ","
    Say ("namespace '" + $ns + "' -> i.4cdn.org = " + $a)
    Remove-DnsClientNrptRule -Name $r.Name -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 300
    ipconfig /flushdns | Out-Null
}
Test "4cdn.org"
Test ".4cdn.org"
Test "*.4cdn.org"
Test "i.4cdn.org"
$a = (Resolve-DnsName "i.4cdn.org" -Type A -ErrorAction SilentlyContinue).IPAddress -join ","
Say ("after cleanup -> " + $a)
Say "done"
