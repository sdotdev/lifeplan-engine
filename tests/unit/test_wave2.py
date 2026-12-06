import datetime as dt
import os
import unittest
from helpers import fake_vault, note
from lp import planner
from lp.model import Day, Vault
from lp.validate import validate_day
from lp.util import parse_time, parse_duration

D = dt.date(2026, 3, 11)       # Wednesday
LECT = "- 09:00-10:30 | Lecture | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus | category=class"


def vault(*lines, inbox=None, profile_extra=None):
    path = fake_vault(note(LECT, *lines) if lines is not None else None)
    if inbox is not None:
        with open(os.path.join(path, "inbox.md"), "w") as f:
            f.write("# Inbox\n\n" + "\n".join(inbox) + "\n")
    if profile_extra:
        p = os.path.join(path, "profile.md")
        t = open(p).read().replace("---\n\n#", profile_extra + "\n---\n\n#", 1)
        open(p, "w").write(t)
    return Vault(path)


def errs(v, day):
    return [i for i in validate_day(day, v.profile_for(day.date, day)) if i.level == "error"]


class Wave2Tests(unittest.TestCase):
    def test_duration_range_parsing(self):
        self.assertEqual(parse_duration("45-90"), (45, 90))
        self.assertEqual(parse_duration(30), (30, 30))
        with self.assertRaises(ValueError):
            parse_duration("90-45")
        with self.assertRaises(ValueError):
            parse_duration("soon")

    def test_duration_range_takes_longest_that_fits_else_shrinks(self):
        v = vault(inbox=["- [ ] Write report | duration=45-120 | location=any"])
        r = planner.schedule_inbox(v, D, parse_time("09:00"))
        self.assertEqual(r.inbox_done, ["Write report"])
        blk = [b for d in r.days.values() for b in d.blocks if b.title == "Write report"][0]
        self.assertEqual(blk.duration, 120)         # plenty of room: take the long version
        # squeeze: only 60 minutes free before the next anchor -> shrinks
        v = vault("- 11:30-23:00 | Everything | tier=ANCHOR | travel_buffer=0 | status=planned | location=Campus",
                  inbox=["- [ ] Write report | duration=45-120 | location=Campus"])
        sol = planner.replan(v, D, "10:30", {"type": "add", "title": "Write report", "duration": 120, "min_duration": 45,
                                              "location": "Campus"})
        got = [b for d in (sol.days or {}).values() for b in d.blocks if b.title == "Write report"]
        self.assertTrue(got and got[0].duration < 120, sol.summary)

    def test_priority_decides_which_droppable_is_cut(self):
        v = vault("- 11:00-12:00 | Low thing | tier=DROPPABLE | travel_buffer=0 | status=planned | priority=5 | location=Campus",
                  "- 13:00-14:00 | Important optional | tier=DROPPABLE | travel_buffer=0 | status=planned | priority=1 | location=Campus",
                  "- 14:00-23:00 | Wall | tier=ANCHOR | travel_buffer=0 | status=planned | location=Campus")
        sol = planner.solve_day(v.profile_for(D), [b.copy() for b in v.load_day(D).blocks], parse_time("10:30"),
                                [{"title": "Big", "duration": 150, "location": "Campus"}])
        self.assertEqual([b.title for b in sol.dropped], ["Low thing"])
        self.assertEqual(sol.failed, [])

    def test_after_dependency_orders_blocks(self):
        v = vault(inbox=["- [ ] Draft | duration=60 | location=any",
                         "- [ ] Review draft | duration=30 | location=any | after=Draft"])
        r = planner.schedule_inbox(v, D, parse_time("10:30"))
        by = {b.title: b for d in r.days.values() for b in d.blocks}
        self.assertGreaterEqual(by["Review draft"].start, by["Draft"].end)

    def test_validator_flags_after_order(self):
        v = vault("- 11:00-12:00 | Draft | tier=FLEXIBLE | travel_buffer=0 | status=planned | location=Campus",
                  "- 12:00-12:30 | Review | tier=FLEXIBLE | travel_buffer=0 | status=planned | after=Draft | location=Campus")
        self.assertEqual(errs(v, v.load_day(D)), [])
        v = vault("- 11:00-12:00 | Review | tier=FLEXIBLE | travel_buffer=0 | status=planned | after=Draft | location=Campus",
                  "- 12:00-12:30 | Draft | tier=FLEXIBLE | travel_buffer=0 | status=planned | location=Campus")
        self.assertIn("after-order", {i.code for i in errs(v, v.load_day(D))})

    def test_energy_prefers_peak_window(self):
        v = vault(inbox=[], profile_extra="energy_high: \"09:00-12:00\"")
        prof = v.profile_for(D)
        sol = planner.solve_day(prof, v.load_day(D).blocks, parse_time("07:00"),
                                [{"title": "Deep work", "duration": 60, "energy": "high", "location": "Campus"}])
        nb = sol.placed_new[0]
        self.assertLessEqual(nb.start, 12 * 60 - 60)
        # high-energy tie-break: when two slots disturb nothing, the peak one wins
        sol2 = planner.solve_day(prof, [], parse_time("07:00"),
                                 [{"title": "Deep work", "duration": 60, "energy": "high", "location": ""}])
        self.assertTrue(9 * 60 <= sol2.placed_new[0].start <= 11 * 60)

    def test_pause_splits_a_running_block(self):
        v = vault("- 11:00-13:00 | Essay | tier=FLEXIBLE | travel_buffer=0 | status=planned | location=Campus")
        r = planner.replan(v, D, "11:45", {"type": "pause", "block": "Essay"})
        blocks = [b for d in r.days.values() for b in d.blocks if b.title.startswith("Essay")]
        done = [b for b in blocks if b.status == "done"][0]
        rest = [b for b in blocks if b.title == "Essay (rest)"][0]
        self.assertEqual(done.eff_end, 11 * 60 + 45)
        self.assertEqual(rest.duration, 75)
        self.assertGreaterEqual(rest.start, 11 * 60 + 45)

    def test_pause_when_not_running_asks(self):
        v = vault("- 11:00-13:00 | Essay | tier=FLEXIBLE | travel_buffer=0 | status=planned | location=Campus")
        self.assertEqual(planner.replan(v, D, "10:00", {"type": "pause", "block": "Essay"}).kind, "clarify")

    def test_schedule_splits_big_item_before_deadline(self):
        v = vault(inbox=["- [ ] Thesis chapter | duration=1800 | location=any | min_chunk=60 | due=2026-03-13"])
        r = planner.schedule_inbox(v, D, parse_time("10:30"))
        parts = [(d, b) for d, day in r.days.items() for b in day.blocks if b.title.startswith("Thesis chapter")]
        self.assertGreaterEqual(len(parts), 2)
        self.assertEqual(sum(b.duration for _, b in parts), 1800)
        self.assertTrue(all(d <= dt.date(2026, 3, 13) for d, _ in parts))
        for d, day in r.days.items():
            self.assertEqual(errs(v, day), [], d)

    def test_schedule_flags_impossible_deadline(self):
        v = vault(inbox=["- [ ] Huge | duration=3000 | location=any | due=2026-03-11"])
        r = planner.schedule_inbox(v, D, parse_time("10:30"))
        self.assertTrue(any("At risk" in a for a in r.attention))
        self.assertEqual(r.inbox_done, [])

    def test_blocked_time_is_respected(self):
        path = fake_vault(note(LECT))
        p = os.path.join(path, "daily", "2026-03-11.md")
        t = open(p).read().replace("type: daily\n", "type: daily\nblocked: 13:00-17:00\n", 1)
        open(p, "w").write(t)
        v = Vault(path)
        prof = v.profile_for(D)
        occ = planner.occupancy(prof, v.load_day(D).blocks)
        t = planner.find_slot(prof, occ, 60, 12 * 60, 20 * 60, "Campus")
        self.assertGreaterEqual(t, 17 * 60)

    def test_day_override_sleep_and_wake(self):
        path = fake_vault(note(LECT))
        p = os.path.join(path, "daily", "2026-03-11.md")
        t = open(p).read().replace("type: daily\n", "type: daily\nwake: \"09:00\"\nsleep: \"22:00\"\n", 1)
        open(p, "w").write(t)
        v = Vault(path)
        prof = v.profile_for(D)
        self.assertEqual((prof.wake, prof.sleep), (540, 1320))

    def test_past_midnight_block(self):
        path = fake_vault(note("- 22:00-25:00 | Night shift | tier=ANCHOR | travel_buffer=0 | status=planned"),
                          )
        v = Vault(path)
        day = v.load_day(D)
        self.assertEqual(day.blocks[0].end, 25 * 60)


if __name__ == "__main__":
    unittest.main()
