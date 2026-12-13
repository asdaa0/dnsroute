# report.ps1 - run one of the diagnostic scripts in a visible window, and log it too.
#
# Reading the answer where it is produced is the point of running it, so this opens a console,
# prints the result, and waits for a key instead of closing the moment the script ends. The
# same text is teed into logs\.

param(
    [Parameter(Mandatory)][string]$Script
)

. (Join-Path $PSScriptRoot "paths.ps1")

$pyFile = Join-Path $Data "state\pythonw.txt"
$exe = "python.exe"
if (Test-Path $pyFile) {
    $recorded = (Get-Content $pyFile -Raw).Trim()
    if ($recorded) { $exe = $recorded -replace 'pythonw\.exe$', 'python.exe' }
}
if (-not (Test-Path $exe)) { $exe = "python.exe" }

$name = [IO.Path]::GetFileNameWithoutExtension($Script)
$log  = Join-Path $Data ("logs\" + $name + ".log")
$path = Join-Path $Bin ("scripts\" + $Script)

Write-Host ("dnsroute: " + $name) -ForegroundColor Cyan
Write-Host ("script:   " + $path) -ForegroundColor DarkGray
Write-Host ("log:      " + $log) -ForegroundColor DarkGray
Write-Host ""

try {
    if (-not (Test-Path $path)) { throw ("missing script: " + $path) }
    & $exe $path 2>&1 | Tee-Object -FilePath $log
} catch {
    Write-Host ("failed: " + $_.Exception.Message) -ForegroundColor Red
}

Write-Host ""
Write-Host "finished - the result above stays on screen, and is in the log" -ForegroundColor DarkGray
Read-Host "Press Enter to close"
