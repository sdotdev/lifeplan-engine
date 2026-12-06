import unittest
from helpers import fake_vault, note
from lp.model import Day, Vault
from lp.validate import validate_day


def check(text, prev=None):
    v = Vault(fake_vault())
    return validate_day(Day.from_text(text), v.profile, Day.from_text(prev) if prev else None)


def codes(issues):
    return {i.code for i in issues if i.level == "error"}


GOOD = note("- 09:00-10:30 | Lecture | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus",
            "- 11:00-12:00 | Homework | tier=FLEXIBLE | travel_buffer=0 | status=planned | location=Campus")


class ValidateTests(unittest.TestCase):
    def test_good_note_passes(self):
        self.assertEqual(codes(check(GOOD)), set())

    def test_overlap(self):
        t = note("- 09:00-10:00 | A | tier=FLEXIBLE | travel_buffer=0 | status=planned",
                 "- 09:30-10:30 | B | tier=FLEXIBLE | travel_buffer=0 | status=planned")
        self.assertIn("overlap", codes(check(t)))

    def test_skipped_blocks_do_not_overlap(self):
        t = note("- 09:00-10:00 | A | tier=FLEXIBLE | travel_buffer=0 | status=skipped",
                 "- 09:30-10:30 | B | tier=FLEXIBLE | travel_buffer=0 | status=planned")
        self.assertEqual(codes(check(t)), set())

    def test_sleep_and_waking_hours(self):
        t = note("- 22:30-23:30 | Late | tier=FLEXIBLE | travel_buffer=0 | status=planned",
                 "- 06:00-06:30 | Early | tier=FLEXIBLE | travel_buffer=0 | status=planned")
        self.assertEqual(sum(1 for i in check(t) if i.code == "outside-waking"), 2)

    def test_invalid_tier_and_status(self):
        t = note("- 09:00-10:00 | A | tier=URGENT | travel_buffer=0 | status=maybe")
        self.assertTrue({"tier", "status"} <= codes(check(t)))

    def test_end_before_start(self):
        t = note("- 10:00-09:00 | A | tier=FLEXIBLE | travel_buffer=0 | status=planned")
        self.assertIn("time", codes(check(t)))

    def test_missing_travel_buffer(self):
        t = note("- 09:00-10:00 | A | tier=FLEXIBLE | travel_buffer=0 | status=planned | location=Campus")
        self.assertIn("travel-missing", codes(check(t)))

    def test_travel_gap_too_small(self):
        t = note("- 09:00-10:00 | A | tier=FLEXIBLE | travel_buffer=0 | status=planned | location=Campus".replace("buffer=0", "buffer=25"),
                 "- 10:05-11:00 | B | tier=FLEXIBLE | travel_buffer=15 | status=planned | location=Gym")
        self.assertIn("travel-gap", codes(check(t)))

    def test_anchor_moved_detected(self):
        prev = note("- 09:00-10:30 | Lecture | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus")
        cur = note("- 09:30-11:00 | Lecture | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus")
        self.assertIn("anchor-moved", codes(check(cur, prev)))

    def test_anchor_removed_detected(self):
        prev = note("- 09:00-10:30 | Lecture | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus")
        cur = note("- 11:00-11:30 | X | tier=FLEXIBLE | travel_buffer=0 | status=planned")
        self.assertIn("anchor-moved", codes(check(cur, prev)))

    def test_anchor_unmoved_ok_and_flexible_may_move(self):
        prev = GOOD
        cur = GOOD.replace("11:00-12:00", "11:30-12:30")
        self.assertEqual(codes(check(cur, prev)), set())

    def test_overrun_counts_via_actual(self):
        t = note("- 09:00-10:00 | A | tier=ANCHOR | travel_buffer=0 | status=planned | actual=09:00-10:30",
                 "- 10:15-11:00 | B | tier=FLEXIBLE | travel_buffer=0 | status=planned")
        self.assertIn("overlap", codes(check(t)))

    def test_unparseable_line(self):
        t = note("- 09:00-10:00 A without pipes")
        self.assertIn("parse", codes(check(t)))

    def test_todo_profile_warns_not_errors(self):
        import os
        v = fake_vault()
        open(os.path.join(v, "profile.md"), "w").write("---\ntype: profile\nwake: TODO\nsleep: TODO\n---\n")
        issues = validate_day(Day.from_text(GOOD), Vault(v).profile)
        self.assertTrue(any(i.code == "profile-todo" for i in issues))
        self.assertEqual(codes(issues), set())


if __name__ == "__main__":
    unittest.main()
