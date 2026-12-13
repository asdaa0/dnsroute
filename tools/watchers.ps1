# tools/watchers.ps1 - list or stop the watcher processes.
#
# Exists because a shell command that mentions the script path matches its own command line
# and kills itself; keeping the pattern in a file avoids that entirely.
#
#   tools\watchers.ps1            list
#   tools\watchers.ps1 -Stop      stop them all
#
# A watcher started by the scheduled task runs as SYSTEM, and a normal user cannot read its
# command line (it comes back empty), so matching on CommandLine alone misses it. The
# heartbeat file carries the pid, which is the reliable handle.

param([switch]$Stop)

$root = Split-Path -Parent $PSScriptRoot
$hb = Join-Path $root "state\watcher.json"
$beatPid = $null
if (Test-Path $hb) {
    try { $beatPid = (Get-Content $hb -Raw | ConvertFrom-Json).pid } catch { }
}

$procs = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
    Where-Object {
        ($_.CommandLine -and $_.CommandLine -match 'scripts[\\/]watch[a-z]*\.py') -or
        ($beatPid -and $_.ProcessId -eq $beatPid)
    }

foreach ($p in $procs) {
    $owner = (Invoke-CimMethod -InputObject $p -MethodName GetOwner)
    $note = if ($p.CommandLine) { "" } else { "  (command line not readable - SYSTEM task)" }
    "{0}  {1}  {2}\{3}{4}" -f $p.ProcessId, $p.CreationDate, $owner.Domain, $owner.User, $note
    if ($Stop) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
}
if (-not $procs) { "no watcher running" }
if ($Stop) { "stopped " + @($procs).Count }
