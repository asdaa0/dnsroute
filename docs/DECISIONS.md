# Decisions to reconfirm

Compiled after the audit of 2026-12-13, from the project's own record (the commits, the docs,
the settings model) and from what the audit found. Not bugs - bugs are in `audit\2026-12-13\`.
These are the choices, each with the reason it was made, what it costs, and the smallest change
that reverses it.

`decisions.html` in the same folder is this file as cards with keep / change / discuss.

## Verdicts, 2026-12-13

Everything is **keep** except these:

- **change** D18 (no seed list), D22 (sanitize names) - both shipped in 1.5.9
- **decided and shipped in 1.6.3** D10 (a failed task fails the install), D11 (the backup is taken on every write), D12 (the console pass: four colours, four glyphs, NO_COLOR), D15 (the tunnel folder falls back to `vpn\`; there was never a `configs` folder on this machine), D16 (logs are dated, three kept plus the live one)
- **discuss** D14 (a checkout still refuses to install), D21 (the resolver service still runs as LocalSystem)

## D1 - The program lives in the user profile, not Program Files

- **what:** dnsroute installs to `%LOCALAPPDATA%\Programs\dnsroute`, per user, and the data lives in `%APPDATA%\dnsroute`.
- **why:** nothing about it needs sharing between accounts, and Program Files needs an administrator for every file operation.
- **cost:** the folder sits under your profile, so it *looks* like yours - but since 1.6.0 the installer sets its owner to Administrators and its ACL to Administrators/SYSTEM write, Users read and execute. That closes the escalation the audit found (S1): the LocalSystem service and the highest-token tasks execute code you cannot replace. Your settings, list and tunnels in `%APPDATA%` stay yours.
- **reverse:** install under `%ProgramData%\dnsroute` and keep `%APPDATA%` for data; that is a layout change in `tools\setup.ps1` and `tools\paths.ps1`, not a rewrite. Reversing the ACL alone is one `icacls` line at the end of `install.ps1`.
- **where:** `tools\paths.ps1`
- **re-checked 2026-12-13, after the ACL landed:** the cost above is gone - `install.ps1:313`
  makes the folder Administrators/SYSTEM write and Users read, so an install in `%LOCALAPPDATA%`
  now needs an administrator for a file operation exactly as Program Files would. Verdict is
  still **keep**, for a reason D1 did not have to name: the data model, not permissions. The
  service (LocalSystem), the ten tasks, the NRPT rules and the adapter address are machine-wide
  already; only the program folder and the data folder are per user. Program Files would tell
  that truth and the current layout hides it - but the service's `-config` and `-logfile` are
  absolute paths into the installer's `%APPDATA%` (`install.ps1:202`), so a per-machine program
  would still be pinned to one account's data: "installed for everyone" while only the installer
  has a tray, the tasks, `dnsroute.bat` or a data folder. Doing it properly means moving the
  data to `%ProgramData%\dnsroute` as well - settings, list, tunnels, logs, state - plus a
  migration and a re-test of setup and uninstall. That is the reverse line above plus the data,
  not the reverse line alone. What would flip it: a second Windows account on the machine, or a
  release aimed at machines the user does not own. Until then the ACL plus one README paragraph
  is the cheaper fix for the confusion, and it is already there.

## D2 - An uninstall keeps your settings, list and tunnels

- **what:** uninstall removes the program, the service, the tasks, the rules, `logs\` and `state\`; it keeps `dnsroute.toml`, `blocked-domains.txt` and the tunnel folder.
- **why:** those three are yours. An uninstall that deletes a hand-written domain list is a bug people do not forgive.
- **cost:** a reinstall inherits whatever was there, including the setting that was causing the problem. The README says "an uninstall cannot take it with it", which reads as the whole folder surviving when `logs\` and `state\` do not.
- **reverse:** delete the whole data folder in `tools\uninstall.ps1:75`.
- **where:** `tools\uninstall.ps1`

## D3 - The installer takes DNS over without asking

- **what:** a hand-set adapter DNS is replaced with `127.0.0.1` during install; there is no prompt.
- **why:** routing names through dnsroute is what installing it is for, and a question mid-install is one more place to answer wrong.
- **cost:** the audit found two edges this decision created: the adapter is repointed at `install.ps1:194` *before* the service exists at `:209`, so a failure in between leaves the machine with no DNS and no keep-alive task yet (I2); and `dnsroute.bat uninstall` never puts the adapter back (I1). The decision is fine; the order and the uninstall are not.
- **reverse:** restore the `[Y/n]` block that 1.5.7 removed. The `adopt()` call and the recorded state stay the same either way.
- **where:** `tools\install.ps1:185`

## D4 - Pausing parks DNS on 1.1.1.1, not on the ISP resolver

- **what:** pause, fail-open and uninstall-with-a-blocked-upstream put `1.1.1.1`/`1.0.0.1` on the adapter; they never hand DNS back to an address that serves the block page.
- **why:** the recorded address is the ISP resolver, which is the thing being bypassed; putting it back would restore every block page at the moment something went wrong.
- **cost:** pausing leaves the machine on Cloudflare rather than exactly as it was found. On this machine the hand-set `9.9.9.9` is remembered with `safe: false`, so pause parks on 1.1.1.1 and `9.9.9.9` is not restored.
- **reverse:** `scripts\instant.py` `SAFE` - drop it and every restore hands the original back.
- **where:** `scripts\instant.py:23`

## D5 - Every listed domain gets two NRPT rules

- **what:** a rule for `example.com` and one for `.example.com`.
- **why:** measured - an NRPT namespace matches exactly, so `4cdn.org` alone left `i.4cdn.org` on the block page.
- **cost:** twice the rules (29 for 14 names on this machine), a slower apply, and a rule set that has to be reconciled name by name.
- **reverse:** `scripts\dnsroute_lib.py:nrpt_namespaces` - return one name instead of two.
- **where:** `scripts\dnsroute_lib.py:204`

## D6 - `route.scope` defaults to `all`

- **what:** out of the box every name goes through the local resolver; the list is not consulted for routing decisions.
- **why:** a blocked name you have never opened otherwise fails once, and the first-visit failure is the thing users notice.
- **cost:** the README still opens with "every other name keeps using the ISP resolver", which is false under this default - the audit counts it as a documentation fail (D1 in the audit). It also means every lookup leaves the ISP resolver, not just the blocked ones.
- **reverse:** change the default in `DEFAULTS` and run `config.py --reconcile`; nothing else depends on it. The docs need the same edit.
- **where:** `scripts\config.py:78`

## D7 - Blocked names are recorded automatically

- **what:** `background.record = true`: a name the watcher catches is appended to `blocked-domains.txt` without asking.
- **why:** the list is the routing table; a name that is not in it is not routed.
- **cost:** the list grows on its own and is a record of what you visit. It also grew during the audit - `gofile.io` was promoted at 02:19, so the count is 14 names, not the 13 `STATE.md` claimed.
- **reverse:** set the default false; `dnsroute.bat record off` and the tray item already exist.
- **where:** `scripts\config.py:86`

## D8 - Learn is off, and reads browser history only when asked

- **what:** `background.learn = false`; the 15-minute task is not registered; `dnsroute.bat learn` runs one pass and prints what it found.
- **why:** it reads local browser history files, which is not something to do behind someone's back.
- **cost:** a site you visit regularly can still fail once on a first visit after a cache flush.
- **reverse:** set `learn = true` and re-run `setup.cmd`; the task is registered from the setting.
- **where:** `scripts\config.py:88`, `tools\finish-setup.ps1:120`

## D9 - Background work runs as you, not as SYSTEM

- **what:** watcher, keep-alive, apply, restart and the instant toggles run as the logged-on user with the highest token; the tray runs with a limited token.
- **why:** SYSTEM has its own `%APPDATA%`, so a SYSTEM task read a different settings file and wrote its heartbeat where the tray never looked.
- **cost:** the tasks only run while you are logged in, and six of them hold the highest token from a folder you can write - the audit's S3. Nothing runs at the login screen.
- **reverse:** change the principal in `tools\finish-setup.ps1:83`; the service itself stays LocalSystem either way.
- **where:** `tools\finish-setup.ps1:83`

## D10 - `finish-setup.ps1` is the only script that registers tasks

- **what:** `install.ps1` registers nothing and calls `finish-setup.ps1` at the end.
- **why:** two scripts registering the same tasks as different principals is how the SYSTEM bug happened; one owner cannot disagree with itself.
- **cost:** `install.ps1` alone no longer produces a working install, and `finish-setup` currently prints "FAILED" for a task that did not register and still exits 0, so the installer reports success (I6).
- **reverse:** inline the task block again, or make `install.ps1` fail loudly when `finish-setup.ps1` is missing.
- **where:** `tools\install.ps1:182`

## D11 - The settings file follows the program, in place

- **what:** on upgrade, settings that were added, renamed or removed are reconciled into `dnsroute.toml`; values you set are never rewritten; the old file is kept as `dnsroute.toml.previous`.
- **why:** a file that says `preflight` while the program reads `learn` is a settings file that lies.
- **cost:** the audit found the reconcile right and the *imports* wrong, and all four are fixed in 1.6.0: 1.2.x flag files are read where they were moved to, a 1.3.0 `dnsroute.ini` is found beside the program as well as inside it, an imported `preflight` is renamed on the way in, and `vpn-dir.txt` is read before it is deleted. `.previous` is still only refreshed by reconcile, not by every tray write (M6, open).
- **reverse:** `scripts\config.py:reconcile` - stop calling it from `migrate()` and the tray.
- **where:** `scripts\config.py:633`

## D12 - The setup window is wrapped, and phases are separated by a rule

- **what:** lines wrap at the console width (capped at 96) with a hanging indent; a phase boundary is a line of dashes, three or four per install; colour is limited to good / caution / failure.
- **why:** the 1.5.6 window was one block of wrapped text. A gap per line made a short install read long; a gap per phase is invisible once the text is copied into a log, so the separator is drawn instead.
- **cost:** the window and the log files no longer look identical, and the closing line runs to three lines at 80 columns.
- **reverse:** `tools\console.ps1` - `Get-ConsoleWidth` and `Show-Break`.
- **where:** `tools\console.ps1:55`

## D13 - IPv6 answers are stripped for routed names

- **what:** a routed name never gets an AAAA answer.
- **why:** this machine has no working IPv6 route, and an AAAA answer stalls the connection before IPv4 is tried.
- **cost:** a machine that does have IPv6 would be forced onto IPv4 for those names.
- **reverse:** `dnscrypt-proxy.toml` - remove the blocking entry.
- **where:** `dnscrypt-proxy.toml`

## D14 - A checkout installs nothing

- **what:** `setup.ps1` refuses to run from a development checkout and points at `build-release.py`.
- **why:** a checkout has no `bin\` payload, and the old path copied half a folder and then failed at the first `bin\tools` call.
- **cost:** testing an installer change needs a build first. `dnsroute.bat install` from an *extracted zip* still installs in place, so deleting the zip afterwards leaves a service with no binary (audit note).
- **reverse:** teach `setup.ps1` to copy a checkout into `$Dest\bin`.
- **where:** `tools\setup.ps1:178`

## D15 - The tunnel folder is a setting, and this machine points at a folder that does not exist

- **what:** `vpn.dir` defaults to `vpn\` under `%APPDATA%\dnsroute`; the live file on this machine says `configs`, and no `configs\` folder exists.
- **why:** the folder was renamed and the installer creates `vpn\`; a value already in the file is the person's, so reconcile leaves it alone.
- **cost:** `vpn.dir` said `configs` on this machine while no such folder ever existed, so the VPN menu was dead until 1.6.0's migration pointed it at `vpn\`. The fallback stays as a guard, not as a feature.
- **reverse:** set `vpn.dir = "vpn"` in `%APPDATA%\dnsroute\dnsroute.toml`, or make `vpn.py` fall back to `vpn\` when the configured folder is missing.
- **where:** `%APPDATA%\dnsroute\dnsroute.toml`

## D16 - Logs are dated, three are kept

- **what:** at the start of every install, `setup.log`, `install.log` and `finish.log` are moved to `<name>-<date>-<time>.log`, and only the three newest dated copies of each are kept beside the live file.
- **why:** those three are rewritten by every install; the rest of the logs grow with events and already have their own cap (a log is rolled to `.1` at 1 MB).
- **cost:** a log from more than three installs ago is gone. Everything else in `logs\` is untouched.
- **reverse:** `tools\setup.ps1:Roll-Logs` - raise the `-Skip 3` or delete the function call.
- **where:** `tools\setup.ps1`

## D17 - The audit tool is not shipped

- **what:** `tools\audit.py`, `docs\AUDIT.md`, `docs\DECISIONS.md`, `tests\` and `audit\` stay in the repo and never appear in a release zip.
- **why:** the payload list in `build-release.py` is explicit, so a test or a log cannot leak in.
- **cost:** an installed copy cannot audit itself.
- **reverse:** add them to `FILES` in `tools\build-release.py`.
- **where:** `tools\build-release.py:22`

## D18 - No seed list: the list starts empty

- **what:** the file that ships carries a header and no names. A fresh install creates an empty `blocked-domains.txt`, and it fills from what the watcher catches, or from a learn pass you ask for.
- **why:** a seeded list is somebody else's browsing history, and posting the repo would publish it.
- **cost:** with `route.scope = listed`, a new install routes nothing until a name is added or caught. Under the default `scope = all` nothing changes, because every name is routed anyway.
- **reverse:** put names back into `bin\defaults\blocked-domains.txt`; `install.ps1` copies it whenever the user has no list.
- **where:** `blocked-domains.txt`, `tools\install.ps1:99`

## D19 - MIT, and a remote that exists before the first push

- **what:** the project is MIT (`LICENSE`), the release carries `LICENSE` and `NOTICE`, and `origin` points at `https://github.com/asdaa0/dnsroute.git`. Nothing is pushed until 1.0.0 is called.
- **why:** MIT is the shortest licence that lets somebody use it; the remote is configured now so the push is one command and the audit's publish check stops failing.
- **cost:** the repo must be created on GitHub before the first push, and a pushed history is public - the `state\2026-12-11-*.json` measurement files are still tracked (open, P-adjacent).
- **reverse:** swap `LICENSE` for another text; `git remote remove origin`.
- **where:** `LICENSE`, `NOTICE`, `.git/config`

## D20 - 1.0.0 means "ready to post to GitHub"

- **what:** the version milestone is a publishing gate, not a quality one.
- **why:** the program has been in daily use for weeks; what is missing is the licence, the remote and the seed list.
- **cost:** after this audit, that definition is too generous: two hard fails (uninstall leaves the machine with no DNS; a domain name is interpolated into a PowerShell command) are quality, not publishing.
- **reverse:** redefine the milestone in `docs\AUDIT.md`; nothing in the code reads it.
- **where:** `docs\AUDIT.md`

## D21 - The resolver service runs as LocalSystem

- **what:** `New-Service` is called without `-Credential`, so dnscrypt-proxy runs as LocalSystem.
- **why:** it needs to bind port 53 on loopback, which needs elevation to set up; the account was never chosen deliberately.
- **cost:** more privilege than the job needs - but since 1.6.0 the binary it runs lives in a folder only administrators can write, so the level is generous rather than exploitable. A low-privilege account is still the tidier answer.
- **reverse:** create the service with a low-privilege account, or move the binary first (D1) and leave the account alone.
- **where:** `tools\install.ps1:227`

## D22 - The domain list is trusted input

- **what:** a name from `blocked-domains.txt` (or promoted by the watcher) is pasted inside single quotes into a `powershell -Command` string. **Changed in 1.5.9:** `clean_name`/`skip_name` now require a hostname - letters, digits and hyphens, labels of at most 63 characters, two labels or more - and anything else is refused before it can reach a command line. There is a second check at the interpolation site in `_reconcile_locked`.
- **why:** nobody wrote down that a domain name was a trust boundary; the list is hand-edited and the watcher appends to it.
- **cost:** a name with an underscore, a space or a non-ASCII character is now skipped instead of being written into a rule. Punycode (`xn--`) still works; a raw unicode domain does not.
- **reverse:** drop the `NAME_RE` check from `skip_name`; the tests in `tests\test_names.py` are what would fail.
- **where:** `scripts\dnsroute_lib.py:135`

## D23 - The public repository starts at one squashed commit

- **what:** the first push is a single commit holding the whole tree, on `main`. The 27 internal builds and the notes that went with them (PLAN.md, FINDINGS.md, an old `dnsroute.toml`, audit previews) stay on a local `archive/pre-1.0` branch and are never pushed.
- **why:** a public history would publish measurements of this machine and a settings file from before the split; the audit's publish family named 191 files that exist only in history. One commit is also the honest shape of "this project was published once".
- **cost:** the public repo has no development story - `git log` is one line - and the internal version numbers never appear there.
- **reverse:** `git push origin archive/pre-1.0:refs/heads/history` and merge, if the story is ever wanted.
- **where:** the `main` branch, `git log`

## D24 - Public numbering starts below 1.0.0

- **what:** the first published tag is `v0.9.0`, marked **prerelease**; `0.9.1` follows to prove the updater; `1.0.0` is tagged only when the user says so. Anything below 1.0.0 is published as a prerelease by the workflow.
- **why:** 1.6.5 is an internal number and the user asked for the public release to be 1.0.0. A 0.x tag leaves room to test the install line, the update path and an uninstall in public without calling any of it 1.0.0.
- **cost:** this machine's installed 1.6.4 will not see 0.9.0 as an update (0.9.0 < 1.6.4), so the first install of the public build is a manual run of the one-liner - which is exactly the thing being tested. From 0.9.0 onward the updater works normally.
- **reverse:** publish 1.0.0 directly and delete the prereleases.
- **where:** `VERSION`, `.github/workflows/release.yml`

## D25 - The install line is served from `main`, not from a release asset

- **what:** `install.ps1` sits in the repository root and the README points at `raw.githubusercontent.com/asdaa0/dnsroute/main/install.ps1`. The same file is also attached to every release.
- **why:** `releases/latest/download/...` 404s while the only release is a prerelease, and `latest` hides prereleases by definition. A raw file from `main` never 404s, and the script asks the API what is newest - so it installs a prerelease today and 1.0.0 later without a second URL.
- **cost:** `main` is a moving target: a broken `install.ps1` pushed to `main` breaks the install line immediately. The workflow runs the tests on every push to `main`, and `tests/test_update.py` holds the endpoint and the repo name.
- **reverse:** point the README at `releases/latest/download/install.ps1` once 1.0.0 is the newest release.
- **where:** `install.ps1`, `README.md`

## D26 - The update check is on by default and never installs anything

- **what:** `update.check = true` in `dnsroute.toml`; the keep-alive task asks GitHub once a day and writes `state/update.json`; the tray shows a line and `dnsroute.bat update` installs on request. No code path downloads a release without a person asking.
- **why:** the check is what makes a fix reach an install; an automatic install on a tool that rewrites DNS rules is how a machine loses its network at 3am. The check is one GET of a small file with no identifier, and the setting is the opt-out.
- **cost:** a machine that never opens the tray can sit on an old build indefinitely; the only nudge is a line in a menu.
- **reverse:** `update.check = false`; or delete `check_update()` from `scripts/ensure.py` and the tray block.
- **where:** `scripts/update.py`, `scripts/ensure.py:142`, `tools/tray.ps1:717`

## D27 - Releases are built and published by the workflow

- **what:** a tag push builds the zip on a clean `windows-latest` runner, runs the tests and `tools/audit.py --release`, and publishes four assets: the zip, its `.sha256`, `VERSION` and `install.ps1`.
- **why:** until now the release pipeline *was* the development loop - 27 builds in two days on this machine, each one installed to be tested. A clean-room build also proves the payload does not depend on anything lying around this checkout.
- **cost:** a release now takes a runner and a few minutes, and a failure there blocks the tag rather than being worked around locally. `vendor/` (40 MB of resolver and interpreter) is cloned on every run.
- **reverse:** run `python tools\build-release.py` and `gh release create` by hand; the workflow file can be deleted.
- **where:** `.github/workflows/release.yml`, `tools/build-release.py`
