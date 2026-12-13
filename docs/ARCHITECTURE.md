# Architecture

## The mechanism

Windows resolves through the DNS client, which consults a policy table (NRPT) before
falling back to the adapter's resolver. A policy entry maps a namespace to specific
nameservers. This project adds one entry per blocked domain pointing at `127.0.0.1`.

Consequences that shaped the design:

* **Scope is exact.** Only listed names change; everything else takes the original path,
  so an unblocked site cannot be slowed down or broken by this.
* **No adapter edits.** The adapter keeps `192.168.1.1`, which means DHCP renewal, new
  networks and ProtonVPN's own DNS handling all keep working.
* **Specific beats catch-all.** ProtonVPN installs a `.` rule ("force all DNS via Proton").
  A name-specific rule wins over it - measured, not assumed - so the bypass still works
  while the tunnel is up, and the tunnel still carries everything else.
* **MagicDNS is untouched.** `.ts.net` has its own rule to `100.100.100.100`, which is a
  longer prefix than anything added here.

## Components

| component | runs as | starts | job |
|---|---|---|---|
| `dnsroute` service | LocalSystem | automatic, SCM restart on failure | dnscrypt-proxy on `127.0.0.1:53`, DoH to Cloudflare |
| `dnsroute-watcher` | you, elevated | at logon | promotes names that came back as the block page |
| `dnsroute-ensure` | you, elevated | every minute | starts the service, fails open, re-applies rules, restarts a stale watcher |
| `dnsroute-learn` | you, elevated | every 15 min, only when `background.learn` is on | pre-resolves history so a known blocked site is routed before the first visit |
| `dnsroute-instant-on/off` | you, elevated | on demand | points the adapter at the resolver, or puts the original back |
| `dnsroute-tray` | you, hidden | at logon | status dot, toggles |
| `dnsroute-apply` | you, elevated | on demand | apply or clear the rules (tray toggles) |
| `dnsroute-restart` | you, elevated | on demand | start the resolver service |

The tasks run as the person, not as SYSTEM, on purpose: SYSTEM has its own `%APPDATA%`, so a
SYSTEM task would read a different `dnsroute.toml`, write its heartbeat where the tray never
looks, and ignore a pause. `finish-setup.ps1` is the only script that registers them.

## Reliability ladder

1. **Service** - registered with `sc create`, start mode automatic, SCM restarts it on
   failure. Nothing depends on a logged-in session.
2. **Watcher** - task triggers at logon, `RestartCount 999` with a one-minute
   interval, no execution time limit, `MultipleInstances IgnoreNew`.
3. **Keep-alive** - `ensure.py` every minute: service running? answering? rules matching
   the list? watcher heartbeat under five minutes old? Anything wrong is fixed and logged. A watcher stuck in a loop is killed by process match, because
   `schtasks /end` alone does not stop a busy python process.
4. **Fail open** - if the resolver will not start or does not answer a real query, the
   keep-alive removes every rule. Blocked names then resolve through the ISP again: they
   are blocked, but the machine is never left with a DNS black hole.
5. **Logs** - `logs/install.log`, `logs/watcher.log`, `logs/ensure.log`, `logs/tray-events.log`.
   Nothing is silent.

## Why not a VPN lane for the first visit

The obvious fix for "the first click still fails" is to send a not-yet-promoted domain
through a WireGuard tunnel until the bypass catches up. It does not work for this block:

* The browser gets the block page **as its DNS answer**, so it has no address to connect
  to. A tunnel cannot carry a connection that was never made.
* Proton's split tunnel is per application and its policy entry is a catch-all, so a single
  name cannot be moved in and out of the tunnel on demand.
* Routing by resolved IP afterwards would work only for an IP-level block, which is not
  what this network does (`nettest` reports `DNS_BLOCKED`, never `IP_BLOCKED`).

Instant mode removes the failure instead of masking it: the ISP resolver is never asked, so
there is no block page to recover from. A tunnel would still be the right tool for an
SNI/IP block, and `nettest` is the gate for building that later.

## Two rules per domain

An NRPT namespace matches **exactly**. Measured with `i.4cdn.org`:

| namespace | `i.4cdn.org` resolves to |
|---|---|
| `4cdn.org` | `195.175.254.2` (block page) |
| `.4cdn.org` | `104.19.234.32` (real) |
| `*.4cdn.org` | `104.19.234.32` (real) |
| `i.4cdn.org` | `104.19.234.32` (real) |

So every listed domain is written twice, `name` and `.name`. The domain list stays
human-editable; the doubling happens in `dnsroute_lib.reconcile`.

## No windows, ever

Every background piece is windowless by construction:

* resolver: a Windows service, session 0.
* watcher, keep-alive, learner: tasks running `pythonw.exe` as the logged-on user, with the
  highest token, so they see the same `%APPDATA%` as the tray.
* tray: started through `scripts/tray_host.py` (pythonw + DETACHED_PROCESS) because Windows Terminal
  ignores `-WindowStyle Hidden` and leaves an empty terminal behind. `wscript` is a GUI
  host, so no console is ever allocated.
* menu actions: the scheduler COM API instead of `schtasks.exe`, and `pythonw` with
  redirected output instead of a console.

## Measured on this machine

| fact | value |
|---|---|
| block page address | `195.175.254.2` (HTTP 200, Turkish notice page) |
| blocked by DNS only | `discord.com`, `discord.gg`, `discordapp.com`, `roblox.com`, `pornhub.com` |
| subdomains | resolve correctly - only the apex names are poisoned |
| port 53 | not hijacked; public resolvers return real answers |
| ISP resolver latency | 3-8 ms |
| Cloudflare DoH latency | 35-73 ms - paid only by routed names |
| direct Discord TLS | 27-40 ms |
| through ProtonVPN | 216-342 ms |
| IPv6 | no working route; AAAA answers are stripped for routed names |
| bypass DNS | ~0.3 ms (local cache hit) vs 3-8 ms at the ISP resolver |
| TLS handshake | 13-140 ms depending on the CDN edge; dominates the difference |

## Deliberate omissions

* **No desync / packet-level tooling.** The block here is DNS, so a packet tool would add
  a driver and a lot of failure modes for no gain. `nettest` reports `SNI_BLOCKED` if
  that ever changes.
* **No per-domain VPN switching.** The obvious way to hide the first-visit delay would be
  to send a not-yet-promoted domain through ProtonVPN until the bypass catches up. Proton's
  split tunnel works per application, not per domain, and its NRPT rule is a catch-all, so
  there is no way to move one name in and out of the tunnel on demand. Learn solves the
  same problem with DNS queries instead: it costs nothing on the wire, cannot leak, and
  needs no second tunnel.
* **No global DNS change.** Pointing the adapter at the resolver would send *all* traffic
  through DoH - slower for everything, and it would fight ProtonVPN's own settings.

## How it works

```
app asks for discord.com
        |
        v
Windows DNS client
   |-- name matches a rule ---------------------> 127.0.0.1:53 (this project)
   |                                                dnscrypt-proxy -> DoH -> Cloudflare
   |-- anything else ---------------------------> the ISP resolver, unchanged
```

Each listed domain gets **two** policy entries: the name itself and `.name`, which covers
every subdomain. A rule for `4cdn.org` alone leaves `i.4cdn.org` on the block page -
measured, which is why both are written.

**Instant mode** (on by default) points the adapter at the local resolver, so the ISP
resolver is never asked and a blocked name resolves correctly the *first* time. Without it
you get the block page, wait for the watcher, and reload.

Three moving parts:

* **resolver** - `dnscrypt-proxy` as the Windows service `dnsroute`, listening on
  `127.0.0.1:53`, DoH to Cloudflare. It only ever sees names routed to it.
* **watcher** - reads the Windows DNS Client event log. When an answer is the block page
  (`195.175.254.2`), it promotes that domain into `blocked-domains.txt` and the rules, so
  the next lookup succeeds.
* **learn** - off by default. When you run it (`dnsroute.bat learn`), it takes the domains
  in your browser history plus `learn-candidates.txt`, resolves them against the ISP resolver
  and promotes the ones that come back blocked. That is what removes the first-visit failure
  for a site you already visit. It reads local browser files, so it does not run on a timer
  unless you ask: set `background.learn = true` and re-run `setup.cmd`, or leave it as a
  command you type.

## What is in the folder

Three places, and the split is the point: the root holds only what you double-click, `bin\`
holds the program, and everything that is yours lives in `%APPDATA%\dnsroute` so an uninstall
cannot take it with it.

The program folder is read-only for you once installed: administrators and SYSTEM can write
there, you can read and run. That is deliberate - the resolver service and the background tasks
run at a higher privilege, and a folder you can write would let anything running as you replace
what they execute. Your settings, your list and your tunnels stay yours, in the data folder.

An uninstall removes the program folder, the service, the tasks, the rules, and `logs\` and
`state\` inside the data folder. It keeps `dnsroute.toml`, `blocked-domains.txt` and `vpn\`.

| in the install folder | what |
|---|---|
| `setup.cmd` | double-click to install; one UAC prompt, nothing else to install first |
| `uninstall.cmd` | double-click to remove it completely (Settings > Apps does the same) |
| `uninstall-clean.cmd` | remove it *and* everything it kept: settings, list, tunnels, logs, registry entries |
| `tray.cmd` | double-click to bring the tray icon back after "Stop everything and exit" |
| `dnsroute.bat` | command line: `status`, `start`, `stop`, `nettest`, `speedtest`, `scope` |
| `README.md` | this file |
| `bin\` | the program: `tools\`, `scripts\`, `docs\`, `vendor\`, `assets\`, the resolver config, `known_block_ips.txt`, `VERSION` |

| in `%APPDATA%\dnsroute` | what |
|---|---|
| `dnsroute.toml` | every setting, with a comment on each one; a flag overrides it for one run |
| `blocked-domains.txt` | the list; one domain per line, subdomains covered by `.domain` |
| `vpn\` | drop WireGuard `.conf` files here; each becomes a routing scope |
| `logs\` | install, watcher, learn, ensure, tray, nettest, speedtest, vpn, and the block evidence |
| `state\` | what the program remembers; safe to delete while it is stopped |

`releases\` (built zips) exists only in a development checkout, and a checkout keeps its own
copy of the three data files in `data\` beside the code.

## Why a domain is blocked

`logs\blocked-kinds.txt` records the reason for every name the watcher promotes, because the
three kinds need different fixes:

| kind | what it looks like | what fixes it |
|---|---|---|
| `dns` | the name resolves to the block page (`195.175.254.2`) | the resolver - already done |
| `sni` | the address is right, TCP connects, TLS is reset when the hostname appears | nothing here; needs a tunnel |
| `ip` | the address itself is filtered, the connection never opens | nothing here; needs a tunnel |

`python scripts\kinds.py beeg.com` classifies a name on demand; `python scripts\kinds.py` with no
arguments prints the counts. The file itself is the menu-free way to read it.

## Routing a blocked name through a VPN config

DNS blocks are solved by the resolver, so the tunnel is only for names the network blocks
below DNS (`sni` or `ip` in `logs\blocked-kinds.txt`). Drop WireGuard `.conf` files into
`vpn\` in `%APPDATA%\dnsroute` (the `vpn.dir` setting); each one
appears in the tray as its own scope:

```
Route listed domains + vpn: <config name>
```

One can be active at a time. The config is never installed as written: a derived copy is
written beside it with `AllowedIPs` narrowed to the addresses of the blocked names, because
`AllowedIPs` is also the route table - left at `0.0.0.0/0` it would take the default route
and send everything through the tunnel. Every other name keeps the normal path.

The tunnel itself is created by the WireGuard client (`wireguard.exe`), which has to be
installed once; without it the menu line refuses and changes nothing.

## What DNS points at, and when

| state | adapter DNS | why |
|---|---|---|
| routing on | `127.0.0.1` | encrypted, through the resolver in this install |
| unticked | what the adapter had before dnsroute | pausing leaves the machine as it was found. If that address was the ISP's resolver (or DHCP, which means the router), DNS lands on `1.1.1.1`, `1.0.0.1` instead, because handing it back would bring every block page back |
| fail-open (keep-alive) | `1.1.1.1`, `1.0.0.1` | same, when the resolver will not answer and will not restart |
| uninstalled | what Windows had before | the only case that hands DNS back to the router |

## Admin, and what it is for

One UAC prompt, at install. It covers the things Windows only lets an administrator do: the NRPT
routing rules, the resolver service, the scheduled tasks, taking the adapter's DNS over, and the
permissions on the program folder (administrators write, you read and run - so nothing running as
you can replace code that a higher-privileged task executes). Everything after that - the tray,
pausing, the scope toggles, `learn`, the reports - runs as you and asks for nothing.
