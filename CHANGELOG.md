# Changelog

Everything before 0.9.0 was built and used on one machine and never published; the version
numbers from that period do not exist here.

## 1.0.0 - the dove, and one commit

- The tray icon is the dove itself in the colour of the state: green when names are routed, amber
  when they are not, grey when the resolver is down, and a duller fill of the same colour for the
  two half-states. `tray.icon = "badge"` keeps the old white bird with a dot in the corner; both
  are under Tools, ticked like the routing scope, and a hand edit of `dnsroute.toml` takes effect
  within 2.5 s without a restart.
- `tools/tray.ps1 -DumpIcons <png>` draws both styles at every size on a dark and a light band,
  from the same function the tray uses, so the picture cannot drift from the icon.
- The Tools submenu highlights again: the hover guard asks the strip the item belongs to instead
  of a flag the menu sets, so moving into a submenu no longer blanks every item in it.
- The editable SVG sources of the icon are out of the repository (ignored); the rendered PNG and
  ICO the build ships are tracked.
- **The installer stops its own tray, not every tray on the machine.** `setup.ps1` matched any
  PowerShell running a `-File ...tray.ps1`, so every install also stopped another project's tray
  under that name - from its side an unexplained kill with result -1 and nothing in the event
  log. The clause now asks who the tray belongs to: the command line has to name this install,
  or the script has to sit in a dnsroute tree.
- The dead `nrpt_add` is gone from `scripts/dnsroute_lib.py`.
- The public history is one commit. The 0.9.x prereleases and their tags are deleted; the
  internal builds stay on the local `archive/pre-1.0` branch.

## 0.9.24 - no picture, and a shorter tooltip

- The tray screenshot is gone from the README and from the repository. `-ShotMenu` stays: it is
  the only way to render the menu without a tray, and the tests use it to prove that a screenshot
  run leaves no icon and no pid behind.
- The notification-area tooltip is the state alone - `dnsroute: active`, `dnsroute: paused` -
  instead of a sentence with a count in it.

## 0.9.23 - the README stops explaining the inside

- The README is now what a person needs to install, update, configure and diagnose: install,
  upgrade and remove, updates, commands, the tray, settings, limits, troubleshooting, licence.
  It went from 413 lines to 307.
- The inner workings moved to `docs/ARCHITECTURE.md`: how a lookup is routed and the three parts
  that do it, the file tables, the block kinds, the VPN-config path, what the adapter points at
  in each state, and what needs administrator rights. Nothing was dropped, only moved.
- The tray picture is rendered from the installed menu: the version line grey and in line with
  the status rows.

## 0.9.22 - the README states functions

- The introduction is written the way the tool's peers write theirs: what it is (a name-scoped
  DNS bypass for Windows), what happens to a name an ISP blocks, and which Windows mechanism
  performs the split. No second person, no em dashes, no "nothing is tunnelled" reassurance -
  properties are stated as functions or left to the sections that describe them.
- Requirements are a line of their own, as in GoodbyeDPI's README.

## 0.9.21 - a README written for the person who needs it

- The intro now says what the tool is, for someone whose ISP answers with a block page: those
  names resolve through Cloudflare over encrypted DNS, every name by default so a first visit
  works, and nothing is tunnelled or proxied. `route.scope`, the list file and the rest moved
  down to where the detail belongs.
- "this PC" is gone, and the VPN sentence no longer names ProtonVPN - it says a VPN, an overlay
  network like Tailscale, or both, because that is what the rule ordering actually does.

## 0.9.20 - the pointer-outside guard, with its tests

- 0.9.19 was tagged with two stale test assertions and never released (CI failed, tag deleted).
  The behaviour is the same; the tests now match the code.

## 0.9.19 - nothing is hot while the pointer is outside the menu

- **The first row kept its outline after the pointer left upward.** Measured: sending the strip
  `WM_MOUSELEAVE`, moving it to a point over no item, and calling its own `OnMouseLeave` all left
  the hot item in place, so any repaint drew the outline again. There is no public - or reachable
  private - way to clear it.
- So the renderer decides instead: `PointerInside` is false between `MouseLeave` and `MouseEnter`,
  and while it is false no item background is drawn at all. No outline can survive the pointer
  leaving, upward or downward.

## 0.9.18 - the rectangle closes, and a stale outline is repainted

- **The right vertical was missing.** The rectangle ran to the menu's edge, where the border
  clipped it. Measured from a screenshot: the stock hot rectangle sits 1 px in on the left and
  13 px in on the right of a 378 px menu, and the renderer now uses the same insets.
- **A row that is no longer hot is repainted.** The strip usually invalidates the old hot item,
  but a custom renderer can leave its outline behind; a `MouseMove` handler invalidates that one
  row whenever the pointer is elsewhere in the menu, in either direction.

## 0.9.17 - the hover matches, because the renderer says so

- **Enabled and disabled items are drawn differently.** Windows fills the hot state of an enabled
  menu item (a pale accent bar) and only outlines a disabled one - and every status line is
  disabled. The line looked wrong however it was positioned, because it was the only enabled row
  in the block.
- A small `ToolStripProfessionalRenderer` now draws that one item's background itself: the same
  1 px `#0078d4` rectangle across the full strip width when it is hot, nothing otherwise. Every
  other item still goes through the stock renderer, so checkmarks, separators and the rest are
  untouched - rendered and checked.

## 0.9.16 - back to a menu item, held open by a cancelled close

- **The hover is the menu's own again.** The line is an ordinary `ToolStripMenuItem`, so the strip
  draws its hover rectangle around the whole row. The hosted Label could never match it: a
  `ToolStripControlHost` is laid out after the check column and the strip reserves 61 px to its
  right, so a hand-drawn rectangle always started at the text and ended short - measured, not
  guessed.
- **The close is cancelled while the click is handled**, not worked around: `MouseDown` sets
  `$script:holdMenu`, `Closing` cancels while it is set, and it is cleared on `MouseLeave`, on any
  other item's click, and on Esc, so the menu can always be dismissed.
- Measured after: the menu is 380 px wide again (the host had pushed it to 413) and the line
  starts at x=38 like every other status line.
- One trade: the description is the strip's own tooltip again, so its delay is Windows' (~1 s)
  rather than a number in this file. It is still hidden when the menu closes.

## 0.9.15 - the line says it is checking

- Clicking the version line puts `version: 0.9.14 (checking...)` on it for the second the request
  takes, instead of leaving `(up to date)` there as if the click did nothing. The tooltip says
  "Asking GitHub whether a newer release exists."; the answer replaces both when it lands.
- It is drawn from one place: `Update-VersionLine` checks whether a check is in flight, so a
  repaint during the request cannot put the old text back.

## 0.9.14 - a version bump, nothing else

No code change: the tree is 0.9.13's with a new number.

## 0.9.13 - the update asks again before it installs

- **A stale line cannot install an old release.** The line's answer can be hours old - the daily
  check, or a release published while the menu sat open. `install()` now asks GitHub once, at the
  moment of the click, and installs what that call returns: one request for both the version and
  its assets, instead of a check followed by a second lookup that could disagree.
- **It says when the answer moved**: `9.9.9 was published after the line last asked (it showed
  9.9.8)`, then `installing 9.9.9 (this install is 0.9.12)`.
- **GitHub being down is a message, not a traceback**: `could not reach GitHub: ... nothing was
  installed`, and the same for a download that fails. Three tests: the live answer wins over the
  state file, nothing to do when it is current, and a dead network returns 1.

## 0.9.12 - the hover looks like the menu's, and the tooltip waits

- The version line's hover is the menu's own hot state: a 1 px `#0078d4` outline with the
  background untouched (measured from a screenshot of a hovered status line), not a filled
  accent row with white text.
- Hovering it also clears the row the strip still had hot - a hosted control eats the mouse move
  that would have done it, so two rows looked hovered at once.
- The description waits 1.2 s before it appears (was 0.7 s) and 0.3 s before it reappears.

## 0.9.11 - the version line is a control, not a menu item

- **The menu no longer closes when you click it.** A `ToolStripMenuItem` closes its drop-down on
  click by design, and the close arrives *before* the Click handler: measured with real mouse
  messages, the order is `mouseleave -> itemclicked -> closing -> click -> mouseup`, so an
  `AutoClose` set in MouseUp was always too late. The line is a `Label` inside a
  `ToolStripControlHost` now - a hosted control receives the click and the menu stays up.
  Verified side by side with the same messages: the item closes the menu, the label does not.
- **The tooltip is a real `ToolTip` control**, so `Closing` can hide it. The strip's private one
  needed reflection and still lingered.
- The label matches the status lines: same font, same 24 px row, 3 px left padding (measured from
  the rendered pixels, not guessed), and the hover highlight is drawn by hand because a hosted
  control does not get the menu's.

## 0.9.10 - one check at a time, and the menu stops closing

- **The check runs in its own process.** It used to run on the UI thread: a click froze the menu
  for the second the request takes, and a second click queued behind the first. Now the click
  returns at once, a click while one is running is ignored, and the line repaints from the
  timer when the process exits - while the menu is still open.
- **The menu no longer closes at random.** The 400 ms `AutoClose` restore raced the click's own
  close; it now goes back when the pointer leaves the menu, which is after that close and before
  any outside click. Every other item closes explicitly.
- **One check across processes.** `update.py` takes `state\update.lock` without waiting, so a
  tray click, a second click and the keep-alive task cannot write the state file at once.

## 0.9.9 - a version bump, nothing else

No code change: the tree is 0.9.8's with a new number, so the update path can be walked once
more from an install that is already current.

## 0.9.8 - the menu stays open, and the tooltip goes

- **The menu stays open through a check.** Cancelling `Closing` is not enough: once the item's
  own text changes, the strip hides anyway. `AutoClose` is the switch that holds it - dropped on
  mouse-up and put back 400 ms after the click, because the close is processed after the click
  handler returns. Verified on a bare strip: visible after the click, `AutoClose` restored, next
  close works.
- **The tooltip goes when the menu does.** A ToolStrip tooltip is a private `ToolTip` that
  outlives the menu; clearing the item's text does not hide one already on screen, so the strip's
  own tooltip is asked to hide on close.

## 0.9.7 - a version to test the line with

- Nothing about the line changed: this tag exists so the whole path can be walked on a machine
  that is already current - grey `version: 0.9.6 (up to date)`, a click that changes nothing
  when there is no newer release, the line turning bold green when there is one, and a click on
  that starting the update.
- One hardening: a second click while the first check is still running is ignored instead of
  starting a second `update.py`.

## 0.9.6 - the click answers where you are looking

- **The line repaints.** A finished check did not change the menu: the refresh returned early
  when the service/dns/rules probe was unchanged, and a check changes none of those. The version
  line is now updated before that comparison, so the answer appears the moment it arrives.
- **The menu stays open** when the click only asks - the close that click triggers is cancelled
  once, so the line can change in place. Every other item still closes the menu.
- **No balloon.** The answer is on the line; a Windows notification saying "up to date" was
  noise, and it carried the "Windows PowerShell 5.1" title of the process behind it.
- **The tooltip goes when the menu does.** A ToolStrip tooltip outlives the menu that showed it;
  the text is cleared on close and restored on open from the last computed value.

## 0.9.5 - one line, not two

- The version and the update state are one item: `version: 0.9.4 (up to date)` in grey, or
  `version: 0.9.4 (update available)` in bold green, and that item is the updater's only
  control. When it last asked and when it asks next are in the tooltip, not on the menu.

## 0.9.4 - a screenshot leaves no trace

- The README picture is rendered by running the real tray for a moment (`-ShotMenu`), and that
  run added a second icon to the notification area and overwrote `state\tray.pid` with its own
  dead pid - the file `uninstall.ps1` and `setup.ps1` read to find the tray. It now writes no
  pid, shows no icon, and cannot touch a paused install. Both files verify the pid before using
  it, so nothing was broken, but a pid file pointing at nothing is a trap for the next reader.

## 0.9.3 - grey means nothing to do

- The update line with nothing to install is drawn in the same grey as the rest of the status
  block instead of normal text. It still takes a click - that is how you ask now - but it reads
  as a status line, not as an action. Green, bold and `- click to install` appear only when
  there is a release to install.

## 0.9.2 - the update line tells the truth

- **No more offering the version it is already running.** After an update the state file still
  said `newer: true` until the next daily check, so the menu offered 0.9.1 to a 0.9.1 install in
  amber. Two fixes: the tray compares the release against the `VERSION` it is actually running
  before it offers anything, and the updater clears the state when it hands over to the
  installer. A stale file can no longer produce a false offer.
- **Green when there is an update**, grey when there is not. Amber was neither: it read as a
  warning on a line that is good news.

## 0.9.1 - the updater gets a face

- **The tray says which version it is.** `version: 0.9.1` in the grey status block, read from
  the `VERSION` file beside the program.
- **One update control, not two.** The same block has one line that is both the status and the
  button: `update: up to date - 6 min ago`, or `update: 0.9.1 available - click to install` in
  amber. Clicking it when it already knows of a release downloads and installs it; clicking it
  when it does not asks GitHub again, now, and answers in a balloon. The Tools submenu no longer
  carries a second item.
- **A progress bar for the 17 MB download**, in both paths. `install.ps1` draws the PowerShell
  progress bar instead of `Writing web request... (Number of bytes written: 16244759)`, and
  `dnsroute.bat update` draws `[########----] 62% 10.5 / 16.9 MB` in its console.

## 0.9.0 - first public build (prerelease)

The first build anyone else can install. A prerelease on purpose: it exists to be installed
from the README's one line, updated from the tray, and uninstalled, before 1.0.0 is called.

**Install and update**

- One line: `irm https://raw.githubusercontent.com/asdaa0/dnsroute/main/install.ps1 | iex`.
  It reads the newest release, downloads the zip, verifies its SHA-256 and starts the installer.
  One UAC prompt, no prerequisites - the release carries its own Python and `dnscrypt-proxy`.
- The manual zip is the second option, and it carries the SmartScreen warning a browser
  download earns. The `irm` path does not: PowerShell sets no mark of the web.
- Updates: a daily check in the keep-alive task, an `update: <version> available` line in the
  tray, and `dnsroute.bat update`. It never installs anything by itself, and `update.check =
  false` stops the check.

**How the routing works**

- Names in `blocked-domains.txt` are resolved through `dnscrypt-proxy` over DoH to Cloudflare;
  every other name keeps using the ISP resolver. Windows NRPT rules do the split, one rule per
  name plus `.name` so subdomains are covered.
- `route.scope = "all"` (the default) sends every name through the resolver, so a first visit
  to a blocked site works without waiting for the block page. `"listed"` narrows it.
- The watcher reads the Windows DNS Client log, promotes a name that answered with the block
  page, and re-applies the rules when Windows or a VPN wipes them. The keep-alive restarts the
  resolver and, if it will not answer, fails open to `1.1.1.1` rather than black-holing DNS.
- Coexists with Tailscale MagicDNS and with a ProtonVPN catch-all: a name-specific rule
  outranks both.

**Everything else**

- Tray icon with a badge per state, a menu that is three decisions long, and a `Tools` submenu.
- `dnsroute.bat status | nettest | speedtest | scope | record | learn | test | update`.
- A WireGuard scope for names blocked below DNS (`sni`, `ip`), with `AllowedIPs` narrowed to
  the blocked names so the default route is never taken.
- Settings live in `%APPDATA%\dnsroute\dnsroute.toml` and survive an upgrade; an uninstall
  keeps them, `uninstall-clean.cmd` does not.

**The release itself**

- Built and published by `.github/workflows/release.yml` on a clean Windows runner: tests,
  `tools/audit.py --release`, build, upload. Assets: the zip, its `.sha256`, `VERSION`,
  `install.ps1`.
- MIT. `NOTICE` names the two bundled pieces: dnscrypt-proxy (ISC) and the Python runtime (PSF).
