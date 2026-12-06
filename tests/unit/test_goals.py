import datetime as dt
import os
import unittest
from helpers import fake_vault, note
from lp import goals as G
from lp import planner
from lp.ics import build_ics, parse_ics
from lp.model import Day, Vault
from lp.validate import validate_day

MON = dt.date(2026, 3, 9)


def vault(goals_text, days=None, commitments=None):
    path = fake_vault()
    open(os.path.join(path, "goals.md"), "w").write(goals_text)
    if commitments is not None:
        open(os.path.join(path, "commitments.md"), "w").write(commitments)
    for date, lines in (days or {}).items():
        open(os.path.join(path, "daily", f"{date}.md"), "w").write(note(*lines, date=date))
    return Vault(path)


BIZ = "- Business | weekly=10h | min_session=90m | max_session=3h | per_day=4h | days=Mon-Sat | window=09:00-18:00 | priority=1\n"


def plan(v, monday=MON, now=0, today=None):
    return G.plan_week(v, monday, now, today=today or monday)


def goal_blocks(res, title="Business"):
    return [(d, b) for d, day in res.days.items() for b in day.blocks if b.extra.get("goal") == title]


def errs(v, day, prev=None):
    return [i for i in validate_day(day, v.profile_for(day.date, day), prev) if i.level == "error"]


class ParseTests(unittest.TestCase):
    def test_parse_goal_and_milestones(self):
        gs, errors = G.parse_goals("# Goals\n" + BIZ + "  - [ ] Launch | due=2026-04-30 | est=30h\n  - [x] Register | est=4h\n")
        self.assertEqual(errors, [])
        g = gs[0]
        self.assertEqual((g.weekly, g.min_session, g.max_session, g.per_day), (600, 90, 180, 240))
        self.assertEqual([m.done for m in g.milestones], [False, True])
        self.assertEqual(g.milestones[0].est, 1800)

    def test_clear_errors(self):
        text = ("- A | weekly=10\n- B | weekly=5h | colour=red\n- C | weekly=5h | min_session=3h | max_session=1h\n"
                "- D | weekly=5h | priority=9\n- E | weekly=5h\n  - [ ] M | due=2026-13-01\n  - [ ] N | est=lots\n"
                "- E | weekly=2h\n  - [ ] orphan placed above?\n")
        _, errors = G.parse_goals(text)
        msgs = " ".join(m for _, m in errors)
        for needle in ("needs a unit", "colour", "min_session <= max_session", "priority", "due", "est", "same title"):
            self.assertIn(needle, msgs)

    def test_todo_and_fenced_lines_are_ignored(self):
        gs, errors = G.parse_goals("- TODO goal | weekly=1h\n```\n- X | weekly=1h\n```\n")
        self.assertEqual((gs, errors), ([], []))

    def test_parse_hm(self):
        self.assertEqual([G.parse_hm(x) for x in ("10h", "90m", "1h30m", "2.5h")], [600, 90, 90, 150])
        with self.assertRaises(G.GoalError):
            G.parse_hm("45")


class PlanTests(unittest.TestCase):
    def test_reserves_target_around_commitments_and_validates(self):
        v = vault(BIZ)
        r = plan(v)
        self.assertFalse(r.auto_apply)
        self.assertEqual(sum(b.duration for _, b in goal_blocks(r)), 600)
        for d, day in r.days.items():
            self.assertEqual(errs(v, day, v.load_day(d)), [], d)        # includes: anchors unmoved
            for b in day.blocks:
                if b.extra.get("goal"):
                    self.assertEqual((b.tier, b.category), ("FLEXIBLE", "goal"))

    def test_respects_session_and_daily_limits_and_window(self):
        v = vault(BIZ)
        for d, b in goal_blocks(plan(v)):
            self.assertTrue(30 <= b.duration <= 180)
            self.assertTrue(9 * 60 <= b.start and b.end <= 18 * 60)
            self.assertNotEqual(d.weekday(), 6)                           # Mon-Sat only
        self.assertLessEqual(len([1 for _, b in goal_blocks(plan(v)) if b.duration < 90]), 1)   # only the last session may be short
        per = {}
        for d, b in goal_blocks(plan(v)):
            per[d] = per.get(d, 0) + b.duration
        self.assertTrue(all(m <= 240 for m in per.values()))

    def test_idempotent_top_up(self):
        v = vault(BIZ)
        planner.apply_result(v, plan(v))
        again = plan(Vault(v.root))
        self.assertEqual(again.kind, "nochange")
        self.assertIn("already reserved", again.summary)

    def test_progress_and_shortfall_carry_forward_capped(self):
        done = {"2026-03-09": ["- 09:00-12:00 | Business | tier=FLEXIBLE | travel_buffer=0 | status=done | category=goal | goal=Business"],
                "2026-03-10": ["- 09:00-11:00 | Business | tier=FLEXIBLE | travel_buffer=0 | status=done | category=goal | goal=Business | actual=09:00-10:00"]}
        v = vault(BIZ.replace("priority=1", "priority=1 | catchup=3h"), done)
        g = v.goals[0]
        self.assertEqual(G.goal_minutes(v, g, MON)[0], 180 + 60)          # actual time counts
        nxt = MON + dt.timedelta(days=7)
        self.assertEqual(G.carry_in(v, g, nxt), 180)                      # 600 - 240 = 360, capped at catchup 3h
        self.assertEqual(G.progress(v, g, nxt)["remaining"], 600 + 180)
        r = plan(v, nxt)
        self.assertEqual(sum(b.duration for _, b in goal_blocks(r)), 600 + 180)

    def test_no_notes_last_week_means_no_carry(self):
        v = vault(BIZ)
        self.assertEqual(G.carry_in(v, v.goals[0], MON + dt.timedelta(days=7)), 0)

    def test_away_days_scale_the_target(self):
        v = vault(BIZ, commitments="- allday | Conference | on=2026-03-09..2026-03-11 | mode=away\n")
        self.assertEqual(G.week_target(v, v.goals[0], MON), 300)          # 3 of 6 days away
        r = plan(v)
        self.assertEqual(sum(b.duration for _, b in goal_blocks(r)), 300)
        self.assertTrue(all(d >= dt.date(2026, 3, 12) for d, _ in goal_blocks(r)))

    def test_shortfall_is_reported_not_hidden(self):
        v = vault("- Business | weekly=40h | min_session=90m | max_session=3h | per_day=3h | days=Mon-Tue | window=09:00-12:00\n")
        r = plan(v)
        self.assertTrue(any("short" in a for a in r.attention))
        self.assertLessEqual(sum(b.duration for _, b in goal_blocks(r)), 360)

    def test_priority_orders_goals_when_time_is_scarce(self):
        v = vault("- Low | weekly=10h | days=Sun | window=09:00-12:20 | priority=5 | per_day=3h\n"
                  "- High | weekly=10h | days=Sun | window=09:00-12:20 | priority=1 | per_day=3h\n")
        r = plan(v)
        self.assertEqual(sum(b.duration for _, b in goal_blocks(r, "High")), 180)
        self.assertEqual(goal_blocks(r, "Low"), [])

    def test_energy_high_prefers_peak_window(self):
        v = vault("- Deep | weekly=3h | min_session=3h | max_session=3h | days=Sun | window=08:00-20:00 | energy=high\n")
        p = os.path.join(v.root, "profile.md")
        text = open(p).read().replace("energy_peak: [morning]", "energy_high: \"14:00-18:00\"")
        open(p, "w").write(text)
        v = Vault(v.root)
        (d, b), = goal_blocks(plan(v), "Deep")
        self.assertGreaterEqual(b.start, 14 * 60)

    def test_does_not_plan_in_the_past(self):
        v = vault(BIZ)
        r = plan(v, MON, 0, today=dt.date(2026, 3, 12))
        self.assertTrue(all(d >= dt.date(2026, 3, 12) for d, _ in goal_blocks(r)))

    def test_paused_goal_is_ignored_and_empty_goals_file(self):
        v = vault(BIZ.replace("priority=1", "priority=1 | status=paused"))
        self.assertEqual(plan(v).kind, "nochange")

    def test_goal_blocks_survive_a_replan_and_are_never_dropped(self):
        v = vault(BIZ)
        planner.apply_result(v, plan(v))
        v = Vault(v.root)
        res = planner.replan(v, MON, "09:00", {"type": "add", "title": "Call", "duration": 60, "location": ""})
        day = (res.days or {}).get(MON) or v.load_day(MON)
        self.assertTrue([b for b in day.blocks if b.extra.get("goal") and b.status == "planned"])
        self.assertNotIn("Business", res.dropped)


class ReportTests(unittest.TestCase):
    def test_report_flags_unrealistic_milestone_and_low_capacity(self):
        v = vault("- Business | weekly=5h | days=Mon | window=09:00-10:00 | per_day=1h | min_session=30m | max_session=1h\n"
                  "  - [ ] Launch | due=2026-04-06 | est=50h\n")
        txt = G.report(v, MON, 2)
        self.assertIn("AT RISK", txt)
        self.assertIn("not enough free time", txt)

    def test_lint(self):
        v = vault("- A | weekly=5h | until=2020-01-01\n  - [ ] Old | due=2020-01-01\n")
        codes = {c for _, c, _ in G.lint_goals(v)}
        self.assertEqual(codes, {"goal-expired", "milestone-overdue"})
        v = vault("- A | weekly=oops\n")
        self.assertIn("goal-syntax", {c for _, c, _ in G.lint_goals(v)})


class CalendarTests(unittest.TestCase):
    def test_goal_blocks_appear_in_the_ics_with_goal_in_description(self):
        v = vault(BIZ)
        r = plan(v)
        planner.apply_result(v, r)
        ev = parse_ics(build_ics([Day.load(f) for f in Vault(v.root).day_files()]))
        biz = [e for e in ev if e["SUMMARY"] == "Business"]
        self.assertTrue(biz)
        self.assertIn("goal=Business", biz[0]["DESCRIPTION"])


if __name__ == "__main__":
    unittest.main()


class TemplateTests(unittest.TestCase):
    def test_template_and_example_parse(self):
        import re
        here = os.path.dirname(os.path.abspath(__file__))
        t = open(os.path.join(here, "..", "..", "templates", "goals.md")).read()
        block = re.search(r"```\n(.*?)```", t, re.S).group(1)
        gs, errors = G.parse_goals(block)
        self.assertEqual((len(gs), errors), (2, []))
        self.assertEqual(G.parse_goals(t)[1], [])                    # the TODO placeholder is ignored
        ex = open(os.path.join(here, "..", "..", "vault-example", "goals.md")).read()
        self.assertEqual(G.parse_goals(ex)[1], [])


class FuzzTests(unittest.TestCase):
    def test_random_goal_configs_always_yield_valid_days(self):
        import random
        rng = random.Random(42)
        for n in range(60):
            mn = rng.choice([30, 45, 60, 90])
            mx = mn + rng.choice([0, 30, 90])
            text = (f"- G{n} | weekly={rng.choice([2, 5, 10, 25])}h | min_session={mn}m | max_session={mx}m | per_day={mx + rng.choice([0, 60])}m | "
                    f"days={rng.choice(['Mon-Fri', 'Mon-Sun', 'Sat-Sun', 'Tue'])} | window={rng.choice(['06:00-23:00', '09:00-12:00', '19:00-22:30'])} | "
                    f"energy={rng.choice(['high', 'low'])} | priority={rng.randint(1, 5)} | location={rng.choice(['any', 'Campus', 'Shop'])}\n")
            v = vault(text + "- Other | weekly=6h | days=Mon-Fri\n")
            r = plan(v)
            for d, day in r.days.items():
                self.assertEqual(errs(v, day, v.load_day(d)), [], (n, d, text))
