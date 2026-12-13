"""A name from the list or from a DNS answer ends up inside a powershell -Command string.

So it is a trust boundary, and these are the cases that decide whether it is one. The rule is
the DNS rule: letters, digits and hyphens, labels of at most 63 characters, at least two labels,
nothing else - and a leading '*.' means the same as the bare domain, because the suffix rule
that covers subdomains is added separately.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import dnsroute_lib as L  # noqa: E402


class CleanName(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(L.clean_name("discord.com"), "discord.com")

    def test_case_and_trailing_dot(self):
        self.assertEqual(L.clean_name("Discord.COM."), "discord.com")

    def test_wildcard_means_the_bare_domain(self):
        self.assertEqual(L.clean_name("*.discord.com"), "discord.com")

    def test_hyphens_and_digits(self):
        self.assertEqual(L.clean_name("4cdn.org"), "4cdn.org")
        self.assertEqual(L.clean_name("cdn-1.example.com"), "cdn-1.example.com")

    def test_punycode(self):
        self.assertEqual(L.clean_name("xn--80ak6aa92e.com"), "xn--80ak6aa92e.com")

    def test_label_length(self):
        self.assertIsNotNone(L.clean_name(("a" * 63) + ".com"))
        self.assertIsNone(L.clean_name(("a" * 64) + ".com"))

    def test_long_name(self):
        self.assertIsNone(L.clean_name(("abcdefghij." * 26) + "com"))

    def test_rejects_anything_that_is_not_a_hostname(self):
        for bad in ["a';Start-Process calc;'b",
                    "a b.com",
                    "a_b.com",
                    "-a.com",
                    "a-.com",
                    "a..b",
                    "..",
                    "a.com;rm",
                    "$(calc).com",
                    "a.com\nb.com",
                    "a.com\tb.com",
                    "*.com",
                    "*",
                    "localhost",
                    "127.0.0.1",
                    "",
                    "   ",
                    "a." + ("b" * 300)]:
            with self.subTest(name=bad):
                self.assertIsNone(L.clean_name(bad), bad)


class SkipName(unittest.TestCase):
    """skip_name means "do not route this" - it must also refuse anything unrouteable."""

    def test_routable(self):
        self.assertFalse(L.skip_name("discord.com"))

    def test_wildcard_is_routable(self):
        self.assertFalse(L.skip_name("*.discord.com"))

    def test_local_and_connectivity_checks(self):
        for name in ["printer.local", "localhost", "wpad", "www.msftconnecttest.com",
                     "1.0.0.127.in-addr.arpa", "dns.msftncsi.com"]:
            with self.subTest(name=name):
                self.assertTrue(L.skip_name(name))

    def test_addresses(self):
        self.assertTrue(L.skip_name("192.168.1.1"))

    def test_injection_is_skipped(self):
        for bad in ["a';Start-Process calc;'b", "a.com;rm", "$(calc).com", "a b.com"]:
            with self.subTest(name=bad):
                self.assertTrue(L.skip_name(bad))


if __name__ == "__main__":
    unittest.main()
