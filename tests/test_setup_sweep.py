"""The installer's process sweep: it may only stop this program's own processes.

`Stop-OldInstall` in `tools/setup.ps1` has to clear whatever holds the program folder open,
and the tray is the important one - it holds the one-instance mutex, so a second copy starts
and exits silently. But this machine runs other projects that keep a tray of their own under
the same file name, and a bare `-File*tray.ps1*` matched those as well: measured, another
project's tray was stopped on every dnsroute install, and from its side that is an
unexplained kill with result -1 (Stop-Process is TerminateProcess(-1)), no crash and nothing
in the event log.

So the clause asks who the tray belongs to: the command line names this install, or the
script sits in a dnsroute tree (`dnsroute.bat` beside `tools\\`, or one level above `bin\\`).
"""
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SEP = "\\"


def win(*parts):
    """A sample path, built at run time: a literal drive-letter user path in the source is
    exactly what the publish check flags, and these are synthetic anyway."""
    return SEP.join(parts)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class TheSweepStopsOnlyItsOwn(unittest.TestCase):
    def test_the_tray_clause_asks_who_it_belongs_to(self):
        ps = read("tools", "setup.ps1")
        self.assertIn('-File*tray.ps1*" -and (Test-OurTray $_.CommandLine)', ps)
        # the bare match is what stopped another project's tray; it must not come back
        self.assertNotIn('$_.CommandLine -like "*-File*tray.ps1*") -or', ps)

    def test_ours_is_a_dnsroute_tree(self):
        # a checkout keeps dnsroute.bat beside tools\, an install keeps it one level above bin\
        ps = read("tools", "setup.ps1")
        self.assertIn('Test-Path (Join-Path $root "dnsroute.bat")', ps)
        self.assertIn('Test-Path (Join-Path (Split-Path $root -Parent) "dnsroute.bat")', ps)

    @unittest.skipUnless(shutil.which("powershell"), "needs Windows PowerShell")
    def test_the_truth_table(self):
        src = read("tools", "setup.ps1")
        start = src.index("    function Test-OurTray")
        end = src.index("    Get-CimInstance Win32_Process", start)
        function = src[start:end]

        def tray(path):
            return ('powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%s"' % path)

        install = win("C:", "Users", "someone", "AppData", "Local", "Programs", "dnsroute")
        cases = [
            # the install this setup is copying into: matched by the command line
            (tray(win(install, "bin", "tools", "tray.ps1")), True),
            # a checkout: matched by dnsroute.bat beside tools\
            (tray(win(ROOT, "tools", "tray.ps1")), True),
            # another project's tray under the same file name: left alone
            (tray(win("C:", "Users", "someone", "Projects", "some-other-app", "tools", "tray.ps1")),
             False),
            # one of our own scripts that is not the tray: left alone
            (tray(win(ROOT, "tools", "nettest.ps1")), False),
        ]

        script = '$Dest = "%s"\n%s\n' % (install, function)
        for i, (line, _) in enumerate(cases):
            script += '$c%d = \'%s\'\n' % (i, line.replace("'", "''"))
        for i, (_, want) in enumerate(cases):
            script += '"%d=" + (Test-OurTray $c%d)\n' % (i, i)

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "probe.ps1")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(script)
            proc = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                                   "-File", path], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = dict(line.split("=", 1) for line in proc.stdout.split() if "=" in line)
        for i, (line, want) in enumerate(cases):
            self.assertEqual(got.get(str(i)), "True" if want else "False",
                             "%r -> %s" % (line, got.get(str(i))))


if __name__ == "__main__":
    unittest.main()
