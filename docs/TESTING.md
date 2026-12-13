# What to try

Run these in order. Anything that fails is a real bug, not a setup step.

Paths below are the installed ones. From a development checkout, `bin\` is the repo root:
`python scripts\nettest.py` instead of `bin\vendor\python\python.exe bin\scripts\nettest.py`.
`dnsroute.bat status` reports on the checkout's own `data\`, not on an installed copy.

## 1. It is alive

```
dnsroute.bat status
dnsroute.bat nettest
```

Expect `active`, and every nettest line `OK`.

## 2. Discord, for real

Open Discord - connect, send a message, upload a file, join a voice channel and talk,
screen share for 30 seconds, then log out and back in. Voice is UDP and a separate path;
if text works and voice does not, that is new information.

## 3. The sites that were broken

* `https://boards.4chan.org/v/` - images must load (they are served from `i.4cdn.org`).
* `https://stockholmcf.org/` - must open without a VPN.
* Pastebin, and anything else you noticed failing.

If a page still fails in Chrome right after it starts working elsewhere, Chrome is holding
its own cached answer: `chrome://net-internals/#dns` -> *Clear host cache*, or restart
Chrome. This project does not change Chrome's DNS settings and Chrome is not using its own
secure DNS here.

## 3a. Verifying a rule change in seconds

```
dnsroute.bat test <domain>
```

Edit `blocked-domains.txt` (in `%APPDATA%\dnsroute`), run that, and the page opens with a
cold DNS cache - no waiting for Chrome's one-minute cache, no manual flush.
`dnsroute.bat test` with no argument opens a bench page listing every rule, with a button
that times each one.

## 3b. A site you have never opened

With instant mode on, a blocked name must work on the **first** click - no block page, no
reload. Try a blocked domain that is not in `blocked-domains.txt`.

```
bin\vendor\python\python.exe bin\scripts\instant.py status
```

Expect `"on": true` and servers `127.0.0.1`. Pause routing from the tray (Enable DNS
routing) and the same site goes back to failing first time, then turn it back on.

## 4. Nothing else got slower

Open ten sites you use daily plus `turkiye.gov.tr`, your bank, YouTube and the router page
(`192.168.1.1`). They must behave exactly as before. `dnsroute.bat speedtest` shows the
numbers, and `dnsroute.bat speedtest --providers` compares encrypted resolvers: bypass DNS is
a local cache hit (~0.3 ms), the ISP resolver is 3-8 ms, and TLS to the CDN dominates either
way.

## 5. Discovery and learn

```
dnsroute.bat nettest <a blocked domain you have never opened>
```

It should say `DNS_BLOCKED`. Load it (fails once), wait ~5 seconds, reload: it works and
the domain appears at the end of `blocked-domains.txt`. That is the watcher, and it works with
learn off - which is the default.

A learn pass is a command, not a background task:

```
dnsroute.bat learn
```

It reads Chrome / Edge / Brave history, resolves the domains against the ISP resolver, adds the
blocked ones, and writes `logs\learn.log` only when it promoted something. `learn.py --status`
prints the setting and the last run. With learn off, a site you visit regularly still fails
once on the first visit after a cache flush; with a pass just run, it does not.

## 6. Toggles

Right-click the tray bird:

* **Enable DNS routing** (ticked) -> click: badge turns to an amber ring, Discord fails,
  rules drop to zero. Click again: back to solid green within a couple of seconds.
* **Route listed domains / Route all domains** -> switching applies within a second or two.
* There is no learn toggle in the menu. Learn is off unless you run `dnsroute.bat learn`,
  or set `background.learn = true` and re-run `setup.cmd` (which registers the 15-minute task).
* **Use dnsroute instead of <address>** -> only shown while DNS belongs to somebody else.
* **Run speedtest** and **Run nettest** open a console that stays until you press Enter, and
  write the same report to `logs\`. That is the one place a window appears.

## 6a. Settings

Edit `%APPDATA%\dnsroute\dnsroute.toml`, save, and it applies within a second - there is no
reload button. A setting this version added, renamed or dropped is put right at the same
moment; `logs\config.log` says what changed. To do it by hand:

```
bin\vendor\python\python.exe bin\scripts\config.py --reconcile
bin\vendor\python\python.exe bin\scripts\config.py --json
```

## 7. ProtonVPN and Tailscale together

Connect ProtonVPN (include mode, Chrome only): Discord must still work and other apps must
be unaffected. Disconnect: still works. `tailscale status` and `ping james-l5` by MagicDNS
name must still resolve.

## 8. Survives a reboot

Reboot, log in, wait ~20 seconds, then `dnsroute.bat status`. Expect `active`, a fresh
watcher heartbeat and a tray icon, with **no admin prompt and no terminal window**.

## 9. Recovery drills

* `sc stop dnsroute` as admin: the keep-alive restarts it within a minute; the badge goes
  grey then green.
* End the python process whose command line contains `watcher.py`: within a minute the
  heartbeat is stale and the keep-alive restarts it.
* Rename `bin\vendor\dnscrypt-proxy\win64\dnscrypt-proxy.exe`, run `dnsroute.bat apply`,
  wait a minute: the keep-alive must remove the rules (fail open), `status` says `down`, and
  ordinary browsing still works. Rename it back and `dnsroute.bat apply`.

## 10. Upgrade over an install

Run `setup.cmd` from a newer zip with the old version still installed. Expect: settings,
list and tunnels kept, `VERSION` bumped, stale files gone, tasks re-registered, and the
tray back within a couple of seconds. `logs\setup.log` and `logs\install.log` have the whole
run.

## 11. The one-line install

On a machine that has never run dnsroute (or after `uninstall-clean.cmd`):

```
irm https://raw.githubusercontent.com/asdaa0/dnsroute/main/install.ps1 | iex
```

Expect, in order: the version, `downloading dnsroute-<v>.zip`, `sha256 verified`, then the
installer's own window and **one** UAC prompt. **No SmartScreen prompt** - PowerShell sets no
mark of the web. A browser-downloaded zip does warn; that is the manual path and the README
says so. Afterwards `dnsroute.bat status` is `active` and the tray is there.

## 12. The update path

Needs a release newer than the installed one - it cannot be tested before one exists.

```
dnsroute.bat update --check     # update: <v> available (this install is <v>)
dnsroute.bat update             # download, sha256, installer, one UAC
```

Then: `VERSION` bumped, settings and list untouched, resolver still answering, tray line gone.
Within a minute of the keep-alive running, `state\update.json` says `"newer": false`.
`update.check = false` in `dnsroute.toml` stops the daily check, and
`state\update.json` then stops changing.

## If something is wrong

`logs\watcher.log`, `logs\learn.log`, `logs\ensure.log` and `logs\config.log` say what was
repaired and when. `dnsroute.bat nettest --json` gives a snapshot to paste back here.
