"""What happens to dnsroute.toml when the settings change between versions.

Run from the project root:

    python -m unittest discover -s tests -v

Each test points config at a throwaway folder, so the checkout's own data\\dnsroute.toml is
never touched.
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import config  # noqa: E402


class ReconcileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = self.tmp.name
        config.DATA = self.data
        config.LOGS = os.path.join(self.data, "logs")
        config.TOML = os.path.join(self.data, "dnsroute.toml")
        self.defaults = list(config.DEFAULTS)
        self.addCleanup(setattr, config, "DEFAULTS", self.defaults)
        config.ensure_file()

    # --- helpers --------------------------------------------------------------------
    def text(self):
        with open(config.TOML, encoding="utf-8") as f:
            return f.read()

    def write(self, body):
        with open(config.TOML, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)

    def log(self):
        try:
            with open(os.path.join(config.LOGS, "config.log"), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    # --- the three things that can happen to a setting ------------------------------
    def test_a_fresh_file_is_already_in_sync(self):
        self.assertEqual(config.reconcile(), [])
        self.assertEqual(self.text(), config._template())

    def test_an_added_setting_is_written_with_its_comment(self):
        config.DEFAULTS.append(
            ("background", "fresh", True, "a setting this version added"))
        changes = config.reconcile()
        self.assertTrue(any("added background.fresh" in c for c in changes))
        self.assertIn("# a setting this version added", self.text())
        self.assertIn("fresh = true", self.text())
        self.assertTrue(config.load()["background.fresh"])
        # and it lands in its own section, not at the end of the file
        self.assertLess(self.text().index("fresh = true"),
                        self.text().index("[vpn]"))

    def test_a_removed_setting_goes_and_is_named_in_the_log(self):
        body = self.text().replace('scope = "all"',
                                   'scope = "all"\n# a setting that went away\nlegacy = true')
        self.write(body)
        changes = config.reconcile()
        self.assertTrue(any("dropped background.legacy" in c or "dropped route.legacy" in c
                            for c in changes), changes)
        self.assertNotIn("legacy", self.text())
        self.assertNotIn("a setting that went away", self.text())
        self.assertIn("settings: dropped route.legacy", self.log())
        self.assertTrue(os.path.exists(config.TOML + ".previous"))

    def test_a_renamed_setting_keeps_its_value(self):
        body = self.text().replace(
            "# read your browser history and add blocked names before you visit them again\n"
            "learn = true",
            "# old comment\npreflight = false")
        self.write(body)
        config.reconcile()
        text = self.text()
        self.assertIn("learn = false", text)
        self.assertNotIn("preflight", text)
        self.assertFalse(config.load()["background.learn"])

    def test_a_renamed_setting_is_not_overwritten_by_the_default(self):
        # both names present: the new one is what this version reads, so it wins
        body = self.text().replace("learn = true", "learn = false\npreflight = true")
        self.write(body)
        config.reconcile()
        self.assertIn("learn = false", self.text())
        self.assertNotIn("preflight", self.text())

    def test_a_removed_section_goes(self):
        self.write(self.text() + "\n[resolver]\nupstream = \"127.0.0.1:53535\"\n")
        config.reconcile()
        self.assertNotIn("[resolver]", self.text())
        self.assertNotIn("upstream", self.text())

    # --- what must survive ----------------------------------------------------------
    def test_values_comments_and_order_survive(self):
        body = ("# my own note at the top\n" + self.text()
                .replace('scope = "all"', '# mine\nscope = "listed"'))
        self.write(body)
        config.reconcile()
        text = self.text()
        self.assertIn("# my own note at the top", text)
        self.assertIn("# mine", text)
        self.assertIn('scope = "listed"', text)
        self.assertEqual(config.load()["route.scope"], "listed")

    def test_a_broken_file_is_left_alone(self):
        body = self.text().replace('scope = "all"', 'scope = [oops')
        self.write(body)
        self.assertEqual(config.reconcile(), [])
        self.assertEqual(self.text(), body)
        self.assertIn("left alone", self.log())

    def test_running_it_twice_changes_nothing_the_second_time(self):
        config.DEFAULTS.append(("background", "fresh", True, "new"))
        config.reconcile()
        before = self.text()
        self.assertEqual(config.reconcile(), [])
        self.assertEqual(self.text(), before)

    def test_it_leaves_no_temporary_file_behind(self):
        config.DEFAULTS.append(("background", "fresh", True, "new"))
        config.reconcile()
        leftovers = [n for n in os.listdir(self.data) if ".tmp" in n]
        self.assertEqual(leftovers, [])

    def test_a_setting_the_tray_writes_reads_like_one_written_at_install(self):
        # the key was deleted by hand; the tray then sets it. It comes back with its comment,
        # not as a bare line under the heading.
        self.write(self.text().replace(
            "# add newly blocked names to blocked-domains.txt as you browse\nrecord = true\n", ""))
        self.assertTrue(config.set_value("background.record", "off"))
        text = self.text()
        self.assertIn("# add newly blocked names to blocked-domains.txt as you browse\nrecord = false", text)
        self.assertFalse(config.load()["background.record"])

    # --- the settings that were already in the shipped template ---------------------
    def test_the_shipped_template_has_no_stale_names(self):
        names = set("%s.%s" % (s, k) for s, k, _, _ in config.DEFAULTS)
        for old, new in config.RENAMES:
            self.assertNotIn(old, names, "a renamed key is still in DEFAULTS")
            self.assertIn(new, names, "a renamed key has no destination in DEFAULTS")


if __name__ == "__main__":
    unittest.main()
