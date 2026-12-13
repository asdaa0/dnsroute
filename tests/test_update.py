"""The update path: one endpoint, one comparison, and no way to install by accident.

The three files that have to agree are scripts/update.py (the check and the install),
install.ps1 (the bootstrap a stranger pastes) and dnsroute.bat (the verb). A repo name or an
endpoint that drifts in one of them is a release nobody can install, so it is held here.
"""
import contextlib
import io
import os
import re
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import config   # noqa: E402
import update   # noqa: E402


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def ps_code():
    """install.ps1 without its comments: a comment may explain what the script avoids."""
    return "\n".join(l for l in read("install.ps1").splitlines()
                     if not l.strip().startswith("#"))


class VersionOrder(unittest.TestCase):
    def test_reads_the_version_beside_the_program(self):
        # a checkout keeps VERSION at the root; an install keeps it in bin\ beside the code
        self.assertEqual(update.current(), read("VERSION").strip())

    def test_reads_three_numbers(self):
        self.assertEqual(update.parts("1.2.3"), (1, 2, 3))
        self.assertEqual(update.parts("v1.2.3"), (1, 2, 3))
        self.assertEqual(update.parts("1.2"), (1, 2, 0))

    def test_a_prerelease_suffix_compares_as_its_release(self):
        self.assertEqual(update.parts("1.0.0-rc1"), (1, 0, 0))

    def test_newer(self):
        self.assertTrue(update.newer("0.9.1", "0.9.0"))
        self.assertTrue(update.newer("1.0.0", "0.9.9"))
        self.assertTrue(update.newer("0.10.0", "0.9.9"))
        self.assertFalse(update.newer("0.9.0", "0.9.0"))
        # never a downgrade: the release list can hold anything, the install does not go back
        self.assertFalse(update.newer("0.9.0", "1.6.5"))

    def test_nonsense_does_not_raise(self):
        self.assertEqual(update.parts(""), (0, 0, 0))
        self.assertEqual(update.parts("banana"), (0, 0, 0))


class OneEndpoint(unittest.TestCase):
    """install.ps1 and update.py must ask the same question, or one of them installs nothing."""

    def test_same_repo(self):
        self.assertIn(update.REPO, read("install.ps1"))

    def test_both_include_prereleases(self):
        # /releases/latest hides them, and a 0.x build is published as a prerelease
        self.assertIn("releases?per_page=1", update.RELEASES)
        self.assertIn("releases?per_page=1", ps_code())
        for text in (update.RELEASES, ps_code()):
            self.assertNotIn("/releases/latest", text)


class NeverInstallsByItself(unittest.TestCase):
    def setUp(self):
        self.called = []
        self._check, self._install = update.check, update.install
        update.check = lambda *a, **k: {"newer": True, "latest": "9.9.9"}
        update.install = lambda: self.called.append("install") or 0
        self.addCleanup(setattr, update, "check", self._check)
        self.addCleanup(setattr, update, "install", self._install)

    def test_check_only_asks(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(update.main(["--check"]), 0)
        self.assertEqual(self.called, [])

    def test_json_only_reads(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(update.main(["--json"]), 0)
        self.assertEqual(self.called, [])


class Bootstrap(unittest.TestCase):
    def test_does_not_exit_the_callers_shell(self):
        # `irm ... | iex` runs in the person's own PowerShell: exit would close the window
        # before they could read the failure
        self.assertFalse([l for l in ps_code().splitlines()
                          if l.strip().lower().startswith("exit")])

    def test_runs_inside_a_scope(self):
        self.assertIn("& {", read("install.ps1"))

    def test_is_not_in_the_zip(self):
        build = read("tools", "build-release.py")
        self.assertNotIn('"install.ps1",\n', build.split("FILES = [")[1].split("]")[0])

    def test_the_module_ships(self):
        self.assertIn('"scripts/update.py"', read("tools", "build-release.py"))

    def test_the_verb_exists(self):
        self.assertIn('if /i "%~1"=="update"', read("dnsroute.bat"))


class TrayControl(unittest.TestCase):
    """One control, not two: the version line is the button, and the grey block names the build."""

    def test_the_grey_block_shows_the_version(self):
        self.assertIn('"version: "', read("tools", "tray.ps1"))

    def test_the_version_line_is_a_menu_item(self):
        # a real item, so the strip draws its own hover rectangle around the whole row; the
        # close it triggers on click is cancelled while holdMenu is set
        ps = read("tools", "tray.ps1")
        self.assertRegex(ps, r"\$miVersion\s+= New-Object System\.Windows\.Forms\.ToolStripMenuItem")
        self.assertIn("$miVersion.add_MouseDown({ $script:holdMenu = $true })", ps)
        self.assertIn("if ($script:holdMenu) { $e.Cancel = $true; return }", ps)

    def test_the_menu_can_still_be_dismissed(self):
        # the flag must not be able to trap the menu: leaving it, clicking another item and Esc
        ps = read("tools", "tray.ps1")
        self.assertIn("$menu.add_MouseLeave({", ps)
        self.assertIn("$script:holdMenu = $false", ps)
        self.assertIn("$e.ClickedItem -ne $miVersion", ps)
        self.assertIn("[System.Windows.Forms.Keys]::Escape", ps)

    def test_there_is_one_update_item_not_two(self):
        ps = read("tools", "tray.ps1")
        self.assertNotIn("$miUpdate", ps)
        self.assertNotIn('"Check for updates"', ps)

    def test_the_menu_does_not_offer_the_version_it_runs(self):
        # a stale state\update.json must not produce an offer for the build already installed
        self.assertIn("Test-Newer $upd.latest $Version", read("tools", "tray.ps1"))

    def test_the_version_line_repaints_without_a_probe_change(self):
        # a check changes no probe value, so the line is written before the early return
        ps = read("tools", "tray.ps1")
        self.assertLess(ps.index("    Update-VersionLine\n"),
                        ps.index("if ($key -eq $script:lastKey)"))

    def test_a_check_says_nothing(self):
        m = re.search(r"\$miVersion\.add_Click\(\{(.*?)\n\}\)", read("tools", "tray.ps1"), re.S)
        self.assertIsNotNone(m)
        self.assertNotIn("ShowBalloonTip", m.group(1))

    def test_the_check_runs_off_the_ui_thread_and_once(self):
        ps = read("tools", "tray.ps1")
        self.assertIn("if (-not $script:checkProc.HasExited) { return }", ps)
        m = re.search(r"\$miVersion\.add_Click\(\{(.*?)\n\}\)", ps, re.S)
        self.assertIsNotNone(m)
        self.assertIn("Start-UpdateCheck", m.group(1))
        self.assertNotIn("update.py", m.group(1))

    def test_a_running_check_says_so(self):
        ps = read("tools", "tray.ps1")
        self.assertIn("(checking...)", ps)
        self.assertIn("if ($asking)", ps)
        m = re.search(r"function Start-UpdateCheck \{(.*?)\n\}", ps, re.S)
        self.assertIsNotNone(m)
        self.assertIn("Update-VersionLine", m.group(1))

    def test_the_version_line_is_drawn_like_a_status_line(self):
        # an enabled item gets a filled hot state; every status line is disabled and gets an
        # outline, so this one item's background is drawn by a renderer that knows the difference
        ps = read("tools", "tray.ps1")
        self.assertIn("class DnsRouteVersionRenderer", ps)
        self.assertIn("$script:renderer = [DnsRouteVersionRenderer]::new($miVersion)", ps)
        self.assertIn("$menu.Renderer = $script:renderer", ps)
        self.assertIn("if (!e.Item.Selected) { return; }", ps)

    def test_the_hover_rectangle_closes_inside_the_menu(self):
        # the stock rectangle is 1 px in on the left and ~13 on the right of a 380 px menu; one
        # that reaches the edge loses its right vertical to the menu border
        ps = read("tools", "tray.ps1")
        self.assertIn("DrawRectangle(pen, 1, 0, e.ToolStrip.Width - 14", ps)

    def test_a_row_that_is_no_longer_hot_is_repainted(self):
        # a custom renderer can leave an outline behind when the strip moves on
        ps = read("tools", "tray.ps1")
        self.assertIn("$menu.Invalidate($miVersion.Bounds)", ps)

    def test_nothing_is_hot_while_the_pointer_is_outside(self):
        # the strip keeps its last hot item when the pointer leaves upward from the first row,
        # so the renderer refuses to draw a hot background while the pointer is outside. It asks
        # the strip the item belongs to - a flag set by the menu blanked the Tools submenu
        ps = read("tools", "tray.ps1")
        self.assertIn("private static bool PointerOver(ToolStrip strip)", ps)
        self.assertIn("if (!PointerOver(e.ToolStrip)) {", ps)
        self.assertNotIn("PointerInside", ps)

    def test_a_submenu_keeps_its_own_hover(self):
        # a drop-down is a strip of its own and shares the menu's renderer, so a MouseLeave on
        # the menu (which is what moving into the submenu produces) must not blank its items;
        # an item whose submenu is open stays lit while the pointer is inside that submenu
        ps = read("tools", "tray.ps1")
        self.assertIn("mi.HasDropDown", ps)
        self.assertIn("mi.DropDown.Visible", ps)
        # and the menu is repainted on both edges of the pointer, which is what clears the row
        self.assertIn("$menu.add_MouseLeave({", ps)
        self.assertIn("$menu.Invalidate()", ps)

    def test_the_tooltip_is_hidden_when_the_menu_closes(self):
        # the strip's own tooltip outlives the menu; clearing the text does not hide it
        ps = read("tools", "tray.ps1")
        self.assertIn('GetProperty("ToolTip"', ps)
        self.assertIn("$tip.Hide($menu)", ps)

    def test_a_screenshot_run_leaves_no_trace(self):
        # it bypasses the mutex, so it must not add an icon or claim the pid file that uninstall
        # and setup read to find the real tray. -DumpIcons is the same kind of run
        ps = read("tools", "tray.ps1")
        self.assertIn("$Inspect = [bool]($DumpMenu -or $ShotMenu -or $DumpIcons)", ps)
        self.assertIn("if (-not $Inspect) { $PID | Set-Content", ps)
        self.assertIn("$notify.Visible = -not $Inspect", ps)

    def test_the_badge_is_big_and_in_the_corner(self):
        # the status is the whole point of the icon, and at the 20 px a 125% display asks for a
        # smaller badge reads as a speck: every radius is a fraction of the size, and the badge
        # is anchored to the bottom-right corner rather than floating inside the art
        ps = read("tools", "tray.ps1")
        self.assertIn("$rim   = $size * 0.27", ps)
        self.assertIn("$core  = $size * 0.175", ps)
        self.assertIn("$cx = $size - $rim - 0.5", ps)

    def test_the_badge_can_be_looked_at_without_a_tray(self):
        # the sheet is drawn by New-BirdIcon itself, so the picture cannot drift from the icon
        ps = read("tools", "tray.ps1")
        self.assertIn("if ($DumpIcons) {", ps)
        self.assertIn("Save-IconSheet $DumpIcons", ps)
        self.assertIn("$ico  = New-BirdIcon $st.Hex $st.Filled $s $style", ps)

    def test_the_dove_is_the_default_icon(self):
        # two shapes, one setting: the coloured dove unless the file says otherwise
        found = [d for d in config.DEFAULTS if d[0] == "tray" and d[1] == "icon"]
        self.assertEqual(len(found), 1, "one setting declares the icon style")
        self.assertEqual(found[0][2], "bird")

    def test_the_icon_style_is_a_pair_of_ticks_in_tools(self):
        ps = read("tools", "tray.ps1")
        self.assertIn('"Icon: coloured dove"', ps)
        self.assertIn('"Icon: dot in the corner"', ps)
        self.assertIn("$miTools.DropDownItems.AddRange(@($miIconBird, $miIconBadge))", ps)
        self.assertIn('$miIconBird.add_Click({ Set-IconStyle "bird" })', ps)
        self.assertIn('$miIconBadge.add_Click({ Set-IconStyle "badge" })', ps)
        # the toggle hands the new icon over at once: the state is unchanged, so the probe key
        # would otherwise short-circuit the repaint
        self.assertIn('$script:lastKey = ""', ps)

    def test_a_hand_edited_icon_style_is_noticed(self):
        # the file is the setting, so an edit has to take effect without a restart
        ps = read("tools", "tray.ps1")
        self.assertIn('$wantIcon = Cfg "tray.icon" "bird"', ps)
        self.assertIn("if ($wantIcon -ne $script:iconStyle) { New-IconSet", ps)


class OneCheckAtATime(unittest.TestCase):
    """The tray, the keep-alive task and a second click can all ask at once."""

    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self._state, self._file = update.L.STATE, update.STATE_FILE
        update.L.STATE = self.dir
        update.STATE_FILE = os.path.join(self.dir, "update.json")
        self.addCleanup(setattr, update.L, "STATE", self._state)
        self.addCleanup(setattr, update, "STATE_FILE", self._file)

    def test_the_lock_is_exclusive(self):
        first = update._claim("update.lock")
        self.assertIsNotNone(first)
        self.assertIsNone(update._claim("update.lock"))
        os.remove(first)
        self.assertIsNotNone(update._claim("update.lock"))

    def test_a_second_check_does_not_ask_github(self):
        lock = update._claim("update.lock")
        self.assertIsNotNone(lock)
        asked = []
        old = update.release
        update.release = lambda: asked.append(1) or ("9.9.9", {})
        self.addCleanup(setattr, update, "release", old)
        state = update.check(quiet=True)
        self.assertEqual(asked, [], "a running check is not started again")
        self.assertIn("current", state)


class InstallAsksAgain(unittest.TestCase):
    """The line can be hours old: install asks GitHub again and installs what that says."""

    def setUp(self):
        import hashlib as _hashlib
        import tempfile
        import zipfile as _zipfile

        self.dir = tempfile.mkdtemp()
        self._state, self._file = update.L.STATE, update.STATE_FILE
        update.L.STATE = self.dir
        update.STATE_FILE = os.path.join(self.dir, "update.json")
        self.addCleanup(setattr, update.L, "STATE", self._state)
        self.addCleanup(setattr, update, "STATE_FILE", self._file)

        # a real release zip, so the download, the hash and the extract are the real code
        self.zip = os.path.join(self.dir, "dnsroute-9.9.9.zip")
        with _zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("dnsroute-9.9.9/setup.cmd", "@echo off\r\n")
        with open(self.zip, "rb") as f:
            self.digest = _hashlib.sha256(f.read()).hexdigest()

        self.started = []
        self._popen = update.subprocess.Popen
        update.subprocess.Popen = lambda args, **kw: self.started.append(args) or None
        self.addCleanup(setattr, update.subprocess, "Popen", self._popen)

        self._release, self._fetch, self._get = update.release, update.fetch, update.get
        self.addCleanup(setattr, update, "release", self._release)
        self.addCleanup(setattr, update, "fetch", self._fetch)
        self.addCleanup(setattr, update, "get", self._get)

    def serve(self, version):
        assets = {"dnsroute-%s.zip" % version: "zip",
                  "dnsroute-%s.zip.sha256" % version: "sha"}
        update.release = lambda: (version, assets)
        update.fetch = lambda url, path: shutil.copyfile(self.zip, path)
        update.get = lambda url, timeout=8: ("%s  x\n" % self.digest).encode()

    def test_it_installs_the_live_answer_not_the_line(self):
        # the line said 9.9.8; by the time of the click 9.9.9 existed
        update.L.save_json(update.STATE_FILE, {"checked": "x", "current": "0.9.0",
                                               "latest": "9.9.8", "newer": True})
        self.serve("9.9.9")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(update.install(), 0)
        self.assertIn("9.9.8", out.getvalue(), "it says what the line showed")
        self.assertIn("dnsroute-9.9.9", self.started[0][2])
        self.assertEqual(update.L.load_json(update.STATE_FILE, {})["latest"], "9.9.9")

    def test_nothing_to_do_when_the_live_answer_is_current(self):
        self.serve(update.current())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(update.install(), 0)
        self.assertEqual(self.started, [])

    def test_github_down_is_a_message_not_a_traceback(self):
        def boom():
            raise OSError("no route to host")
        update.release = boom
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(update.install(), 1)
        self.assertIn("could not reach GitHub", out.getvalue())
        self.assertEqual(self.started, [])


if __name__ == "__main__":
    unittest.main()
