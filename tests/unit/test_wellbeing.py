import datetime as dt
import os
import unittest
from helpers import fake_vault, note
from lp import goals as G
from lp import planner, wellbeing as W
from lp.model import Day, Vault
from lp.validate import validate_day

D = dt.date(2026, 3, 11)


def blk(t, title, cat="", tier="FLEXIBLE", extra=""):
    return f"- {t} | {title} | tier={tier} | travel_buffer=0 | status=planned" + (f" | category={cat}" if cat else "") + extra


def vault(*lines, profile_extra="", front=""):
    path = fake_vault(note(*lines).replace("type: daily\n", "type: daily\n" + front, 1))
    if profile_extra:
        p = os.path.join(path, "profile.md")
        text = open(p).read().replace("---\n\n#", profile_extra + "\n---\n\n#", 1)
        open(p, "w").write(text)
    return Vault(path)


def codes(v, day=None):
    day = day or v.load_day(D)
    return [i.code for i in W.check_day(day, v.profile_for(D, day))]


class CheckDayTests(unittest.TestCase):
    def test_long_run_without_break_is_flagged(self):
        v = vault(blk("09:00-10:30", "A", "work"), blk("10:35-12:00", "B", "study"))
        self.assertIn("no-break", codes(v))

    def test_break_between_resets_the_run(self):
        v = vault(blk("09:00-10:30", "A", "work"), blk("10:45-12:15", "B", "study"))
        self.assertNotIn("no-break", codes(v))

    def test_a_meal_counts_as_a_break(self):
        v = vault(blk("09:00-10:30", "A", "work"), blk("10:30-10:45", "Snack", "meal"), blk("10:45-12:15", "B", "study"))
        self.assertNotIn("no-break", codes(v))

    def test_travel_is_not_rest(self):
        v = vault("- 09:00-10:30 | A | tier=FLEXIBLE | travel_buffer=0 | status=planned | category=work | location=Campus",
                  "- 10:50-12:20 | B | tier=FLEXIBLE | travel_buffer=15 | status=planned | category=work | location=Gym")
        self.assertIn("no-break", codes(v))     # 20 min gap, 15 of it travel: only 5 free

    def test_evening_hard_stop(self):
        v = vault(blk("19:30-20:30", "Late", "work"), profile_extra='evening_hard_stop: "20:00"')
        self.assertIn("late-work", codes(v))
        v = vault(blk("19:30-20:30", "Late", "work"), profile_extra='evening_hard_stop: "21:00"')
        self.assertNotIn("late-work", codes(v))

    def test_low_downtime_and_overbooked(self):
        v = vault(blk("07:00-12:00", "A", "work"), blk("12:00-18:00", "B", "study"), blk("18:00-22:55", "C", "work"))
        c = codes(v)
        self.assertIn("low-downtime", c)
        self.assertIn("overbooked", c)
        self.assertIn("heavy-day", c)

    def test_rest_blocks_count_as_downtime(self):
        v = vault(blk("07:00-12:00", "A", "work"), blk("12:15-18:00", "B", "study"), blk("18:00-20:00", "Hobby", "rest"),
                  blk("20:00-22:55", "Plan", "admin", extra=""))
        self.assertNotIn("low-downtime", codes(v))

    def test_crunch_day_switches_it_off(self):
        v = vault(blk("07:00-12:00", "A", "work"), blk("12:00-22:55", "B", "study"), front="crunch: true\n")
        self.assertEqual(codes(v), [])

    def test_wellbeing_off_in_profile(self):
        v = vault(blk("07:00-12:00", "A", "work"), blk("12:00-22:55", "B", "study"), profile_extra="wellbeing: off")
        self.assertEqual(codes(v), [])

    def test_only_warnings_never_errors(self):
        v = vault(blk("07:00-12:00", "A", "work"), blk("12:00-22:55", "B", "study"))
        day = v.load_day(D)
        issues = validate_day(day, v.profile_for(D, day))
        self.assertTrue(any(i.level == "warn" and i.code == "no-break" for i in issues))
        self.assertEqual([i for i in issues if i.level == "error"], [])

    def test_thresholds_are_configurable(self):
        v = vault(blk("09:00-11:30", "A", "work"), profile_extra="max_continuous_minutes: 180")
        self.assertNotIn("no-break", codes(v))


class ProposeTests(unittest.TestCase):
    def test_inserts_breather_into_free_gap_and_resolves_warning(self):
        v = vault(blk("09:00-10:30", "A", "work"), blk("10:30-12:00", "B", "study"), blk("12:00-13:00", "Lunch", "meal"))
        r = W.propose_day(v, D, 0)
        self.assertFalse(r.auto_apply)
        day = r.days[D]
        self.assertTrue([b for b in day.blocks if b.title == "Breather"])
        self.assertNotIn("no-break", [i.code for i in W.check_day(day, v.profile_for(D, day))])
        self.assertEqual([i for i in validate_day(day, v.profile_for(D, day), v.load_day(D)) if i.level == "error"], [])

    def test_slides_flexible_blocks_to_make_room_but_never_anchors(self):
        v = vault(blk("09:00-10:30", "A", "work", "ANCHOR"), blk("10:30-12:00", "B", "study"), blk("12:00-13:00", "Lunch", "meal"))
        r = W.propose_day(v, D, 0)
        day = r.days[D]
        a = [b for b in day.blocks if b.title == "A"][0]
        self.assertEqual((a.start, a.end, a.tier), (9 * 60, 10 * 60 + 30, "ANCHOR"))
        self.assertNotIn("no-break", [i.code for i in W.check_day(day, v.profile_for(D, day))])

    def test_back_to_back_anchors_get_an_honest_note(self):
        v = vault(blk("09:00-10:30", "A", "meeting", "ANCHOR"), blk("10:30-12:00", "B", "meeting", "ANCHOR"))
        r = W.propose_day(v, D, 0)
        self.assertTrue(any("back to back" in a for a in r.attention))
        self.assertTrue(all(b.tier == "ANCHOR" for b in (r.days or {D: v.load_day(D)})[D].blocks if b.category == "meeting"))

    def test_adds_bounded_downtime_in_the_evening(self):
        v = vault(blk("07:30-12:00", "A", "work"), blk("12:15-17:00", "B", "study"), blk("17:15-22:30", "C", "admin"),
                  profile_extra="min_downtime_minutes: 120")
        r = W.propose_day(v, D, 0)
        down = [b for b in r.days[D].blocks if b.title == "Downtime"]
        self.assertEqual(len(down), 1)
        self.assertLessEqual(down[0].duration, 90)
        self.assertGreaterEqual(down[0].start, 19 * 60)

    def test_nothing_to_add_is_a_nochange(self):
        v = vault(blk("09:00-10:00", "A", "work"))
        self.assertEqual(W.propose_day(v, D, 0).kind, "nochange")

    def test_crunch_day_proposes_nothing(self):
        v = vault(blk("07:00-12:00", "A", "work"), blk("12:00-22:55", "B", "study"), front="crunch: true\n")
        self.assertEqual(W.propose_day(v, D, 0).kind, "nochange")


class FuzzTests(unittest.TestCase):
    def test_random_days_get_valid_proposals_with_anchors_untouched(self):
        import random
        rng = random.Random(11)
        cats = ["work", "study", "class", "meeting", "meal", "rest", "admin", ""]
        for n in range(80):
            t, lines = rng.randrange(7 * 60 + 30, 10 * 60, 15), []
            while t < 21 * 60 and len(lines) < 8:
                dur = rng.choice([30, 45, 60, 90, 120])
                if t + dur > 22 * 60:
                    break
                tier = rng.choice(["ANCHOR", "FLEXIBLE", "FLEXIBLE", "DROPPABLE"])
                lines.append(blk(f"{t // 60:02d}:{t % 60:02d}-{(t + dur) // 60:02d}:{(t + dur) % 60:02d}", f"B{len(lines)}", rng.choice(cats), tier))
                t += dur + rng.choice([0, 0, 15, 30])
            v = vault(*lines)
            r = W.propose_day(v, D, 0)
            if r.kind != "plan":
                continue
            day = r.days[D]
            errs = [i for i in validate_day(day, v.profile_for(D, day), v.load_day(D)) if i.level == "error"]
            self.assertEqual(errs, [], (n, lines))
            before = {(b.title, b.start, b.end) for b in v.load_day(D).blocks if b.tier == "ANCHOR"}
            self.assertTrue(before <= {(b.title, b.start, b.end) for b in day.blocks})


class WeekTests(unittest.TestCase):
    def week_vault(self, loads, front_for=None):
        path = fake_vault()
        for n, mins in enumerate(loads):
            d = dt.date(2026, 3, 9) + dt.timedelta(days=n)
            lines = [blk("08:00-%s" % f"{8 + mins // 60:02d}:{mins % 60:02d}", "Work", "work")] if mins else []
            front = (front_for or {}).get(n, "")
            open(os.path.join(path, "daily", f"{d}.md"), "w").write(note(*lines, date=str(d)).replace("type: daily\n", "type: daily\n" + front, 1))
        os.remove(os.path.join(path, "commitments.md"))
        open(os.path.join(path, "commitments.md"), "w").write("# none\n")
        return Vault(path)

    def test_no_light_day_and_heavy_run(self):
        v = self.week_vault([420, 420, 420, 420, 420, 420, 420])
        c = [i.code for i in W.check_week(v, dt.date(2026, 3, 9))]
        self.assertIn("no-light-day", c)
        v = self.week_vault([540, 540, 540, 100, 100, 0, 0])
        self.assertIn("heavy-run", [i.code for i in W.check_week(v, dt.date(2026, 3, 9))])

    def test_a_balanced_week_is_clean(self):
        v = self.week_vault([420, 420, 300, 420, 200, 0, 0])
        self.assertEqual(W.check_week(v, dt.date(2026, 3, 9)), [])

    def test_crunch_days_and_low_energy(self):
        v = self.week_vault([300] * 5 + [0, 0], front_for={0: "crunch: true\n", 1: "crunch: true\n", 2: "crunch: true\n"})
        self.assertIn("crunch-days", [i.code for i in W.check_week(v, dt.date(2026, 3, 9))])
        v = self.week_vault([300] * 5 + [0, 0], front_for={0: "energy_rating: 2\n", 1: "energy_rating: 1\n", 2: "energy_rating: 2\n"})
        self.assertIn("low-energy", [i.code for i in W.check_week(v, dt.date(2026, 3, 9))])

    def test_heavy_week_total(self):
        v = self.week_vault([480] * 7)
        self.assertIn("heavy-week", [i.code for i in W.check_week(v, dt.date(2026, 3, 9))])


class GoalInteractionTests(unittest.TestCase):
    def test_goal_sessions_leave_a_breather_and_skip_heavy_days(self):
        path = fake_vault()
        open(os.path.join(path, "goals.md"), "w").write("- Deep | weekly=6h | min_session=90m | max_session=3h | per_day=6h | days=Sun | window=09:00-18:00\n")
        v = Vault(path)
        r = G.plan_week(v, dt.date(2026, 3, 9), 0, today=dt.date(2026, 3, 9))
        day = r.days[dt.date(2026, 3, 15)]
        sessions = sorted((b for b in day.blocks if b.extra.get("goal")), key=lambda b: b.start)
        self.assertEqual(sum(b.duration for b in sessions), 360)
        for a, b in zip(sessions, sessions[1:]):
            self.assertGreaterEqual(b.start - a.end, 10)
        # a heavy day gets no extra goal time
        d2 = dt.date(2026, 3, 15)
        open(os.path.join(path, "daily", f"{d2}.md"), "w").write(note(blk("07:00-15:00", "Job", "work", "ANCHOR"), date=str(d2)))
        r2 = G.plan_week(Vault(path), dt.date(2026, 3, 9), 0, today=dt.date(2026, 3, 9))
        self.assertTrue(any("short" in a for a in r2.attention))


class UndoAndAgendaTests(unittest.TestCase):
    def test_undo_restores_previous_and_keeps_current_in_history(self):
        import io, contextlib
        from lp.cli import main
        path = fake_vault(note(blk("11:00-12:00", "Homework", "study")))
        v = Vault(path)
        res = planner.replan(v, D, "10:00", {"type": "add", "title": "Call", "duration": 30, "start": "11:00", "location": ""})
        planner.apply_result(v, res)
        changed = open(os.path.join(path, "daily", "2026-03-11.md")).read()
        self.assertIn("Call", changed)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["undo", path, "--date", "2026-03-11"]), 0)
        self.assertNotIn("| Call |", open(os.path.join(path, "daily", "2026-03-11.md")).read())
        hist = os.listdir(os.path.join(path, ".lifeplan", "history"))
        self.assertGreaterEqual(len(hist), 2)

    def test_undo_without_history_says_so(self):
        import io, contextlib
        from lp.cli import main
        path = fake_vault(note(blk("11:00-12:00", "Homework")))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["undo", path, "--date", "2026-03-11"]), 1)

    def test_agenda_prints_blocks(self):
        import io, contextlib
        from lp.cli import main
        path = fake_vault(note(blk("11:00-12:00", "Homework", "study")))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(["agenda", path, "--date", "2026-03-11"])
        self.assertIn("11:00-12:00 [ ] Homework", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
