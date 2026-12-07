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


class DeadlineTests(unittest.TestCase):
    """Blocks with a hard `due=`: their day is soft, the deadline is not."""
    NOW = parse_time("20:00")

    def _rollover(self, due, day_lines=()):
        v = vault("- 10:00-11:00 | Renew passport | tier=FLEXIBLE | status=planned | due=" + due, *day_lines)
        return v, planner.replan(v, D, self.NOW, {"type": "rollover"})

    def test_carry_over_keeps_due_and_stays_before_it(self):
        v, res = self._rollover("2026-03-13")
        self.assertEqual(len(res.deferred), 1)
        title, d = res.deferred[0]
        self.assertLessEqual(d, dt.date(2026, 3, 13))
        blk = [b for b in res.days[d].blocks if b.title == "Renew passport" and b.status == "planned"][0]
        self.assertEqual(blk.extra["due"], "2026-03-13")

    def test_due_today_cannot_move_and_is_flagged_at_risk(self):
        v, res = self._rollover("2026-03-11")
        self.assertFalse(res.deferred)
        self.assertEqual([i.title for i in res.inbox_add], ["Renew passport"])
        self.assertEqual(res.inbox_add[0].kv["due"], "2026-03-11")
        self.assertTrue(any("AT RISK" in a for a in res.attention))

    def test_no_due_still_carries_freely(self):
        v = vault("- 10:00-11:00 | Water plants | tier=FLEXIBLE | status=planned")
        res = planner.replan(v, D, self.NOW, {"type": "rollover"})
        self.assertEqual(len(res.deferred), 1)
        self.assertFalse([a for a in res.attention if "AT RISK" in a])

    def test_validate_flags_block_after_deadline_and_last_day(self):
        from lp.validate import validate_day
        v = vault("- 10:00-11:00 | Late | tier=FLEXIBLE | status=planned | due=2026-03-10",
                  "- 12:00-13:00 | Last day | tier=FLEXIBLE | status=planned | due=2026-03-11",
                  "- 14:00-15:00 | Bad | tier=FLEXIBLE | status=planned | due=soon")
        codes = {(i.code, i.level) for i in validate_day(v.load_day(D), v.profile_for(D))}
        self.assertIn(("deadline", "warn"), codes)
        self.assertIn(("deadline-today", "warn"), codes)
        self.assertIn(("field", "error"), codes)
