import unittest
from helpers import fake_vault, note
from lp.model import Day, Vault
from lp.planner import find_slot, occupancy
from lp.validate import validate_day


def check(text):
    v = Vault(fake_vault())
    return validate_day(Day.from_text(text), v.profile_for("2026-03-11"))


def codes(issues):
    return {i.code for i in issues if i.level == "error"}


def blk(t, title, loc=None, tb=0, tier="FLEXIBLE", extra=""):
    return f"- {t} | {title} | tier={tier} | travel_buffer={tb} | status=planned" + (f" | location={loc}" if loc else "") + extra


class ReturnTravelTests(unittest.TestCase):
    def test_trip_home_after_last_block_must_fit(self):
        # Campus -> Home is 25 min; ends 22:50 with bedtime 23:00: cannot get home
        t = note(blk("21:00-22:50", "Training", "Campus", 25, "ANCHOR"))
        self.assertIn("return-home", codes(check(t)))

    def test_trip_home_fits(self):
        t = note(blk("19:00-20:30", "Training", "Campus", 25, "ANCHOR"))
        self.assertNotIn("return-home", codes(check(t)))

    def test_home_block_after_away_block_needs_gap(self):
        t = note(blk("17:00-18:00", "Training", "Campus", 25, "ANCHOR"),
                 blk("18:10-19:00", "Dinner"))
        self.assertIn("travel-gap", codes(check(t)))
        self.assertIn("travel-missing", codes(check(t)))

    def test_home_block_after_away_block_ok(self):
        t = note(blk("17:00-18:00", "Training", "Campus", 25, "ANCHOR"),
                 blk("18:30-19:00", "Dinner", None, 25))
        self.assertEqual(codes(check(t)), set())

    def test_return_buffer_is_respected(self):
        t = note(blk("17:00-18:00", "Training", "Campus", 25, "ANCHOR", " | return_buffer=40"),
                 blk("18:30-19:00", "Dinner", None, 25))
        self.assertIn("travel-gap", codes(check(t)))

    def test_buffer_after_counts(self):
        t = note(blk("17:00-18:00", "Call", None, 0, "FLEXIBLE", " | buffer_after=15"),
                 blk("18:05-18:30", "Email"))
        self.assertIn("buffer-after", codes(check(t)))

    def test_any_location_follows_you(self):
        t = note(blk("09:00-10:30", "Lecture", "Campus", 25, "ANCHOR"),
                 blk("10:30-11:00", "Call bank", "any"),
                 blk("11:00-12:00", "Homework", "Campus"))
        self.assertEqual(codes(check(t)), set())

    def test_find_slot_leaves_room_to_get_home(self):
        v = Vault(fake_vault())
        prof = v.profile_for("2026-03-11")
        day = Day.from_text(note(blk("21:00-21:30", "Gym session", "Gym", 10, "ANCHOR")))
        occ = occupancy(prof, day.blocks)
        self.assertIsNone(find_slot(prof, occ, 75, 21 * 60 + 30, 23 * 60, "Campus"))

    def test_find_slot_respects_trip_out(self):
        v = Vault(fake_vault())
        prof = v.profile_for("2026-03-11")
        day = Day.from_text(note(blk("17:00-18:00", "Training", "Campus", 25, "ANCHOR")))
        occ = occupancy(prof, day.blocks)
        self.assertEqual(find_slot(prof, occ, 30, 18 * 60, 22 * 60, ""), 18 * 60 + 25)


if __name__ == "__main__":
    unittest.main()
