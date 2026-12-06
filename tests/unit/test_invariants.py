"""Guardrail tests: the hard invariants hold under randomised events (seeded, so reproducible), and the
protected-invariant hash matches. If test_guardrail_lock fails, an invariant was changed: STOP and ask the human."""
import datetime as dt
import random
import unittest
from helpers import fake_vault, note
from lp import guardrails, planner
from lp.model import Vault
from lp.util import fmt_time
from lp.validate import validate_day

D = dt.date(2026, 3, 11)
DAY = note(
    "- 09:00-10:30 | Lecture | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus | category=class",
    "- 11:00-12:00 | Homework | tier=FLEXIBLE | travel_buffer=0 | status=planned | location=Campus | category=study",
    "- 12:15-13:00 | Lunch | tier=FLEXIBLE | travel_buffer=0 | status=planned | location=Campus | category=meal",
    "- 13:00-14:00 | Team meeting | tier=ANCHOR | travel_buffer=0 | status=planned | location=Campus | with=Project team | category=meeting",
    "- 15:00-16:00 | Reading | tier=DROPPABLE | travel_buffer=0 | status=planned | location=Campus | priority=4",
    "- 16:30-17:30 | Gym | tier=DROPPABLE | travel_buffer=15 | status=planned | location=Gym | category=gym",
    "- 19:00-19:45 | Dinner | tier=FLEXIBLE | travel_buffer=10 | status=planned | category=meal",
)


def random_event(rng):
    kind = rng.choice(["extend", "add", "add", "cancel", "free_time", "sick", "rollover", "pause"])
    block = rng.choice(["Lecture", "Homework", "Lunch", "Team meeting", "Reading", "Gym", "Dinner"])
    if kind == "extend":
        return {"type": "extend", "block": block, "minutes": rng.choice([5, 15, 30, 45, 90, 240])}
    if kind == "add":
        ev = {"type": "add", "title": f"Task {rng.randint(1, 99)}", "duration": rng.choice([10, 30, 60, 120, 400]),
              "tier": rng.choice(["FLEXIBLE", "DROPPABLE"]), "location": rng.choice(["", "any", "Campus", "Shop"])}
        if rng.random() < 0.3:
            ev["with"] = "Someone"
        if rng.random() < 0.3:
            ev["start"] = fmt_time(rng.randrange(8 * 60, 22 * 60, 15))
        if rng.random() < 0.3:
            ev["priority"] = rng.randint(1, 5)
        return ev
    if kind == "cancel":
        return {"type": "cancel", "block": block}
    if kind == "free_time":
        a = rng.randrange(8 * 60, 20 * 60, 15)
        return {"type": "free_time", "from": fmt_time(a), "to": fmt_time(a + rng.choice([30, 60, 120]))}
    if kind == "pause":
        return {"type": "pause", "block": block}
    return {"type": kind}


class InvariantTests(unittest.TestCase):
    def check_days(self, v, days, label):
        for date, day in days.items():
            prev = v.load_day(date)
            errs = [i for i in validate_day(day, v.profile_for(date, day), prev) if i.level == "error"]
            self.assertEqual(errs, [], f"{label}: {date} {errs}")

    def test_random_events_never_break_invariants(self):
        rng = random.Random(20260311)
        ran = auto = proposals = 0
        for n in range(250):
            v = Vault(fake_vault(DAY))
            now = fmt_time(rng.randrange(7 * 60, 22 * 60, 5))
            ev = random_event(rng)
            label = f"#{n} {now} {ev}"
            res = planner.replan(v, D, now, ev)
            ran += 1
            if res.kind != "plan":
                continue
            if res.options:
                for o in res.options:
                    self.check_days(v, o.days, label + f" option '{o.label}'")
                    for day in o.days.values():
                        pass
                proposals += 1
                self.assertFalse(res.auto_apply, label)
                continue
            self.check_days(v, res.days, label)
            if res.auto_apply:
                auto += 1
                self.assertEqual((res.dropped, res.deferred, res.inbox_add), ([], [], []), label)
                for _, old, new in res.moved:
                    self.assertLessEqual(abs(new - old), planner.AUTO_MAX_SHIFT, label)
                for day in res.days.values():
                    self.assertFalse([b for b in day.blocks if b.with_ and b.status == "planned" and any(
                        o.title == b.title and o.start != b.start for o in res.before[day.date].blocks)], label)
            else:
                proposals += 1
        self.assertGreater(ran, 200)
        self.assertGreater(auto, 5)
        self.assertGreater(proposals, 5)

    def test_anchors_survive_every_event_type_in_written_files(self):
        rng = random.Random(7)
        for n in range(60):
            path = fake_vault(DAY)
            v = Vault(path)
            ev = random_event(rng)
            res = planner.replan(v, D, fmt_time(rng.randrange(7 * 60, 22 * 60, 5)), ev)
            if res.kind != "plan":
                continue
            planner.apply_result(v, res, 1 if res.options else None)
            after = Vault(path).load_day(D)
            anchors = {(b.title, b.start, b.end, b.location) for b in after.blocks if b.tier == "ANCHOR"}
            for b in Vault(fake_vault(DAY)).load_day(D).blocks:
                if b.tier == "ANCHOR":
                    self.assertIn((b.title, b.start, b.end, b.location), anchors, f"{ev}")

    # --- regressions found by the fuzzer above -----------------------------------------------------
    def replan(self, now, ev):
        v = Vault(fake_vault(DAY))
        return v, planner.replan(v, D, now, ev)

    def test_flexible_overrun_stops_at_next_anchor(self):
        v, r = self.replan("12:50", {"type": "extend", "block": "Lunch", "minutes": 45})
        lunch = [b for b in r.days[D].blocks if b.title == "Lunch"][0]
        self.assertEqual(lunch.eff_end, 13 * 60)
        self.assertTrue(r.attention)

    def test_overrun_cannot_eat_into_sleep(self):
        v, r = self.replan("19:40", {"type": "extend", "block": "Dinner", "minutes": 400})
        dinner = [b for b in r.days[D].blocks if b.title == "Dinner"][0]
        self.assertLessEqual(dinner.eff_end, 23 * 60)

    def test_anchor_overrun_skips_past_block_it_swallowed(self):
        v, r = self.replan("17:50", {"type": "extend", "block": "Team meeting", "minutes": 90})
        if r.options:
            r = type("R", (), {"days": r.options[1].days})
        reading = [b for b in r.days[D].blocks if b.title == "Reading"][0]
        self.assertEqual(reading.status, "skipped")

    def test_extending_a_block_that_has_not_started_makes_it_longer(self):
        v, r = self.replan("11:40", {"type": "extend", "block": "Reading", "minutes": 30})
        reading = [b for b in r.days[D].blocks if b.title == "Reading"][0]
        self.assertEqual(reading.duration, 90)
        self.assertIsNone(reading.actual)

    def test_droppables_do_not_overlap_each_other(self):
        v, r = self.replan("11:40", {"type": "extend", "block": "Reading", "minutes": 240})
        self.check_days(v, r.days, "droppable overlap")

    # --- regressions from code review ----------------------------------------------------------------
    def vault_with(self, blocks, inbox=None, commitments=None):
        import os
        path = fake_vault(note(*blocks))
        if inbox is not None:
            open(os.path.join(path, "inbox.md"), "w").write("# Inbox\n\n" + "\n".join(inbox) + "\n")
        if commitments is not None:
            open(os.path.join(path, "commitments.md"), "w").write(commitments)
        return Vault(path)

    def test_new_item_reserves_its_own_buffer_after(self):
        v = self.vault_with(["- 11:00-12:00 | Wall | tier=ANCHOR | travel_buffer=0 | status=planned"])
        sol = planner.solve_day(v.profile_for(D), v.load_day(D).blocks, 8 * 60,
                                [{"title": "T", "duration": 60, "buffer_after": 30, "location": "", "earliest": 9 * 60 + 45}])
        nb = sol.placed_new[0]
        # 09:45-10:45 + 30 buffer would run into the 11:00 anchor, so it must go after it
        self.assertGreaterEqual(nb.start, 12 * 60)

    def test_after_a_movable_predecessor(self):
        v = self.vault_with(["- 11:00-12:00 | Draft | tier=FLEXIBLE | travel_buffer=0 | status=planned"])
        r = planner.replan(v, D, "09:30", {"type": "add", "title": "Review", "duration": 30, "after": "Draft",
                                           "location": "", "earliest": 10 * 60})
        by = {b.title: b for b in r.days[D].blocks}
        self.assertGreaterEqual(by["Review"].start, by["Draft"].end)

    def test_requested_start_with_after_takes_earliest_slot_after_predecessor(self):
        v = self.vault_with(["- 11:00-12:00 | Draft | tier=FLEXIBLE | travel_buffer=0 | status=planned"])
        r = planner.replan(v, D, "09:30", {"type": "add", "title": "Review", "duration": 30, "after": "Draft",
                                           "location": "", "start": 10 * 60})
        by = {b.title: b for b in r.days[D].blocks}
        self.assertGreaterEqual(by["Review"].start, by["Draft"].end)

    def test_overrun_skip_needs_approval(self):
        v = self.vault_with(["- 09:00-10:00 | Work | tier=FLEXIBLE | travel_buffer=0 | status=planned",
                             "- 10:00-10:30 | Call | tier=FLEXIBLE | travel_buffer=0 | status=planned | with=Pat"])
        r = planner.replan(v, D, "10:15", {"type": "extend", "block": "Work", "minutes": 45})
        self.assertFalse(r.auto_apply)
        self.assertIn("Call", r.dropped)

    def test_scheduler_respects_predecessor_already_planned(self):
        v = self.vault_with(["- 11:00-12:00 | Draft | tier=FLEXIBLE | travel_buffer=0 | status=planned"],
                            inbox=["- [ ] Review | duration=30 | location= | after=Draft"])
        r = planner.schedule_inbox(v, D, 10 * 60)
        by = {b.title: b for d in r.days.values() for b in d.blocks}
        self.assertGreaterEqual(by["Review"].start, 12 * 60)
        self.assertEqual(by["Review"].extra.get("after"), "Draft")

    def test_scheduler_keeps_unplaceable_remainder_in_inbox(self):
        v = self.vault_with([], inbox=["- [ ] Big | duration=105 | location=any | min_chunk=30 | due=2026-03-11 22:00"])
        # leave only 90 minutes before the deadline
        v2 = self.vault_with(["- 12:00-21:00 | Wall | tier=ANCHOR | travel_buffer=0 | status=planned"],
                             inbox=["- [ ] Big | duration=105 | location= | min_chunk=30 | due=2026-03-11 22:30"])
        r = planner.schedule_inbox(v2, D, 12 * 60)
        self.assertNotIn("Big", r.inbox_done)
        self.assertTrue(any("At risk" in a for a in r.attention))

    def test_habit_location_is_consistent(self):
        v = self.vault_with([], commitments="- Wed 09:00-10:00 | Lecture | location=Campus | travel=25\n"
                                            "- Wed any | Reading | duration=60 | window=10:00-12:00 | tier=FLEXIBLE\n")
        day = v.generate_day(D)
        self.assertEqual([i for i in validate_day(day, v.profile_for(D, day)) if i.level == "error"], [])

    def test_guardrail_lock(self):
        self.assertEqual(guardrails.check(), [],
                         "A protected invariant changed. STOP: ask the human. If they approved it, run "
                         "`python3 scripts/guardrails.py --accept` and record it in DECISIONS.md.")


if __name__ == "__main__":
    unittest.main()
