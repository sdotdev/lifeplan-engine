import datetime as dt
import os
import unittest
from helpers import fake_vault, note
from lp import planner
from lp.model import Vault
from lp.util import parse_time

D = dt.date(2026, 3, 11)
LECT = "- 09:00-10:30 | Lecture | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus | category=class"


def vault(*lines):
    return Vault(fake_vault(note(LECT, *lines)))


class PlannerTests(unittest.TestCase):
    def test_find_slot_respects_travel(self):
        v = vault()
        occ = planner.occupancy(v.profile, v.load_day(D).blocks)
        t = planner.find_slot(v.profile, occ, 30, 10 * 60 + 30, 12 * 60, "Gym")
        self.assertEqual(t, 10 * 60 + 45)  # 15 min Campus->Gym after the lecture

    def test_find_slot_none_when_full(self):
        v = vault()
        occ = planner.occupancy(v.profile, v.load_day(D).blocks)
        self.assertIsNone(planner.find_slot(v.profile, occ, 900, 0, 23 * 60))

    def test_never_schedules_past_bedtime(self):
        v = vault()
        r = planner.replan(v, D, "21:30", {"type": "add", "title": "Late", "duration": 120})
        self.assertFalse(r.fits)

    def test_interpret(self):
        self.assertEqual(planner.interpret("my team meeting is running 45 minutes over"),
                         {"type": "extend", "block": "team meeting", "minutes": 45})
        self.assertEqual(planner.interpret("something came up")["type"], "unclear")
        self.assertEqual(planner.interpret("I'm sick")["type"], "sick")
        self.assertEqual(planner.interpret("the seminar got cancelled")["block"], "seminar")
        self.assertEqual(planner.interpret("I need to buy a gift 30 minutes")["duration"], 30)
        self.assertEqual(planner.interpret("I have 90 minutes free", "14:00")["to"], "15:30")

    def test_clarify_for_unknown_block(self):
        r = planner.replan(vault(), D, "10:00", {"type": "extend", "block": "Nonexistent", "minutes": 10})
        self.assertEqual(r.kind, "clarify")

    def test_apply_writes_history_and_log(self):
        path = fake_vault(note(LECT, "- 11:00-12:00 | Homework | tier=FLEXIBLE | travel_buffer=0 | status=planned | location=Campus"))
        v = Vault(path)
        r = planner.replan(v, D, "10:50", {"type": "add", "title": "Call", "duration": 30, "start": "11:00"})
        self.assertTrue(r.auto_apply)
        planner.apply_result(v, r)
        txt = open(os.path.join(path, "daily", "2026-03-11.md")).read()
        self.assertIn("## Changes", txt)
        self.assertTrue(os.path.isdir(os.path.join(path, ".lifeplan", "history")))
        self.assertIn("Homework", txt)

    def test_inbox_item_marked_done_on_apply(self):
        path = fake_vault(note(LECT))
        v = Vault(path)
        r = planner.replan(v, D, "11:00", {"type": "free_time", "from": "11:00", "to": "11:30"})
        planner.apply_result(v, r)
        self.assertIn("- [x] Email landlord", open(os.path.join(path, "inbox.md")).read())

    def test_free_time_nothing_fits(self):
        r = planner.replan(vault(), D, "11:00", {"type": "free_time", "from": "11:00", "to": "11:10"})
        self.assertEqual(r.kind, "nochange")

    def test_auto_apply_limit_is_30(self):
        self.assertEqual(planner.AUTO_MAX_SHIFT, 30)


if __name__ == "__main__":
    unittest.main()
