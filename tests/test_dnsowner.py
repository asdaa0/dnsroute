"""The three ways scripts/dnsowner.py is asked who owns DNS.

`dnsroute.bat start` reads the `--owner` answer and compares it with "manual", so that shape
is a contract: one word, on one line, nothing to parse. The JSON default is what the other
scripts read, and `--human` is for a person.
"""
import contextlib
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import dnsowner  # noqa: E402

STATE = {"owner": "manual", "source": "windows", "source_where": None, "adapter": "Wi-Fi",
         "ifindex": 16, "addresses": ["9.9.9.9"], "static": ["9.9.9.9"], "dhcp": ["192.168.1.1"],
         "ipv6": [], "tunnels": [], "vpn": None, "root_rule": False, "rules": 28,
         "other_rules": 6, "can_take_over": True}


class Cli(unittest.TestCase):
    def setUp(self):
        # no PowerShell probe, and no state/owner.json written into a live data folder
        self.published = []
        self.addCleanup(setattr, dnsowner, "classify", dnsowner.classify)
        self.addCleanup(setattr, dnsowner, "publish", dnsowner.publish)
        dnsowner.classify = lambda: dict(STATE)
        dnsowner.publish = lambda state=None: self.published.append(state)

    def run_main(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = dnsowner.main(list(argv))
        return code, buf.getvalue()

    def test_owner_is_one_word(self):
        code, out = self.run_main("--owner")
        self.assertEqual(code, 0)
        self.assertEqual(out, "manual\n")

    def test_json_is_the_default(self):
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["owner"], "manual")

    def test_human_is_sentences(self):
        code, out = self.run_main("--human")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("manual on Wi-Fi"))

    def test_every_answer_publishes(self):
        self.run_main("--owner")
        self.run_main()
        self.assertEqual(len(self.published), 2)


if __name__ == "__main__":
    unittest.main()
