# dnsroute

Name-scoped DNS bypass for Windows. Names that an ISP answers with a block page are resolved
through dnscrypt-proxy over DNS-over-HTTPS to Cloudflare; every other name keeps the ISP
resolver. Windows NRPT rules perform the split, one rule per name and one for its subdomains.

Runs alongside VPN and overlay-network clients: a rule for a name outranks their catch-all, so
both can be active at once.

Windows 10 or 11, administrator privileges at install.

## Install

```powershell
irm https://raw.githubusercontent.com/asdaa0/dnsroute/main/install.ps1 | iex
```

Paste that into Windows Terminal or PowerShell. It reads the newest release, downloads the
zip, checks its SHA-256, and starts the installer, which asks for admin **once**. Nothing has
to be installed first: the release carries its own Python and its own `dnscrypt-proxy`.

**Or take the zip** from [Releases](https://github.com/asdaa0/dnsroute/releases), unpack it
and double-click `setup.cmd`. A browser marks what it downloads, so the first run shows
*"Windows protected your PC"*: **More info → Run anyway**. That is the unsigned-binary
warning, not a virus report - the `irm` line above never triggers it, because PowerShell does
not set that mark. There is no code-signing certificate behind either path, and no telemetry
anywhere.

Windows 10 or 11. One UAC prompt. Nothing else to install.

## Upgrading and removing

An upgrade is the same installer: run it from a newer release, or `dnsroute.bat update`, and
your settings, list, tunnels and logs are kept, stale files are removed, and a hand-edited
`dnscrypt-proxy.toml` is kept as `.kept-<timestamp>`.

| | |
|---|---|
| installs to | `%LOCALAPPDATA%\Programs\dnsroute` |
| starts at | logon (tray icon), plus the resolver as an auto-start service |
| upgrade | run `setup.cmd` from a newer zip: settings, the list and logs are kept, stale files are removed, a hand-edited `dnscrypt-proxy.toml` is kept as `.kept-<timestamp>` |
| remove | `uninstall.cmd` in the install folder, or Settings > Apps |
| Start Menu | `dnsroute tray` puts the tray icon back; `dnsroute logs` opens the log folder |

A copy installed by an older build in `C:\Program Files\dnsroute` is deleted by the next
`setup.cmd`, so two copies never share the service name.

Everything the installer does is written to `logs\setup.log` and `logs\install.log`.

## Updates

Once a day the keep-alive task asks GitHub one question - what is the newest release - and
writes the answer to `state\update.json`. That is one HTTPS GET of a small file: no identifier,
no query string, nothing about you or this machine.

When it finds a newer version:

* the version line in the tray turns bold green: `version: 0.9.4 (update available)`, and it is
  the button;
* clicking it, or `dnsroute.bat update`, downloads the release, verifies the SHA-256, and runs
  the same installer an install uses: one UAC prompt, settings kept. The download draws a
  progress bar, not a wall of "Writing web request" text.

**It never installs anything by itself.** A tool that rewrites DNS rules replacing itself while
nobody is looking is how somebody loses their network at 3am. The check only writes a state
file; an install happens when you click or type it. `update.check = false` in `dnsroute.toml`
stops the question entirely, and `dnsroute.bat update --check` asks once, now, and prints the
answer.

## Commands

```
dnsroute.bat status       one line: state, resolver, DNS owner, watcher, route scope
dnsroute.bat nettest     diagnostic across the domains in nettest's list
dnsroute.bat speedtest    bypass vs direct timing, per domain
dnsroute.bat start        start resolver, watcher and tray
dnsroute.bat stop         stop all three
dnsroute.bat apply        re-sync the rules after editing blocked-domains.txt
dnsroute.bat scope all|listed  which names go through Cloudflare (applies at once, no prompt)
dnsroute.bat record on|off     add newly blocked domains to the list
dnsroute.bat learn      one pass over your browser history, now (off by default)
dnsroute.bat update [--check]  install a newer release (one UAC), or just report the newest
dnsroute.bat speedtest --providers   compare Cloudflare / Google / Quad9 / AdGuard
dnsroute.bat install      (re)install service, tasks and rules - asks for admin
dnsroute.bat uninstall    remove everything this project added and put your DNS back
```

Adding a domain by hand: put it in `blocked-domains.txt`, run `dnsroute.bat apply`.

The list starts empty. Nothing is seeded with anybody's domains: it fills from the watcher while
`record` is on, from a learn pass you ask for, or from a line you type yourself.

## Testing a rule change without waiting

Chrome keeps resolved names in memory for about a minute, so an edited rule looks like it
did not take. `dnsroute.bat test` solves that: it applies the rules, flushes the Windows
cache, and opens a throwaway Chromium profile in `%APPDATA%\dnsroute\state\test-profile` with
its own cache. Your real browser is never touched.

```
dnsroute.bat test                 # bench page: every listed domain, one-click timing
dnsroute.bat test discord.com     # straight to a site with a cold cache
```

Each run kills the previous test instance first, so every run is a genuine first visit.

## Tray

A dove in the notification area, in the colour of the state: green when names are being routed,
amber when they are not, grey when the resolver is down. A duller fill of the same colour is the
half-state (nothing routed yet, or routing paused).

Two ways to draw it, both under **Tools** in the menu, and both remembered in `dnsroute.toml`:

- **coloured dove** (the default) - the bird itself takes the colour, with its dark outline kept
- **dot in the corner** - a white dove with a dot in the bottom-right corner, a little under half
  the icon across, with a dark rim and a white separation ring so it reads on a light taskbar

| icon | meaning |
|---|---|
| green | active - resolver up, names routed, answers are real |
| green, dull | idle - resolver up, nothing routed yet |
| amber | degraded - resolver up but a routed name still returns the block page |
| amber, dull | paused - routing switched off from this menu |
| grey | down - the resolver service is not running, Windows is on the ISP resolver |

Menu: the status lines (resolver, dns, names, background, vpn, and **version**), `Enable DNS
routing` (ticked = routing on), `Use dnsroute instead of <address>` (only while DNS belongs to
somebody else), `Route listed domains` / `Route all domains`, then a Tools submenu (nettest,
speedtest, rules file, settings file, activity log) and `Stop everything and exit` - which
pauses, restores DNS and leaves the tray; the resolver keeps running, because a stopped
resolver behind a restored adapter is a DNS black hole at the next logon.

The version line is also the updater's only control. It reads `version: 0.9.4 (up to date)` in
grey, or `version: 0.9.4 (update available)` in bold green. Clicking it when there is nothing
to install asks GitHub again, and the menu stays open while it asks so the answer appears on
that same line - no balloon, no notification. Clicking it when there is an update downloads the
release and runs the installer. When it last asked and when it will ask next are in the line's
tooltip, so the menu stays a line shorter. To bring the icon back, double-click `tray.cmd` in
the install folder, or use the `dnsroute tray` entry in the Start Menu.
`dnsroute.bat stop` is the verb that really stops it. Learn is not in the menu: it
reads your browser history, so it
is a command you run (`dnsroute.bat learn`), not a toggle. The two report items (nettest,
speedtest) open a console that stays until you press Enter, because a report you cannot read
is not a report; nothing else in the menu opens a window.

## Where things live

The program goes to `%LOCALAPPDATA%\Programs\dnsroute`; the settings file, the domain list, the
tunnels and the logs go to `%APPDATA%\dnsroute`, so an uninstall cannot take them. The program
folder is read-only for the logged-on user once installed: administrators and SYSTEM can write
there, everyone else can read and run. `docs\ARCHITECTURE.md` has the file tables.

## Settings

`dnsroute.toml` in `%APPDATA%\dnsroute` (in `data\` for a checkout) is the only place settings
live. One line per setting, a comment
above it, real types (so `true`, not `"on"`), and the file is rewritten in place when the tray
changes something, so anything you add by hand stays.

```toml
[route]
# all | listed  -  every name, or only the names in blocked-domains.txt
scope = "all"
# dnsroute | cloudflare  -  cloudflare pauses everything and the block page comes back
dns = "dnsroute"

[background]
# put the routing rules back when Windows or a VPN wipes them
watcher = true
# restart the resolver if it stops answering
keepalive = true
# add newly blocked names to blocked-domains.txt as you browse
record = true
# off by default: reads your browser history; dnsroute.bat learn runs one pass
learn = false

[vpn]
# auto | always | never  -  auto shows the vpn lines only when vpn\ has a .conf
show = "auto"
# folder with the WireGuard .conf files, relative to this one
dir = "vpn"
# the config in use, empty for none
config = ""

[update]
# ask GitHub once a day whether a newer release exists; false never contacts it
check = true

[tray]
# bird | badge  -  the dove in the status colour, or a white dove with a dot in the corner
icon = "bird"
```

**Anything on the command line wins over the file, for that run:**

```bat
bin\vendor\python\python.exe bin\scripts\apply.py --scope=listed
bin\vendor\python\python.exe bin\scripts\apply.py --dns=cloudflare
bin\vendor\python\python.exe bin\scripts\vpn.py status --vpn-show=always
```

The same values can come from the environment (`DNSROUTE_ROUTE_SCOPE=listed`), which is what a
one-off scheduled run uses. `bin\vendor\python\python.exe bin\scripts\config.py --json`
prints every setting as it would be read, overrides included. A typo in the file is logged to
`logs\config.log` and the defaults are used, so a bad edit cannot take the routing down.

`vpn.show = auto` keeps the vpn lines out of the menu until there is a `.conf` in `vpn\`;
`always` shows them regardless, and `never` hides them whatever is in the folder.

Saving the file is enough: the tray notices within a second and applies it without a restart.
There is no reload button, and nothing has to be clicked.

### When a setting changes between versions

`scripts\config.py` is the only place a setting is declared, and the file is brought forward
to match it - on install and upgrade, and whenever the tray sees the file saved. Three things
can happen to a setting, and none of them loses a value you chose:

| what changed in the program | what happens to your file |
|---|---|
| a setting is added | the line and its comment appear in its section |
| a setting is renamed | your value moves to the new name, the old line goes |
| a setting is removed | the line and its comment go, and the key is named in `logs\config.log` |

Everything else in the file is left exactly as you wrote it - your comments, your order, your
spacing. The file is copied to `dnsroute.toml.previous` before it is changed, and the rewritten
file is parsed again before it replaces the old one: a rewrite that would not read is thrown
away and the previous file kept.

To do it by hand, or to see what an upgrade would change:

```bat
bin\vendor\python\python.exe bin\scripts\config.py --reconcile
```

A value you set is never rewritten, which also means a changed *default* only reaches a fresh
install - an explicit line in your file always wins.

### What the routing settings do

| routing | scope | what happens |
|---|---|---|
| on | all domains | every name via Cloudflare; nothing is blocked, first visit included; the list is not consulted |
| on | only listed | only listed names via Cloudflare; an unlisted blocked name shows the block page, the watcher adds it in ~5 s, the reload works |
| dnsroute = false | any | rules removed, and DNS goes back to what the adapter had before dnsroute took it - or to 1.1.1.1 if that was the ISP's resolver |

**The list grows in both scopes, unless `record` is off.** A blocked name is recorded in
`blocked-domains.txt` as soon as Windows sees the block page, and a learn pass adds the
blocked domains from your history, so switching to `listed` starts from a list that is already
right.

Two things follow automatically and have no button:

* **Learn** - only meaningful in `listed` scope, where a pass pre-resolves the domains in
  your browser history so a blocked one is already in the list before you open it. It is a
  command, not a background task, unless `background.learn = true`.
* **Fail-open** - if the resolver stops answering, the keep-alive puts the adapter back and
  drops the rules within five minutes. It also re-applies the adapter setting if Windows
  resets it behind our back.

Browser secure DNS sits outside all of this: if Chrome or Edge is set to its own DoH
provider, that browser ignores the Windows resolver entirely. Both are unset on this machine.

## Limits

* DNS-level blocks only. If a site is blocked by SNI or by IP, this does nothing -
  `dnsroute.bat nettest` says which layer it hit.
* A brand-new blocked domain still fails once unless it is in your history or the
  candidate list. A learn pass covers what you actually visit.
* IPv6 answers are stripped for routed names: this machine has no working IPv6 route, and
  an AAAA answer would stall the connection before IPv4 is tried.

## Building a release

```
python tools\build-release.py
```

Writes `releases\v<version>\` containing the zip and the unpacked tree side by side, plus the
three files a release page needs: the zip's `.sha256`, `VERSION` and `install.ps1`. The payload
is an explicit list in that script, so tests, logs and state cannot leak in. Bump `VERSION`
before building.

Pushing a tag is the whole release - `git tag v1.0.1 && git push origin v1.0.1` - and the
workflow in `.github\workflows\release.yml` does the rest on a clean Windows runner: the tests,
`tools\audit.py --release`, the build, and the upload. A tag whose number disagrees with
`VERSION` fails before anything is published, and a tag below 1.0.0 is published as a
prerelease.

The tests run the same way locally: `python -m unittest discover -s tests`.

The release carries its own Python (`vendor\python`, the embeddable build), so a machine
with a clean Windows and nothing else installed can run `setup.cmd` straight from the zip:
one UAC prompt, no prerequisites. `install.ps1` uses the bundled interpreter and only falls
back to `python` on PATH for a development checkout that has no `vendor\python`.

## If it stops working

`dnsroute-ensure` runs every minute as you, at the highest token, and does two things in order:
restart the resolver if it is not answering, and - only if that fails - park DNS on `1.1.1.1`
and drop the rules. So the worst case is a minute of no resolution, and the common case is nothing
you would notice. **Stop everything and exit** in the menu does the same teardown on demand.

## Licence

MIT - see `LICENSE`. The release also carries `NOTICE`, which names the two pieces it bundles:
dnscrypt-proxy (ISC, Frank Denis and contributors) and the Python runtime (PSF). Both ship
unmodified, with their own licence files beside them.

## More detail

* `docs\ARCHITECTURE.md` - how a lookup is routed, the components and the tasks that run them,
  the file tables, the kind of block each name has, and what needs administrator rights.
* `docs\TESTING.md` - what to try, in order, on a fresh install.
