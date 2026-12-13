# console-preview.ps1 - print a fake install through the same helpers the real one uses.
#
# The console pass has to be reviewable without running an installer on the machine, and a line
# that only looks wrong at 80 columns is exactly the kind of thing nobody notices otherwise.
#
#     powershell -File tools\console-preview.ps1            # at the window's own width
#     powershell -File tools\console-preview.ps1 -Width 80  # narrow
#     powershell -File tools\console-preview.ps1 -Width 160 # wide

param([int]$Width = 0)

. (Join-Path $PSScriptRoot "console.ps1")
if ($Width -gt 0) { $env:DNSROUTE_CONSOLE_WIDTH = "$Width" }

Show-Line "Upgrading dnsroute 1.5.7 to 1.5.8, in C:\Users\<name>\AppData\Local\Programs\dnsroute."
Show-Break
Show-Line "Copying the program files into place."
Show-Line "DNS on Wi-Fi is 9.9.9.9, typed into Windows own network settings - nothing else that sets DNS is running."
Show-Line "DNS changed: Wi-Fi uses 127.0.0.1 now, and 9.9.9.9 is remembered as what was there before."
Show-Line "The encrypted resolver is answering on 127.0.0.1, port 53."
Show-Line "27 routing rules are in place for the domains on your list."
Show-Break
Show-Line "Starting the background parts. This is the slowest stretch, about 20 seconds."
Show-Line "Watching Windows for DNS changes, so a VPN or a new network cannot quietly undo this."
Show-Line "Putting the tray icon in the notification area."
Show-Line "Sending the domains on your list to the encrypted resolver."
Show-Break
Show-Ok "Ready. Windows sends every lookup to dnsroute now, and discord.com answers 162.159.136.232."
Show-Ok "Installed. dnsroute 1.6.3 is running, its icon is in the notification area, and it starts by itself at every logon from now on. The whole install took 24 seconds."

Show-Break
Show-Warn "The tray icon did not appear; the program works, and logs\tray-events.log says why."
Show-Next "Run dnsroute.bat start to try it again without reinstalling."
Show-Fail "FAILED: the resolver did not answer on 127.0.0.1:53; NRPT rules were NOT added."
Show-Next "The log is logs\install.log"
