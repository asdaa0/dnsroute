"""An upgrade must not lose a setting the person chose.

Every case here is one that was lost in the audit of 2026-12-13: the flag files were moved
before they were read, the ini was looked for in a folder it had already left, a value that
arrived under a renamed key landed as a dead key, and the tunnel folder was recorded in a file
that was deleted without being read. Each test builds the old layout and runs the real migrate().
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import config as C  # noqa: E402

PATH_NAMES = ("ROOT", "DATA", "LOGS", "STATE", "TOML", "BLOCKED_FILE", "BIN",
              "LEGACY_INI", "LEGACY_INI_OLD")


class Migration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dnsroute-migrate-")
        self.install = os.path.join(self.tmp, "install")
        self.root = os.path.join(self.install, "bin")      # an install: ROOT is <install>\bin
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(self.root)
        os.makedirs(self.data)
        self.saved = {name: getattr(C, name) for name in PATH_NAMES}
        C.ROOT = self.root
        C.DATA = self.data
        C.LOGS = os.path.join(self.data, "logs")
        C.STATE = os.path.join(self.data, "state")
        C.TOML = os.path.join(self.data, "dnsroute.toml")
        C.BLOCKED_FILE = os.path.join(self.data, "blocked-domains.txt")
        C.BIN = self.root
        C.LEGACY_INI = os.path.join(self.root, "dnsroute.ini")
        C.LEGACY_INI_OLD = os.path.join(self.install, "dnsroute.ini")

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(C, name, value)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, path, text, encoding="utf-8"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding=encoding, newline="\n") as f:
            f.write(text)

    # --- the flag files a 1.2 install left behind -------------------------------------
    def test_a_paused_install_stays_paused(self):
        self.write(os.path.join(self.data, "state", "bypass.off"), "")
        C.migrate()
        self.assertEqual(C.get("route.dns"), "cloudflare")

    def test_vpn_force_becomes_the_show_setting(self):
        self.write(os.path.join(self.data, "state", "vpn-force.on"), "")
        C.migrate()
        self.assertEqual(C.get("vpn.show"), "always")

    def test_listed_only_becomes_the_scope(self):
        self.write(os.path.join(self.data, "state", "listed-only.on"), "")
        C.migrate()
        self.assertEqual(C.get("route.scope"), "listed")

    def test_record_off_is_read(self):
        self.write(os.path.join(self.data, "state", "record.off"), "")
        C.migrate()
        self.assertFalse(C.get("background.record"))

    # --- the 1.3 ini -----------------------------------------------------------------
    def test_ini_beside_the_program_is_imported(self):
        self.write(os.path.join(self.install, "dnsroute.ini"), "[route]\nscope = listed\n")
        C.migrate()
        self.assertEqual(C.get("route.scope"), "listed")
        self.assertFalse(os.path.exists(os.path.join(self.install, "dnsroute.ini")))

    def test_ini_inside_the_program_is_imported(self):
        self.write(os.path.join(self.root, "dnsroute.ini"), "[route]\nscope = listed\n")
        C.migrate()
        self.assertEqual(C.get("route.scope"), "listed")

    def test_ini_preflight_is_renamed_to_learn(self):
        self.write(os.path.join(self.install, "dnsroute.ini"), "[background]\npreflight = 1\n")
        C.migrate()
        self.assertTrue(C.get("background.learn"))
        self.assertFalse(C.get("background.preflight"))   # the dead key is gone, not carried

    def test_ini_with_a_bom_and_a_hash_comment(self):
        text = "[route]\nscope = listed   # mine\n"
        self.write(os.path.join(self.install, "dnsroute.ini"), text, encoding="utf-8-sig")
        C.migrate()
        self.assertEqual(C.get("route.scope"), "listed")

    # --- the tunnel folder ------------------------------------------------------------
    def test_vpn_dir_file_is_read_before_it_is_deleted(self):
        self.write(os.path.join(self.data, "state", "vpn-dir.txt"), "tunnels\n")
        C.migrate()
        self.assertEqual(C.get("vpn.dir"), "tunnels")
        self.assertFalse(os.path.exists(os.path.join(self.data, "state", "vpn-dir.txt")))

    def test_a_tunnel_folder_that_does_not_exist_falls_back_to_vpn(self):
        C.ensure_file()
        C.set_value("vpn.dir", "configs")
        os.makedirs(os.path.join(self.data, "vpn"), exist_ok=True)
        C.migrate()
        self.assertEqual(C.get("vpn.dir"), "vpn")

    def test_a_tunnel_folder_that_does_exist_is_left_alone(self):
        C.ensure_file()
        C.set_value("vpn.dir", "configs")
        os.makedirs(os.path.join(self.data, "configs"), exist_ok=True)
        C.migrate()
        self.assertEqual(C.get("vpn.dir"), "configs")


if __name__ == "__main__":
    unittest.main()
