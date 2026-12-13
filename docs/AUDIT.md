# The whole-folder audit

The job: go through every file in this project and decide whether it belongs, whether it is
correct, and whether what the docs say about it is true. This page is the checklist.
`tools\audit.py` gathers the mechanical part; the rest needs a running install or a person.

Run the script first:

```
python tools\audit.py            # fail / warn / ok / info, worst first
python tools\audit.py --json     # the same facts, to diff one run against the next
python tools\audit.py --release  # the same, but missing licence / no remote / a leak becomes a fail
```

It checks: payload coverage (what ships vs what is tracked), functions and classes nothing
names again, renamed words still sitting in user-facing text, secret-shaped strings, tracked
weight, verbs the docs promise that `dnsroute.bat` does not implement, whether every task that
gets registered is also removed, VERSION against the newest `releases\` entry and the zip's own
`bin\VERSION`, every `scripts\`, `tools\`, `assets\` path a doc names, every setting in
`DEFAULTS` against the live file and the docs, the test suite, and what a public repository
needs (licence, remote, absolute machine paths in tracked files).

It cannot check: whether a screen reads well, whether a rule is right, whether an upgrade over
a real install leaves the machine healthy, whether a log grows without bound in practice.

## In scope

- every tracked file, and the folders git ignores (`data\`, `state\`, `logs\`, `releases\`)
- `tools\build-release.py`'s payload list against what is actually on disk
- the installer and the uninstaller as a pair, plus the tasks, the service and the registry entry
- docs against code: commands, settings, task names, file layout
- the settings schema (`DEFAULTS` in `scripts\config.py`) and its migration path
- logs and state: what grows, what is pruned
- security: secrets, what runs elevated, what runs as the user
- the loop a change is verified in: what the tests cover, whether CI and a linter exist, and how
  often a release is built
- the release zip itself: contents, VERSION, no dev-only file inside

## Pre-audit: the console pass

Before the audit, one deliberate pass over everything the setup, install and finish windows
print. 1.5.7 made the output *readable* - wrapped, hung under its clock - and 1.5.8 cut the
gaps back to phase boundaries only. That is the floor, not the design: it is still one colour,
every line is a paragraph of prose, and the shape of a line was never decided - it grew.

Decisions to make, in this order:

1. **Palette.** At most four colours, one meaning each: neutral (default), good (green),
   caution (yellow), failure (red). Nothing decorative. The accent colour carries the one line
   that matters at the end; if every line is coloured, none is.
2. **When colour is off.** `NO_COLOR` set, output redirected (the `setup.log` lines must stay
   plain), or a host that cannot do VT. Colour is an addition to the text, never the message.
3. **Emoji.** A fixed vocabulary, one per line at most, and only where it adds meaning:
   `✓` done, `✗` failed, `⚠` caution, `→` what happens next. Never a row of them, never in a
   log file, never in place of a word. Must render in Windows Terminal's default font; if it
   cannot, it does not go in.
4. **Line shape.** `HH:MM:SS` + two spaces, then a sentence: what happened, then what it means.
   Continuations hang under the text, never under the clock.
5. **Grouping.** A blank line only where a phase starts - two or three per install, never
   between every line. Gaps are the only grouping the window has, so spending one on each line
   spends the grouping itself: a short install then reads as long, and the result scrolls off.
   Phases here are: what is being installed, the resolver and the rules, the background parts,
   the result.
6. **Length budget.** Two wrapped lines at 80 columns per message. Anything longer is two
   messages or a sentence that has not been cut yet.
7. **Failure.** Always the last line, always red, always names the log file to read.

How to do it: inventory every `Write-Host` / `Show-*` / `Log` / `Say` call in
`tools\setup.ps1`, `install.ps1`, `finish-setup.ps1`, `uninstall.ps1`; classify each as phase
header, detail, result or failure; rewrite to the shape above; then render-review at 80 and 160
columns, dark and light, with and without colour - without touching the machine. A render
harness that prints a fake install from a list of messages is the way to review it
(`tools\console-preview.ps1`, to be written); the real installer is the last place to find out
a line looks wrong.

## How the audit runs

Two layers, cheapest first, because the mechanical part is reproducible and the judgment part
is not.

1. **Deterministic.** `python tools\audit.py --release` answers every checkable question in
   one call - versions, paths, verbs, settings, tests, packaging, publish blockers - and prints
   the same report every time. That report is the punch list's spine: nothing in it is
   re-derived by reading files.
2. **Judgment, in parallel.** One child per axis, each given the preflight report and the
   project's rules, each returning `{axis, clean, findings[{severity, evidence: "file:line",
   fix}]}`. Axes: installer/upgrade path, docs beyond tokens, packaging, live machine state,
   security/permissions, data migration. A finding without a `file:line` is dropped, not
   summarised.
3. **Synthesis.** The parent merges worst-first - what would bite a person, not what was
   easiest to find - and keeps "verified" apart from "believed".

What exists today: the deterministic layer (`tools\audit.py`, extended with the release gate),
the `.hermes.md` rule that release questions start there, and the `release-readiness-audit`
skill that carries this design. What has not happened is the fan-out itself - that is the audit
you are authorising, and the numbers quoted for it (~45 calls instead of 94, ~30k context
instead of 117k) are a projection from the session that produced this design, not a measurement
of it yet.

## Output: the audit folder

The audit writes files, not a wall of chat. Everything it produces lands under `audit\` in the
project, one folder per run:

```
audit\
  2026-12-13\
    index.html        what was run, against which commit, the verdict, and the links
    preflight.html    the deterministic report: every check, level, evidence
    axis-installer.html    one page per judgment axis, each finding with file:line and a fix
    axis-docs.html
    axis-packaging.html
    axis-machine.html
    axis-security.html
    axis-migration.html
    decisions.html    every decision taken for you, to reconfirm
    axes.json         the judgment layer as data, so `--merge` can rebuild the pages
    findings.json     the same findings as data, so the next run can diff
```

Two commands fill it: `python tools\audit.py --release --html audit\<date>` runs the
deterministic layer, and `python tools\audit.py --merge audit\<date>` reads `axes.json` and
rebuilds the index around both layers (worst first, by the `rank` in each finding).

Rules for those pages:

- **Self-contained.** Inline CSS and no external fonts, scripts or images: the folder has to
  open by double-click, offline, in five years. Dark and light both, via
  `prefers-color-scheme`.
- **Worst first.** A finding is a row: severity, one sentence of what happens, `file:line`
  evidence, the smallest fix. A finding without evidence is not printed.
- **No verdict by colour alone.** Every state also says the word: `fail`, `warn`, `ok`, `info`.
- **index.html is the only page a person needs to open**, and it says what was *not* checked.

## After the audit: the decisions file

Not before it. `docs\DECISIONS.md` is written **after** the audit run, compiled from three
inputs: the project's own record (the commits, the docs, the settings model), the audit's
findings - a finding that says "this was decided silently" is a decision entry - and the
punches that were declined along the way. One card per decision: what, why, cost, reverse,
where.

`audit.py --html` renders it into `audit\<date>\decisions.html`, one card with keep / change /
discuss and a button that copies the verdicts. The renderer already exists and stays dormant
while the file does not; the file is generated as part of the audit's output, not maintained by
hand alongside the code, because a decision with no entry is an unreviewed default.

## Publishing (what "1.0.0" means here)

1.0.0 is "ready to post to GitHub", not "a build I'd sign off on". The script reports these; the
decisions are yours:

- **Licence.** MIT at the root, and the release carries it beside a `NOTICE` naming
  `dnscrypt-proxy` and the embedded Python. Closed in 1.6.2 (D19).
- **Remote.** `origin` is `asdaa0/dnsroute`. Closed in 1.6.2.
- **The seed list.** Resolved in 1.5.9 (D18): `blocked-domains.txt` ships with a header and no
  names, so a fresh install starts empty and a public repo publishes nobody's browsing.
- **Machine records.** `state/` is ignored and nothing under it is tracked, so no measurement of
  this machine is in the tree; the history that could have carried one is gone with the 1.0.0
  squash (D23).
- **History.** A tracked file's *history* is public too, which is why the public repository is a
  single commit at 1.0.0: the internal builds stay on the local `archive/pre-1.0` branch.
- **README as the front page.** Requirements, install from the zip, what it changes on the
  machine, what it does not do, and the licence - in that order, before the architecture.

## The development loop

Everything above asks whether the files are right. This asks what a change is checked against
before it becomes an install - because the install is where the rest of this audit is decided,
and a release built to find out whether something works is a test that costs a UAC prompt.

The numbers at 1.5.8, from `python tools\audit.py` and `git log`:

| | |
|---|---|
| Python / PowerShell / batch | 4,353 / 2,105 / 170 lines |
| tests | 12, in one file, covering `scripts/config.py` only |
| modules no test names | 10 of 13, `dnsroute_lib` among them |
| releases | 20 over two days - 13 on 2026-12-12, 7 on 2026-12-13 |
| CI, linter config, remote | none |

Worst first, by what the gap would cost rather than by what is easiest to fix:

1. **The rule logic has no test, and it is one substitution away.** Every Windows call in
   `scripts\dnsroute_lib.py` goes through `run_ps`, and `_reconcile_locked(wanted)` already takes
   its input as an argument. A fake `nrpt_rules` returning a canned table plus a fake `run_ps`
   gives real coverage of add, remove, dedupe, the root exemption and the lock - no machine, no
   admin, no install. This is the cheapest safety in the folder, and every other item here is
   worth less until it exists.
2. **No fresh install and no uninstall has run since the layout split** (`STATE.md` item 5).
   Highest blast radius in the project: a half-finished install leaves a resolver that answers
   nothing. Needs a clean `%APPDATA%\dnsroute` - a second Windows profile or a VM snapshot, not
   another upgrade over the live install.
3. **The release is being used as the dev loop.** Twenty builds in two days, eight of them inside
   32 minutes, is a version bump and a UAC prompt per wording change. Iterating after a successful
   install needs neither: `robocopy <release> <install> /E /XF VERSION`, restart the tray and
   watcher tasks, confirm the two trees match. Build a candidate, run the checklist once, tag.
4. **2,105 lines of PowerShell with no analyser.** The silent failures this project already
   documents - `"$name: text"`, a parameter named `$args`, non-ASCII in a BOM-less file, a write
   followed by `-ErrorAction SilentlyContinue` - are linter rules, not folklore. A
   `PSScriptAnalyzerSettings.psd1` turns the memory into enforcement.
5. **No CI.** One `windows-latest` workflow running `unittest`, `audit.py --release` and the
   PowerShell analyser makes payload drift, a stale verb and a broken test fail on push instead of
   at build time. It is the one check here that cannot be skipped in a hurry.
6. **4,353 lines of Python with no type check.** Lowest value of the six; `ruff` as a dev-only
   dependency would have found the dead `nrpt_add` and the shadowed names for free.
7. **The version numbering lies to a stranger.** `VERSION` is 1.5.8 while this file calls the
   publish version 1.0.0. Twenty releases before 1.0.0 reads as a broken repository. Either this
   line is 0.9.x, or the publish version is 2.0.0 - decide before the remote exists.

What is already right, and should not be traded for any of the above: `tools\audit.py` (its
project-specific invariants - payload against tracked, tasks against the uninstaller, settings
declared against documented and read - are things no off-the-shelf tool checks),
the one-settings-module rule, and `dnsroute.bat` as the single entry point.

Where each is checked: 1, 3, 4 and 5 by `check_method` in `tools\audit.py`; 2 by the passes
below; 6 and 7 by a person, once.

### Which tool does which pass

The loop matters more than the agent, but they are not interchangeable:

| pass | best tool | why |
|---|---|---|
| rule tests, CI, linter sweep | a CLI agent in the repo | mechanical and multi-file; `git diff` is the review surface |
| install, uninstall, failure drills | this machine, driven from here | needs UAC, a rendered window, tasks as SYSTEM |
| wording, menu shape, console pass | a person, with `console-preview.ps1` | no tool can judge whether a line reads well |

The failure mode to avoid is the one that produced twenty releases: an agent that cannot run the
check runs the installer instead.

## Passes that need a machine

1. **Fresh install.** Build, then install from the zip on a profile with nothing in
   `%APPDATA%\dnsroute`. Expect: one UAC prompt, no question, a readable window, `active`,
   tray up, reboot still `active`.
2. **Upgrade over an install.** Same zip, old version installed. Settings, list and tunnels
   kept; `bin\VERSION` bumped; stale files gone; tasks re-registered; `config.log` says what
   the settings file gained or lost.
3. **Uninstall.** Every `dnsroute*` task gone, service gone, NRPT rules gone, DNS back to the
   address `instant.json` recorded, registry key and Start Menu folder gone, no copy left in
   Program Files, and `dnsroute.toml`, `blocked-domains.txt`, `vpn\` still there.
4. **Every tray toggle**, each with the log line it should leave behind.
5. **Failure drills** from `docs\TESTING.md` §9: stop the service, kill the watcher, rename
   `dnscrypt-proxy.exe` and watch it fail open.
6. **The settings file on a real file**: add a key, rename one, delete one by hand, save, and
   watch the tray put it right within a second.
7. **Read both windows end to end** - setup and finish-setup - as a person would, on a normal
   size terminal and on a maximised one.
8. **Read every doc page against the code**, command by command and setting by setting.

## Known findings at the start

Found while getting to 1.5.7; each is a decision to make, not a bug to assume.

- `scripts\dnsroute_lib.py:nrpt_add` is defined and never called. Remove it, or find what
  should have been using it.
- The three `state\2026-12-11-*.json` measurement records are tracked although `state\` is
  ignored. They are the evidence behind `docs\ARCHITECTURE.md`; decide whether that belongs in
  `docs\` instead.
- `vendor\dcp.zip` (5.1 MB) and `vendor\resolvers.md` are tracked and not shipped. Sources
  for what is beside them; keep for rebuildability or drop.
- `assets\source\` holds the two SVGs the shipped PNG and ICO are rendered from. It is
  gitignored: a checkout gets the icons, not the artwork, and the sheet is regenerated with
  `tools\tray.ps1 -DumpIcons <path>`.
- `tools\probe-suffix.ps1` is a one-off probe that no document mentions. Its log path is now
  relative to the script (it hardcoded `C:\Users\<name>\Projects\dnsroute`), so it runs from any
  checkout.
- `dnsroute.toml` at the checkout root is a leftover from the old layout (gitignored). The
  next `migrate()` deletes it.
- No log rotates. `ensure` writes a line a minute and the watcher writes per event, so
  `logs\` grows for as long as the machine runs. Decide a cap and where it lives.
- `dnsroute.bat status` run from the checkout reports on the checkout's `data\`, not on an
  installed copy. Correct by design, surprising in practice - decide whether it should say so
  on the line.

## Order

Worst first, because that is the order the damage would arrive in:

1. install / uninstall symmetry and the DNS hand-back
2. the settings schema and its migration
3. the failure paths (fail open, keep-alive, watcher restart)
4. docs against code
5. dead files, dead code, weight
6. the release artefact itself

The development loop above is not one of these passes - it decides whether a change arrives at
them checked or not, which is why the tests and the CI come first.

Write the result down in `docs/STATE.md` when the audit is done, and leave this page as the
checklist for the next one.
