# Where dnsroute stands

Snapshot: 2026-12-13, 19:45. `VERSION` = 1.0.0, tagged `v1.0.0` and published by the workflow.
The public repository is one commit - this tree, with nothing before it. The 0.9.x tags and their
prereleases are deleted; the internal builds and the pre-squash tree stay on the local
`archive/pre-1.0` branch, never pushed.
**The audit of 2026-12-13 is done**: `audit\2026-12-13\index.html`, **0 hard failures left**
(35 findings closed in 1.5.9 and 1.6.1; the publish set closed by MIT + the remote in 1.6.2).
Decisions are in `docs\DECISIONS.md` - D23-D27 are this pass. `origin` is `asdaa0/dnsroute`.

## Just done (1.0.0 - the dove, and one commit)

- **The dove is the status now.** `tray.icon = "bird"` (the default): the bird's own body takes
  the state colour and its dark stroke is kept, so there is no badge on the icon at all. Idle and
  paused, which the badge drew as a ring, are a duller fill of the same colour. `badge` is the
  old look, still there and still drawn the same way.
- **Tools carries the pair**: `Icon: coloured dove` and `Icon: dot in the corner`, ticks in the
  same idiom as the routing scope, both writing `tray.icon`. A hand edit of the file is picked up
  within 2.5 s: the watcher rebuilds the set and clears the probe key so the next poll hands the
  new icon over.
- **The tint is a 20-line C# helper** in the existing `Add-Type` block (`DnsRouteIcon.Tint`): it
  maps each pixel between the stroke colour and the body colour by luminance, so the art's own
  antialiasing survives. The badge geometry settled last is unchanged - rim `0.27`, white
  `0.225`, colour `0.175`, anchored at `$size - $rim - 0.5`.
- **`-DumpIcons`** draws both styles now: ten rows, dark and light, 16/20/24/32/48 plus the 20 px
  icon at 4x, all from `New-BirdIcon`.
- **The artwork is out of the repository.** The two SVGs the icons are rendered from moved to
  `assets\source\` (gitignored, so the editable art stays on this machine) and the preview sheet
  is no longer tracked - `-DumpIcons` regenerates it. They are still in history from the 0.9.0
  commit; getting them out of history is a rewrite and a force push, a separate decision.
- **The Tools submenu highlights again.** The drop-down is a strip of its own but shares the
  menu's renderer, and moving into it is a `MouseLeave` for the menu - which set
  `PointerInside = false`, and the renderer returned before drawing anything, so every item in
  the submenu was blank on hover. The guard asks the strip the item belongs to at paint time
  (`PointerOver`), and an item whose own submenu is open stays lit. Measured on a real
  drop-down with the pointer inside it: old renderer `253,253,253` (nothing), new `181,215,242`
  (the highlight).
- **The public history is one commit.** `main` is a single commit holding the tree, and the 24
  prerelease tags of the 0.9.x line are gone with the history they pointed at. The internal
  builds, `PLAN.md`, `FINDINGS.md` and the pre-split settings file stay on `archive/pre-1.0`.
- **The installer stopped every tray on the machine, not its own.** `setup.ps1:138` matched any
  PowerShell running `-File ...tray.ps1`, so each install killed another project's tray (measured:
  its host logged `exit code 4294967295` at 18:16:46, 18:29:34, 18:49:10 and 19:09:12, each within
  a minute of a dnsroute install; `Stop-Process` is `TerminateProcess(-1)`, so no crash and
  nothing in the event log). The clause now requires `Test-OurTray`: the command line names this
  install, or `tools/tray.ps1` sits in a tree with `dnsroute.bat` beside it. Run against the live
  process table, the sweep now selects only dnsroute's own tray. `tests/test_setup_sweep.py`
  holds the truth table through real PowerShell.
- **`nrpt_add` is gone** from `scripts/dnsroute_lib.py`: nothing called it - `_reconcile_locked`
  does the add itself and is the only path that writes rules.
- **`-DumpIcons` creates the folder it writes into**; GDI+ threw on a path that did not exist yet.
- 86 tests, `audit.py` 0 fail, 11 settings declared.

## Just done (0.9.24 - no picture, and a shorter tooltip)

- `docs\images	ray.png` and the folder are deleted; the README no longer embeds it, and
  `docs/images/` is out of `DEV_ONLY_PREFIXES` because there is nothing there to whitelist.
  `-ShotMenu` stays: the tests use it, and it is how the menu can be looked at without a tray.
- The tray icon's tooltip is the state alone: `dnsroute: active`, `dnsroute: idle`,
  `dnsroute: degraded`, `dnsroute: paused`, `dnsroute: resolver down`. The count lives in the
  menu's `names:` line.

## Just done (0.9.23 - the README stops explaining the inside)

- Six sections moved out of the README and into `docs\ARCHITECTURE.md`: How it works, What is in
  the folder, Why a domain is blocked, Routing a blocked name through a VPN config, What DNS
  points at, Admin. The README keeps a three-line "Where things live" and a "More detail" list
  pointing at `docs\ARCHITECTURE.md` and `docs\TESTING.md`. 413 -> 307 lines.
- `docs\ARCHITECTURE.md` is 124 -> 243 lines and is shipped in the zip, so the detail is one file
  away rather than on the front page.
- The README picture is re-rendered from the installed 0.9.20 menu with the state file set to
  "up to date" for the shot (then restored): grey version line, aligned with the status rows.

## Just done (0.9.22 - the README states functions)

- The intro is now third person and functional, in the shape of the GoodbyeDPI / zapret2 / ByeDPI
  readmes: "Name-scoped DNS bypass for Windows. Names that an ISP answers with a block page are
  resolved through dnscrypt-proxy over DNS-over-HTTPS to Cloudflare; every other name keeps the
  ISP resolver. Windows NRPT rules perform the split..." Then the VPN/overlay sentence and the
  requirements line.
- No em dashes anywhere in the file (checked: zero), no "you" in the introduction.

## Just done (0.9.21 - a README written for the person who needs it)

- The first two paragraphs are now the glance, not the spec: what a blocked page is, what
  dnsroute does about it, that every name goes through by default so a first visit works, and
  that nothing is tunnelled. The scope values and the list file are further down, where they
  were already explained.
- "this PC" is gone; the VPN line is general (a VPN, an overlay network like Tailscale, or both).

## Just done (0.9.20 - 0.9.19 with its tests fixed)

- 0.9.19 was tagged with two stale test assertions (`add_MouseLeave` became a block, and the
  renderer is kept in `$script:renderer`): CI failed, no release was published, and the tag was
  deleted. This is that change with the assertions updated; 80 tests pass.

## 0.9.19 - nothing is hot while the pointer is outside the menu

- **The hot item cannot be cleared from outside.** Tried, in a harness: `WM_MOUSELEAVE`, a
  `WM_MOUSEMOVE` to a point over no item, a `WM_MOUSEMOVE` outside the client, invoking the
  strip's own `OnMouseLeave`, and clearing `lastMouseActiveItem` - the outline survived all of
  them, and `Selected` never went false. (The harness cannot drive real hover either, so this is
  the measured ceiling, not a complete map.)
- **So the renderer decides.** `PointerInside` is false between `MouseLeave` and `MouseEnter`, and
  while it is false `OnRenderMenuItemBackground` returns before drawing anything: no item
  background, no outline, whatever the strip still believes.
- Checkmarks are drawn by the item's own renderer, not the background, so they survive; the menu
  was rendered with the guard in place and read back.

## Just done (0.9.18 - the rectangle closes, and a stale outline is repainted)

- **The right vertical was clipped.** The rectangle reached the menu's border. From the user's
  screenshot: menu 70..447 (378 px), stock rectangle 71..434 - 1 px in on the left, 13 px in on
  the right. The renderer now draws `DrawRectangle(pen, 1, 0, Width - 14, Height - 1)`.
- **A stale outline is repainted.** The strip invalidates the item it leaves, but a custom
  renderer can leave pixels behind; a `MouseMove` handler invalidates `$miVersion.Bounds` whenever
  the pointer is elsewhere in the menu, so leaving upward and downward both clear it.

## Just done (0.9.17 - the hover matches, because the renderer says so)

- **The difference was enabled vs disabled, not position.** The status lines are disabled items,
  and Windows only *outlines* those on hover; an enabled item gets a filled pale-accent bar. The
  version line was the only enabled row in the block, so it could never look the same.
- `DnsRouteVersionRenderer` (a 25-line `ToolStripProfessionalRenderer` compiled by `Add-Type`)
  draws that item's background itself: a 1 px `#0078d4` rectangle across `ToolStrip.Width - 5`
  when `e.Item.Selected`, nothing when it is not. Other items call the base renderer, so the
  checkmarks, separators and alignment are unchanged - rendered and read back.
- The item stays enabled, so the click, the hold flag and the tooltip all work as before.

## Just done (0.9.16 - back to a menu item, held open by a cancelled close)

- **The hosted Label could not match the menu's hover, and the measurement says why**: a
  `ToolStripControlHost` is placed after the check column (25 px) and the strip reserves 36 px to
  its right, so `menu = label + 61` no matter the width, padding, negative margin or
  `ShowImageMargin`. A hand-drawn rectangle is always short at one end or the other.
- **A real item gets the strip's own rectangle** - full width, same 1 px `#0078d4`, same row -
  and the close it triggers is cancelled by `$script:holdMenu` (set on MouseDown, cancelled in
  `Closing`, cleared on MouseLeave / another item / Esc). Verified: PerformClick with a text
  change leaves the menu open, and it closes the moment the flag is clear.
- The menu is 380 px wide again (the host had made it 413) and the line starts at x=38.

## Just done (0.9.15 - the line says it is checking)

- `(checking...)` while the request is in flight, so a click is visibly doing something. The
  branch lives in `Update-VersionLine` (it tests `$script:checkProc.HasExited`), so the poll that
  runs every 2.5 s cannot paint the old answer back over it; `Start-UpdateCheck` calls it the
  moment the process starts.
- Tooltip during the check: "Asking GitHub whether a newer release exists."

## Just done (0.9.14 - a version bump, nothing else)

- `VERSION` only. The tree is the build before it, with a new number.

## Just done (0.9.13 - the update asks again before it installs)

- **The install re-asks.** It used to call `check()` and then `release()` - two requests that can
  disagree if a release lands between them - and it installed whatever the second one said. It is
  now one `release()` at the moment of the click, and that answer is the version, the zip and the
  hash. A line that says 9.9.8 installs 9.9.9 if 9.9.9 exists, and says so.
- **A dead network no longer raises.** `release()`, the download and the `.sha256` fetch are
  wrapped: `could not reach GitHub: ... nothing was installed`, exit 1. Before, the second call
  was unguarded and a traceback landed in the console.
- Three tests in `tests\test_update.py`: the live answer wins over a stale state file (with a
  real zip and a real sha256), nothing happens when the live answer is current, and a dead
  network returns 1 with no traceback.

## Just done (0.9.12 - the hover looks like the menu's, and the tooltip waits)

- **The hover was a filled accent row; the menu's is an outline.** Sampling the user's screenshot
  of a hovered status line gave `#0078d4` at the edges and `#fdfdfd` inside - a 1 px rectangle,
  background untouched. The label draws that rectangle itself in `Paint`; the grey text stays.
- **Two rows looked hovered at once.** The strip's hot item is cleared by a mouse move it never
  receives once the pointer is over a hosted control, so `MouseEnter` calls the strip's own
  `OnMouseLeave` (non-public, by reflection) before drawing its outline.
- The description waits 1.2 s (was 0.7 s); `ReshowDelay` 0.3 s.

## Just done (0.9.11 - the version line is a control, not a menu item)

- **A menu item cannot stay open.** Reproduced with the real mouse messages (`WM_LBUTTONDOWN` /
  `WM_LBUTTONUP` to the drop-down's window) instead of `PerformClick`: the order is
  `mouseleave -> itemclicked -> closing -> click -> mouseup`. The menu is already closing before
  the Click handler runs, so every `AutoClose` trick was a race it could not win. The line is a
  `Label` in a `ToolStripControlHost` now; the same messages leave the menu visible, and the
  click still lands.
- **Alignment was measured, not guessed**: rendering the menu and reading the first dark pixel of
  each row put the label 5 px right of the status text; padding 3 puts it on the same edge
  (x=39 against x=38).
- The tooltip is a `ToolTip` control now, so `Closing` hides it with `$tipVersion.Hide()`.

## Just done (0.9.10 - one check at a time, and the menu stops closing)

- **The check left the UI thread.** A click ran `update.py` synchronously: the menu froze for
  the second the request takes, and a second click queued behind the first - "spamming it lags".
  It is now a `System.Diagnostics.Process` with no window; the 1 s timer notices it exited and
  calls `Update-VersionLine`, so the line repaints while the menu is open. A click while one is
  running returns immediately.
- **The close was a race.** The 400 ms `AutoClose` restore could land between the mouse-up and
  the click's close, so the menu closed at random. `AutoClose` now returns when the pointer
  leaves the menu (`MouseLeave`), which is after the close and before an outside click; the
  other items close through `ItemClicked` because `AutoClose=false` suppresses the automatic
  close for all of them.
- **One check across processes.** `scripts\update.py` takes `state\update.lock` with
  `O_CREAT|O_EXCL` and does not wait: a second caller returns the state it finds. Held by a
  killed process, the lock is ignored after a minute. Two tests hold it for real.

## Just done (0.9.9 - a version bump, nothing else)

- `VERSION` only. The tree is the build before it, with a new number, so the grey -> green ->
  update path can be walked from an install that is already current.

## Just done (0.9.8 - the menu stays open, and the tooltip goes)

- **Cancelling `Closing` does not hold a ToolStrip open.** Measured: with the handler cancelling,
  the menu still hid as soon as the item's own text changed - which is exactly what the check
  does. `AutoClose = $false` on mouse-up is what holds it, and it is put back 400 ms later by a
  timer, because the close is processed after the click handler returns (restoring it inside the
  handler is too early). Verified on a bare strip: visible after the click, `AutoClose` restored,
  the next close works.
- **The tooltip is a private `ToolTip` on the strip.** No field of that type is exposed; the
  `ToolTip` property is non-public and returns the live control, so `Closing` asks it to `Hide`.
  Clearing `ToolTipText` alone left an already-visible tip on screen.
- Both were found by experiment, not by reading: a strip with the same handler kept its menu
  open until the item text changed, and `[ToolStrip].GetProperty("ToolTip", NonPublic|Instance)`
  returns a `System.Windows.Forms.ToolTip`.

## Just done (0.9.7 - a version to test the line with)

- 0.9.6 is installed and confirmed on this machine: the combined line, the cancelled close, no
  balloon, the repaint fix and the tooltip clear all run there.
- 0.9.7 is the same behaviour with a new number, so the path can be walked from a current
  install: grey, click with nothing to do (nothing happens), green when a release appears,
  click the green to install.
- A check already running is not started twice (`$script:checking`).

## Just done (0.9.6 - the click answers where you are looking)

- **The check finished and the menu did not move.** `Apply-Summary` returns early when the
  probe key (`state|resolver|dns|rules|paused|age`) is unchanged, and a check changes none of
  those - so the line stayed `(up to date)` while the state file said otherwise. The version
  block now runs before that comparison: 43 lines moved above `if ($key -eq $script:lastKey)`.
- **The menu stays open** for a check-only click: `$menu.add_Closing` cancels exactly one close
  (`$script:keepOpen`), so the line changes in place. Verified on a bare ContextMenuStrip:
  first close cancelled, second close closes.
- **No balloon** on the click, and **the tooltip is cleared when the menu closes** and restored
  on open from `$script:updateTip`, because a ToolStrip tooltip outlives its menu.

## Just done (0.9.5 - one line, not two)

- The version and the update state share one item: `version: 0.9.4 (up to date)` grey,
  `version: 0.9.4 (update available)` bold green. It is the updater's only control; the last
  check and the next one are in the tooltip ("Last checked 5 min ago; the next check is in
  about 23 h"), so the menu is a line shorter than two items.
- `$miUpdate` is gone; `$miVersion` is the clickable item, and `tests\test_update.py` holds
  "one item, not two".

## Just done (0.9.4 - a screenshot leaves no trace)

- `-ShotMenu` bypasses the single-instance mutex, and it used to write its own pid into
  `state\tray.pid` and show a NotifyIcon for the second it ran: two icons in the notification
  area, and a pid file pointing at a dead process - the file `uninstall.ps1:34` and
  `setup.ps1:118` read to find the tray. Now a dump or a screenshot writes no pid, shows no
  icon, and skips the "starting the app means on" block, so it cannot unpause an install either.
- The stale pid from the earlier runs is cleared by the next install, which deletes the file and
  lets the new tray write its own.

## Just done (0.9.3 - grey means nothing to do)

- The update line with nothing to install is `SystemColors.GrayText`, the same tone as the
  status lines above it, while staying clickable; the offer is bold green with
  `- click to install`. Both states rendered from the real menu with `-ShotMenu` and read back.
- **0.9.2 is installed and verified on this machine**: the update ran from the tray's own verb,
  the bar went `[############################] 100% 16.9 / 16.9 MB`, the installer asked once,
  `VERSION` is 0.9.2, `status` is `active`, resolver answering, watcher alive, and the state
  file that still said `newer: true` no longer produces an offer because the tray compares it
  against the version it runs.

## Just done (0.9.2 - the update line tells the truth)

- **A stale state file offered the version already installed.** `state\update.json` is written
  by the daily check and was not rewritten by an install, so a 0.9.1 install kept reading
  `newer: true, latest: 0.9.1`. Now the tray compares `latest` against the `VERSION` it is
  running (`Test-Newer`) before it offers anything, and `update.py` writes a cleared state as it
  hands over to the installer. Either alone would have fixed it; both is what makes a stale file
  harmless.
- **Green for an available update**, grey for up to date. Amber read as a warning.

## Just done (0.9.1 - the updater gets a face)

- **The version in the tray.** `version: <v>` in the grey block, read from `$Bin\VERSION` - an
  install keeps it in `bin\`, a checkout at the root, which is the same folder there.
- **One update control.** The update line in the status block *is* the button: amber and bold
  with `- click to install` when a release is known, grey with `up to date - 6 min ago` when it
  is not, and a click asks now and answers in a balloon. The Tools item is gone.
- **A progress bar**, both paths: `install.ps1` reads the response in 80 KB chunks and draws
  `Write-Progress` (the default `Invoke-WebRequest -OutFile` printed "Writing web request...
  (Number of bytes written: 16244759)"); `scripts\update.py` draws `[####----] 45% 7.6 / 16.9 MB`
  when stdout is a console. Both were run against the published zip and produce a byte-identical
  file whose sha256 matches the `.sha256` asset.
- **`-ShotMenu <path>`** renders the real menu off screen into a PNG for the README, so the
  picture cannot drift from the menu it claims to show.

## Just done (0.9.0 - the first public build)

- **One-line install.** `install.ps1` in the repo root, served from `main` (a
  `releases/latest` URL 404s while the only release is a prerelease). It reads
  `releases?per_page=1` - prereleases included - downloads the zip, checks the sha256 from the
  `.sha256` asset, unpacks to `%TEMP%` and runs `setup.cmd`, which raises the one UAC. Nothing
  in it needs admin. `tests\test_update.py` holds the endpoint, the repo name, "no `exit`" and
  "`--check` never installs".
- **Updates.** `scripts\update.py` (`--check`, `--json`, install), `update.check = true` in
  `DEFAULTS`, a once-a-day due check inside `ensure.py` (no new task), a tray status line plus
  `Update to <v> now` in Tools, and `dnsroute.bat update [--check]`. It never installs by
  itself, and the install is the same `setup.cmd` an upgrade has always used.
- **Release pipeline.** `.github\workflows\release.yml`: tests and `audit.py --release` on every
  push, and on a `v*` tag a clean `windows-latest` build that refuses a tag which disagrees with
  `VERSION`, then publishes the zip, its `.sha256`, `VERSION` and `install.ps1`. Below 1.0.0 the
  release is a prerelease.
- **History squashed.** One commit on `main`. The 27 internal builds, `PLAN.md`, `FINDINGS.md`
  and the pre-split `dnsroute.toml` are on a local `archive/pre-1.0` branch and were never
  pushed.
- **README for strangers.** Install line first and big, tray screenshot, manual zip with the
  SmartScreen note, then how it works, updates, commands, settings, limits, licence.
- **`build-release.py`** now writes the `.sha256` and copies `VERSION` + `install.ps1` beside
  the zip; `audit.py` compares against `releases\v<VERSION>` instead of the newest folder and
  sorts versions numerically, because a numbering reset makes a string sort lie.


## Just done (1.6.5 - start actually starts)

**`dnsroute.bat start` died on a cmd parse error, so 1.6.4's fix never ran.** The line that
asked who owns DNS embedded python in a one-liner:

    for /f "delims=" %%o in ('""%PY%" -c "import sys;sys.path.insert(0,r'%BIN%scripts');...)

A `for /f` command string is delimited by single quotes, and `r'...'` supplied a second pair, so
cmd ended the command at the path and aborted the whole batch with `import was unexpected at
this time`. Lines 69 and 70 had already run (routing set to `dnsroute`, restart task run); the
adapter re-take, the watcher, the tray and the apply task never did. The user saw the error and
nothing else - no tray, no routing, and a `stop` that could not be undone from the command line.

- `scripts\dnsowner.py` gained `--owner`: the owner word alone, for the batch. `--human` and
  the JSON default are unchanged.
- the `for /f` now runs `"%BIN%scripts\dnsowner.py" --owner`, the same quoted-path shape as the
  three `config.py` reads that already worked.
- `tests\test_dnsroute_bat.py` holds the rule (a `for /f` command string carries exactly two
  single quotes and no `-c`), and `tests\test_dnsowner.py` holds the `--owner` contract.
  46 tests, and the fixed line was run under `cmd.exe`: `OWN=[ours]`, batch continues.
- **`tray.cmd` in the install root**: double-click brings the tray back after "Stop everything
  and exit". It runs the `dnsroute-tray` task, and the tray clears the pause and re-applies on
  launch, so one click is the whole recovery; `dnsroute.bat start` stays the full verb. A root
  file in the payload, one row in the README table. Verified for real: killed the running tray,
  double-clicked, new tray process in 3 s.
- **`dnsroute tray` in the Start Menu**, with the bird for an icon: `setup.ps1` writes the
  shortcut next to the existing `dnsroute logs` one, pointing at `pythonw.exe -B tray_host.py`
  rather than at `tray.cmd` - a shortcut to a `.cmd` flashes a console window and the tray never
  opens one. Same verification: killed the tray, launched the `.lnk`, new tray process in 3 s,
  and the shortcut read back with the right target, arguments and `bird.ico,0`.

## Just done (1.6.3 - no unneeded prompts, and a clean uninstall)

The elevation audit's five fixes, plus the three "the program told you something untrue" ones:

- **E1** the tray's quit no longer calls `sc.exe stop dnsroute` (it never worked - limited token,
  service DACL allows query only) and no longer claims the resolver stopped. It pauses and
  restores DNS; `dnsroute.bat stop` is the verb that really stops it.
- **E2** `dnsroute.bat test` runs the apply task and waits for it, instead of applying unelevated
  where the write is refused and the "cold cache" test ran against stale rules.
- **E3** `dnsroute.bat scope all|listed` no longer elevates: the setting is a user file, the
  rules are applied by the task that already has the token. Verified both directions, no prompt.
- **E4** `dnsroute.bat stop` no longer elevates: it pauses, ends the watcher and tray, and runs
  the new `dnsroute-stop` task (`sc.exe stop dnsroute` as you at Highest). Eight tasks now.
- **E5** turning routing back on (tray toggle, and the startup "clear the pause" block) runs
  `dnsroute-restart` before `dnsroute-apply`, so the adapter is never pointed at a resolver that
  is not running.
- **D10** `finish-setup.ps1` counts a task that failed to register and exits 1, so setup says the
  install is incomplete instead of "Installed ... it starts by itself at every logon".
- **D11** `set_value()` copies `dnsroute.toml` to `.previous` on every write, not only in
  `reconcile()`.
- **D12** the console pass: four colours with four meanings, four glyphs (`✓ ⚠ ✗ →`), colour off
  when `NO_COLOR` is set or the stream is redirected, `DNSROUTE_ASCII=1` for a console whose
  font cannot draw them, and a phase rule instead of a blank line.
- **D16** `setup.log`, `install.log` and `finish.log` are dated at the start of each install;
  three dated copies plus the live file are kept.
- **Clean uninstall**: `uninstall-clean.cmd` -> `uninstall.ps1 -Clean` (asks once). It removes
  the program, service, tasks, rules (including probe rules pointing at 127.0.0.1), adapter DNS
  restored, `HKLM` uninstall key, Start Menu folder, App Paths keys, PATH entries, the data
  folder with settings/list/tunnels/logs, and an old Program Files copy if one exists.

**A flaw the testing found, fixed in 1.6.4:** `dnsroute.bat stop` stopped the resolver while the
adapter still pointed at it, so `ensure` failed open within a minute and handed DNS back to the
recorded `9.9.9.9`; `start` then did not take it back, because `apply.py` deliberately leaves a
hand-set adapter alone. 1.6.4 makes `stop` pause first and `start` re-take DNS when the adapter
is hand-set, so the pair is symmetric.

## Just done (1.6.2 - MIT and the remote)

## On this machine

```
active | resolver: up on 127.0.0.1:53 | dns: dnsroute (127.0.0.1) | watcher: 0 promoted, alive | route: all domains
```

- Installed at `%LOCALAPPDATA%\Programs\dnsroute`, upgraded 1.5.6 → 1.5.7 → 1.5.8 today.
- Data in `%APPDATA%\dnsroute`; the list has 14 names (the watcher promoted `gofile.io` at
  02:19), 29 NRPT rules, `route.scope = all`.
- DNS was hand-set to 9.9.9.9 before this; the installer adopted it without asking and
  `state\instant.json` remembers `9.9.9.9` with `safe: false`, so pausing or uninstalling
  parks DNS on `1.1.1.1`/`1.0.0.1` instead of handing the block pages back.
- Seven tasks, all as James at Highest (tray at Limited): `watcher`, `ensure` (1 min),
  `apply`, `restart`, `instant-on`, `instant-off`, `tray`. **`dnsroute-learn` is gone** -
  learn is off, and the task is only registered when `background.learn` is true.
- The live `dnsroute.toml` still says `vpn.dir = "configs"` while the installer creates
  `vpn\`; both work, only one can hold a tunnel.

## Just done (1.6.0 - steps two to four of the audit)

**Step 2, the settings that vanished on upgrade.** All four are fixed in `migrate()`, each with a
test in `tests\test_migrate.py` (36 tests total):

- the 1.2.x flag files are read from `%APPDATA%\dnsroute\state`, where `_adopt_legacy_files` had
  already moved them, so a paused install stays paused;
- a 1.3.0 `dnsroute.ini` is looked for beside the program as well as inside it, with a BOM and
  with `#` comments;
- the ini is imported *before* `reconcile()`, and names go through `RENAMES`, so `preflight`
  becomes `learn` instead of dying as a dead key;
- `vpn-dir.txt` is read before it is deleted, and a `vpn.dir` pointing at a folder that does not
  exist falls back to `vpn\`.

**Step 3, privilege.** The installer now sets the program folder's owner to Administrators and
its ACL to Administrators/SYSTEM write, Users read and execute. The service and the six
highest-token tasks run code from that folder; a folder the person can write was the escalation
(S1/S3). Tasks now run pythonw with `-B`, so no `__pycache__` is written next to the scripts, and
the hand-edited resolver config is backed up into the data folder instead of the program folder.

**Step 4, docs and packaging.** The README no longer claims only blocked names leave the ISP
resolver (the default routes everything), the tunnel folder is `vpn\` in `%APPDATA%`, the status
line, the kinds file, the tray menu, the log names and the ensure description all match the code;
`testbrowser.ps1` uses `paths.ps1` so `dnsroute.bat test` works on a real install; dnscrypt-proxy's
`LICENSE` and a `NOTICE` naming both vendored components ship; two unreferenced scripts are gone.

## Just done (1.5.9 - the first pass over the audit)

Four fixes, all from `audit\2026-12-13`, all verified on this machine:

- **I1** `dnsroute.bat uninstall` now runs `uninstall.ps1`, which points the adapter back at
  something before it removes the resolver. `install.ps1 -Uninstall` hands over to it instead of
  doing half the job and claiming it changed nothing.
- **I2** the adapter is adopted *after* the resolver answers, not before the service exists.
- **S2/D22** `clean_name`/`skip_name` require a hostname: letters, digits, hyphens, labels of at
  most 63, at least two labels, no bare address. There is a second check where the namespace is
  interpolated into the command. 13 new tests in `tests\test_names.py`.
- **P4** `dnsroute.bat speedtest` has its `:speedtest` label; the verb no longer dies with
  "cannot find the batch label".
- **D18** no seed list: `blocked-domains.txt` ships as a header with no names, and an install
  starts the user's list empty.
- **S8** the elevated uninstaller only stops a tray pid that is a number.

## Just done (1.5.8)


- **Learn is off by default.** It reads browser history, so it is a command now, not a timer:
  `dnsroute.bat learn` (one pass, `--force` under the hood), `learn.py --status` for the
  setting and the last run. The tray toggle is gone; the menu is two decisions shorter.
- **The console separates phases with a rule, not a gap** (install / resolver / background /
  result), three or four rules in a 14-line install.
- `tools\audit.py --html <dir>` writes `index.html`, `preflight.html` and `findings.json` -
  self-contained, dark and light, worst first. `decisions.html` is written too, but only once
  `docs\DECISIONS.md` exists, which is a post-audit deliverable, not a pre-audit one.
- `docs\AUDIT.md` carries the console pass plan, the audit-folder layout, the post-audit
  decisions rule, and how the audit runs (deterministic script, then parallel judgment axes).

## Verified

- `python -m unittest discover -s tests -v` - 36 tests, all pass.
- 1.6.1 installed over 1.6.0 and verified on this machine: `status` active, resolver answering,
  watcher alive; the program folder reads (as you) and refuses a write (as you); `icacls` shows
  `Users:(OI)(CI)(RX)`, `SYSTEM:(OI)(CI)(F)`, `Administrators:(OI)(CI)(F)` inherited down 96
  objects; `vpn.dir` migrated from `configs` to `vpn`; task arguments carry `-B`.
- Upgrade to 1.5.8 from the built zip: status `active`, `learn.py --status` says
  `"scheduled": false`, `dnsroute-learn` absent from `schtasks`, `finish.log` records
  "not registered (background.learn is off)".
- `python tools\audit.py` - 0 fail; warns are the publish ones (no licence, no remote) and the
  `method` ones (10 modules untested, no CI, no linter config, 20 builds in two days).
- `audit\preview\` renders: index and preflight, self-contained and offline.

## After 1.0.0

What is left, in the order it would bite. The rest of the old list closed: the dead `nrpt_add`,
the log rotation (1.6.3, D16), `LICENSE` and the remote (1.6.2, D19), CI (D27), and the 0.9.x
line itself, which ran to 0.9.24 and then became this one commit.

1. Nothing on this machine has exercised a **fresh** install (only upgrades) or an uninstall
   since the layout split. A clean `%APPDATA%` profile is the only honest test, and a
   half-finished install leaves a resolver that answers nothing.
2. The command line has no `instant` verb; `scripts\instant.py` is the way.
3. `dnsroute.bat status` in a checkout reports on the checkout's `data\`, not on an installed
   copy. Correct by design, easy to misread.
4. The linter warn stays: a PSScriptAnalyzer config needs a rule whitelist first and blocks
   nothing.
