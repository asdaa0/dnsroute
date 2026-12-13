"""dnsroute.bat is cmd, and a `for /f` command string is delimited by single quotes.

So a python one-liner cannot live inside one: the `sys.path.insert(0,r'%BIN%scripts')` that
`start` used needed its own pair of single quotes, which ended the command string early and
made cmd abort the whole batch with `import was unexpected at this time` - before the tray,
the watcher and the apply task were started, and before the hand-set adapter was taken back.
These are the rules that keep that class of failure out of the file.
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BAT = os.path.join(ROOT, "dnsroute.bat")

FOR_F_COMMAND = re.compile(r"\bfor\s+/f\b.*?\bin\s+\('", re.I)


def code_lines():
    """(line number, line) for everything that is not a rem comment."""
    with open(BAT, encoding="utf-8") as f:
        for n, line in enumerate(f.read().splitlines(), 1):
            if line.strip().lower().startswith("rem "):
                continue
            yield n, line


class ForCommandString(unittest.TestCase):
    def test_holds_exactly_one_quoted_command(self):
        for n, line in code_lines():
            if not FOR_F_COMMAND.search(line):
                continue
            with self.subTest(line=n, text=line):
                self.assertEqual(line.count("'"), 2,
                                 "a for /f command string ends at the first single quote")

    def test_carries_no_python_one_liner(self):
        for n, line in code_lines():
            if not FOR_F_COMMAND.search(line):
                continue
            with self.subTest(line=n, text=line):
                self.assertNotIn("-c ", line,
                                 "a python -c needs quotes cmd cannot carry: give the script a verb")


class StartVerb(unittest.TestCase):
    def test_asks_dnsowner_for_the_owner(self):
        text = "\n".join(line for _, line in code_lines())
        self.assertIn('"%BIN%scripts\\dnsowner.py" --owner', text)

    def test_takes_dns_back_when_the_adapter_is_hand_set(self):
        # the 1.6.4 fix is only worth anything if the line that reads the owner still runs
        text = "\n".join(line for _, line in code_lines())
        self.assertIn('if /i "%OWN%"=="manual" schtasks /run /tn dnsroute-instant-on', text)


class TrayShortcut(unittest.TestCase):
    """tray.cmd is the double-click for "the icon is gone": it must name the task `start` runs,
    and it has to be in the payload or the release ships without it."""

    def test_names_the_task_start_runs(self):
        with open(os.path.join(ROOT, "tray.cmd"), encoding="utf-8") as f:
            shortcut = f.read()
        with open(BAT, encoding="utf-8") as f:
            batch = f.read()
        tasks = re.findall(r"schtasks /run /tn (\S+)", shortcut)
        self.assertEqual(len(tasks), 1, "tray.cmd runs exactly one task")
        self.assertIn("schtasks /run /tn " + tasks[0], batch)

    def test_is_in_the_release_payload(self):
        with open(os.path.join(ROOT, "tools", "build-release.py"), encoding="utf-8") as f:
            build = f.read()
        self.assertIn('"tray.cmd"', build)


if __name__ == "__main__":
    unittest.main()
