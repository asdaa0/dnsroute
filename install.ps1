# dnsroute - the one-line install
#
#   irm https://raw.githubusercontent.com/asdaa0/dnsroute/main/install.ps1 | iex
#
# Resolves the newest published release, downloads its zip, proves the sha256, unpacks it to
# %TEMP% and runs the setup.cmd inside. setup.cmd raises the one UAC prompt and shows the
# result; this script needs no admin and asks for none.
#
# Invoke-WebRequest does not set the Mark-of-the-Web, so nothing fetched this way reaches
# SmartScreen. A zip saved by a browser does - that is the manual path, and it warns.
#
# Everything runs inside & { } so `iex` leaves nothing in the caller's session.
#
# This file is the bootstrap, not part of the install: it is not in the zip, and it stays
# version-agnostic on purpose. It asks the API what is newest, so a prerelease (0.x) is
# installable too - /releases/latest would hide it.

& {
    $ErrorActionPreference = 'Stop'
    # Windows PowerShell 5.1 can still default to TLS 1.0, and github.com wants 1.2
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

    $repo = 'asdaa0/dnsroute'
    $headers = @{ 'User-Agent' = 'dnsroute-install'; 'Accept' = 'application/vnd.github+json' }

    # A real progress bar. Invoke-WebRequest -OutFile prints "Writing web request... (Number of
    # bytes written: 16244759)" for a 17 MB zip, which is unreadable; this draws the same bar
    # Windows shows for any other download.
    function Save-WithProgress([string]$url, [string]$out) {
        $req = [Net.HttpWebRequest]::Create($url)
        $req.UserAgent = 'dnsroute-install'
        $req.Timeout = 60000
        $res = $req.GetResponse()
        try {
            $total = $res.ContentLength
            $stream = $res.GetResponseStream()
            $file = [IO.File]::Create($out)
            try {
                $buf = New-Object byte[] 81920
                $done = 0
                while (($n = $stream.Read($buf, 0, $buf.Length)) -gt 0) {
                    $file.Write($buf, 0, $n)
                    $done += $n
                    if ($total -gt 0) {
                        Write-Progress -Activity "dnsroute $version" -Id 1 `
                            -Status ("{0:N1} of {1:N1} MB" -f ($done / 1MB), ($total / 1MB)) `
                            -PercentComplete ([int](100 * $done / $total))
                    }
                }
            } finally {
                $file.Close()
                $stream.Close()
            }
        } finally {
            $res.Close()
            Write-Progress -Activity "dnsroute $version" -Id 1 -Completed
        }
    }

    try {
        $rel = @(Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/releases?per_page=1" `
                                    -Headers $headers -UseBasicParsing)[0]
    } catch {
        $rel = $null
        $why = $_.Exception.Message
    }
    if (-not $rel) {
        Write-Host ""
        Write-Host "  dnsroute: could not read the release list from GitHub." -ForegroundColor Red
        if ($why) { Write-Host "  $why" }
        Write-Host "  Nothing was installed. The zip is at https://github.com/$repo/releases"
        Write-Host ""
        return
    }

    $assets = @{}
    foreach ($a in $rel.assets) { $assets[$a.name] = $a.browser_download_url }
    if (-not $assets.ContainsKey('VERSION')) {
        Write-Host ""
        Write-Host "  dnsroute: the newest release has no VERSION asset - not installing." -ForegroundColor Red
        Write-Host ""
        return
    }

    $version = (Invoke-RestMethod -Uri $assets['VERSION'] -Headers $headers).Trim()
    $zipName = "dnsroute-$version.zip"
    if (-not $assets.ContainsKey($zipName)) {
        Write-Host ""
        Write-Host "  dnsroute: release $version has no $zipName - not installing." -ForegroundColor Red
        Write-Host ""
        return
    }

    $tmp = Join-Path $env:TEMP ("dnsroute-" + $version + "-" + [guid]::NewGuid().ToString('N').Substring(0, 6))
    New-Item -ItemType Directory -Force $tmp | Out-Null
    $zip = Join-Path $tmp $zipName

    Write-Host ""
    Write-Host "  dnsroute $version" -ForegroundColor Green
    Save-WithProgress -url $assets[$zipName] -out $zip

    $want = (Invoke-RestMethod -Uri $assets["$zipName.sha256"] -Headers $headers).Trim().Split()[0]
    $got = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
    if ($got -ne $want) {
        Write-Host ""
        Write-Host "  dnsroute: the download does not match its sha256 - not installing." -ForegroundColor Red
        Write-Host "  expected $want"
        Write-Host "  got      $got"
        Write-Host ""
        return
    }

    Expand-Archive -LiteralPath $zip -DestinationPath $tmp -Force
    $setup = Join-Path (Join-Path $tmp "dnsroute-$version") 'setup.cmd'
    if (-not (Test-Path $setup)) {
        Write-Host ""
        Write-Host "  dnsroute: the release has no setup.cmd - not installing." -ForegroundColor Red
        Write-Host ""
        return
    }

    Write-Host "  sha256 verified, unpacked to $tmp"
    Write-Host "  starting the installer - it asks for admin once and shows the result"
    Write-Host ""
    Start-Process -FilePath $setup -WorkingDirectory (Split-Path -Parent $setup)
}
