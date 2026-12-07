import os
import tempfile
import unittest
from helpers import HERE
from lp import leakcheck


def scan_text(text, deny=()):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "x.md")
    open(p, "w").write(text)
    return leakcheck.scan(d, deny, files=[p])


class LeakTests(unittest.TestCase):
    def test_real_email_flagged(self):
        self.assertEqual(scan_text("mail me at jane.doe@gmail.com")[0].kind, "email")

    def test_example_email_ok(self):
        self.assertEqual(scan_text("you@example.com and noreply@anthropic.com"), [])

    def test_phone_flagged(self):
        self.assertEqual(scan_text("call (415) 867-5309")[0].kind, "phone")
        self.assertEqual(scan_text("call +14158675309")[0].kind, "phone")

    def test_dates_and_times_not_phones(self):
        self.assertEqual(scan_text("2026-03-11 09:00-10:30 and 12:00-12:45, version 1.2.3"), [])

    def test_address_flagged(self):
        self.assertEqual(scan_text("I live at 221 Baker Street")[0].kind, "address")

    def test_denylist_case_insensitive(self):
        f = scan_text("Went to Riverside Gym today", {"riverside gym"})
        self.assertEqual(f[0].kind, "profile-term")

    def test_profile_denylist_ignores_todo(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "profile.md")
        open(p, "w").write("---\nname: TODO\nemail: real@person.org\nemployer: Acme Labs\nwake: \"07:00\"\n---\n")
        terms = leakcheck.denylist_from_profile(p)
        self.assertEqual(terms, {"real@person.org", "Acme Labs"})

    def test_generic_places_ignored_and_comment_after_block_key(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "profile.md")
        open(p, "w").write("---\ntravel_minutes:   # pairs\n  Home~School: 50\n  Home~Riverside Dojo: 10\n---\n")
        self.assertEqual(leakcheck.denylist_from_profile(p), {"Riverside Dojo"})

    def test_engine_repo_is_clean(self):
        root = os.path.abspath(os.path.join(HERE, "..", ".."))
        self.assertEqual(leakcheck.scan(root), [])


if __name__ == "__main__":
    unittest.main()
