import datetime as dt
import os
import unittest
from helpers import fake_vault, note
from lp import coach as C
from lp import learning as L
from lp import stats as S
from lp.cli import main
from lp.model import Vault
from test_learning import blk, run

TODAY = dt.date(2026, 3, 30)        # a Monday
HDR = "---\ntype: learning\nlearning: {l}\ncoaching: {c}\n{extra}---\n"


def vault(days=None, coaching="on", learning="off", extra="", goals=None, inbox=None):
    p = fake_vault()
    open(os.path.join(p, "learning.md"), "w").write(HDR.format(l=learning, c=coaching, extra=extra))
    if goals:
        open(os.path.join(p, "goals.md"), "w").write(goals)
    open(os.path.join(p, "inbox.md"), "w").write(inbox or "# Inbox\n")
    for d, lines in (days or {}).items():
        open(os.path.join(p, "daily", f"{d}.md"), "w").write(note(*lines, date=str(d)))
    return Vault(p)


def slipping(n=4, status="moved", done_after=False, title="Write report"):
    out = {}
    for k in range(n, 0, -1):
        d = TODAY - dt.timedelta(days=k)
        out[d] = [blk("10:00", "11:00", title, "work", status=status)]
    if done_after:
        out[TODAY - dt.timedelta(days=0)] = [blk("10:00", "11:00", title, "work", status="done")]
    return out


class DeferredTests(unittest.TestCase):
    def test_a_task_that_keeps_slipping_is_noticed_with_options(self):
        v = vault(slipping())
        (n,) = [x for x in C.detect(v, TODAY) if x.pattern == "deferred"]
        self.assertIn("'Write report' has slipped on 4 different days", n.text)
        self.assertGreaterEqual(len(n.options), 3)
        self.assertNotIn("should", n.text.lower())                 # observation, not an order

    def test_needs_three_different_days_and_a_done_resets_it(self):
        self.assertEqual([x for x in C.detect(vault(slipping(2)), TODAY) if x.pattern == "deferred"], [])
        self.assertEqual([x for x in C.detect(vault(slipping(4, done_after=True)), TODAY) if x.pattern == "deferred"], [])

    def test_a_near_hard_deadline_raises_it_after_two_slips_and_names_it(self):
        days = {TODAY - dt.timedelta(days=k): [blk("10:00", "11:00", "Write report", "work", status="moved", due="2026-04-01")] for k in (2, 1)}
        (n,) = [x for x in C.detect(vault(days), TODAY) if x.pattern == "deferred"]
        self.assertIn("hard deadline of Wed 01 Apr (in 2 days)", n.text)

    def test_far_deadline_keeps_the_usual_three_slip_bar(self):
        days = {TODAY - dt.timedelta(days=k): [blk("10:00", "11:00", "Write report", "work", status="moved", due="2026-06-01")] for k in (2, 1)}
        self.assertEqual([x for x in C.detect(vault(days), TODAY) if x.pattern == "deferred"], [])

    def test_anchors_meals_and_goal_sessions_are_not_procrastination(self):
        days = {TODAY - dt.timedelta(days=k): [blk("12:00", "12:30", "Lunch", "meal", status="skipped"),
                                              blk("14:00", "15:00", "Class", "class", status="skipped", tier="ANCHOR")] for k in range(1, 5)}
        self.assertEqual(C.detect(vault(days), TODAY), [])

    def test_ladder_gentle_then_concrete_then_decision_then_silence(self):
        v = vault(slipping(10))
        seen = []
        for k in range(5):
            day = TODAY + dt.timedelta(days=8 * k)
            got = [n for n in C.digest(v, day) if n.pattern == "deferred"]
            seen.append(got[0] if got else None)
        self.assertIn("first 10-minute step", seen[0].options[0])
        self.assertIn("split it", seen[1].options[0])
        self.assertIn("stop bringing it up", seen[2].text)
        self.assertEqual(seen[3:], [None, None])                     # three mentions, then it stops

    def test_not_repeated_inside_a_week(self):
        v = vault(slipping())
        self.assertEqual(len(C.digest(v, TODAY)), 1)
        self.assertEqual(C.digest(v, TODAY + dt.timedelta(days=3)), [])

    def test_snooze_and_dismiss(self):
        v = vault(slipping())
        nid = C.detect(v, TODAY)[0].id
        self.assertIn("snoozed", C.snooze(v, nid, 14, TODAY))
        self.assertEqual(C.digest(v, TODAY + dt.timedelta(days=8)), [])
        self.assertEqual(len(C.digest(v, TODAY + dt.timedelta(days=15))), 1)
        self.assertIn("dismissed", C.dismiss(v, nid, TODAY))
        self.assertEqual(C.detect(Vault(v.root), TODAY + dt.timedelta(days=40)), [])

    def test_off_ask_and_pattern_switches(self):
        for state in ("off", "ask"):
            self.assertEqual(C.detect(vault(slipping(), coaching=state), TODAY), [])
        v = vault(slipping(), extra="coach:\n  deferred: off\n")
        self.assertEqual(C.detect(v, TODAY), [])
        v2 = vault(slipping())
        run("coach", v2.root, "pattern", "deferred", "off")
        self.assertEqual(C.detect(Vault(v2.root), TODAY), [])
        run("coach", v2.root, "off")
        self.assertEqual(C.CoachSettings(Vault(v2.root)).state, "off")

    def test_overview_is_a_peek_and_does_not_advance_the_ladder(self):
        v = vault(slipping())
        self.assertEqual(len(C.overview_lines(v, TODAY)), 1)
        self.assertEqual(len(C.overview_lines(v, TODAY)), 1)
        self.assertEqual(len(C.digest(v, TODAY)), 1)                 # first real mention is still level one
        self.assertIn("scripts/lifeplan coach", C.overview_lines(v, TODAY)[0])

    def test_checkin_asks_one_question_about_it(self):
        v = vault(slipping())
        self.assertIn("smallest first step", C.checkin_question(v, TODAY))
        self.assertIsNone(C.checkin_question(vault(slipping(), coaching="off"), TODAY))


class CheckinLimitTests(unittest.TestCase):
    def test_daily_checkin_obeys_the_same_anti_nag_limits(self):
        from lp import checkin
        v = vault(slipping(10))
        qs = []
        for k in range(7):
            q = checkin.write_question(v.root, TODAY + dt.timedelta(days=k))
            qs.append(bool(q and "keeps slipping" in q))
        self.assertEqual(qs, [True] + [False] * 6)                    # once, then nothing for a week
        (key,) = [n.key for n in C.detect(v, TODAY) if n.pattern == "deferred"]
        self.assertEqual(C._ladder(Vault(v.root))[key]["n"], 1)       # and it was counted toward the 3-mention limit


class OtherPatternTests(unittest.TestCase):
    def test_important_things_slip_more_than_easy_ones(self):
        days = {}
        for k in range(1, 15):
            d = TODAY - dt.timedelta(days=k)
            days[d] = [blk("09:00", "10:00", f"Important {k}", "work", status="moved", priority=1),
                       blk("11:00", "11:30", f"Easy {k}", "admin", status="done", priority=5)]
        ns = [n for n in C.detect(vault(days), TODAY) if n.pattern == "avoid_hard"]
        self.assertEqual(len(ns), 1)
        self.assertIn("100%", ns[0].text)

    def test_goal_under_half_two_weeks_in_a_row_and_a_win_when_met(self):
        goals = "- Thesis | weekly=10h | min_session=1h | max_session=3h | days=Mon-Fri | priority=1\n"
        prev, prev2 = TODAY - dt.timedelta(days=7), TODAY - dt.timedelta(days=14)
        days = {prev: [blk("09:00", "11:00", "Thesis", "goal", goal="Thesis")], prev2: [blk("09:00", "11:00", "Thesis", "goal", goal="Thesis")]}
        v = vault(days, goals=goals)
        ns = [n for n in C.detect(v, TODAY) if n.pattern == "goal_drift"]
        self.assertEqual(len(ns), 1)
        self.assertIn("under half", ns[0].text)
        self.assertIn("lower the target", ns[0].options[0])
        met = {prev: [blk("09:00", "13:00", "Thesis", "goal", goal="Thesis"), blk("14:00", "20:00", "Thesis 2", "goal", goal="Thesis")]}
        v2 = vault(met, goals=goals)
        self.assertTrue(any("hit its target" in w for w in C.wins(v2, TODAY)))

    def test_milestone_overdue_and_unreachable(self):
        goals = ("- Launch | weekly=2h | min_session=1h | days=Mon-Fri | priority=1\n"
                 "  - [ ] Old thing | due=2026-03-01 | est=5h\n"
                 "  - [ ] Big thing | due=2026-04-06 | est=40h\n")
        ns = [n for n in C.detect(vault(goals=goals), TODAY) if n.pattern == "milestone"]
        self.assertEqual(len(ns), 2)
        self.assertTrue(any("was due 2026-03-01" in n.text for n in ns))
        self.assertTrue(any("needs 40h" in n.text for n in ns))

    def test_something_due_soon_that_is_on_no_day(self):
        v = vault(inbox="- [ ] Renew passport | duration=30 | due=2026-04-01\n- [ ] Later thing | duration=30 | due=2026-06-01\n")
        ns = [n for n in C.detect(v, TODAY) if n.pattern == "inbox_due"]
        self.assertEqual(len(ns), 1)
        self.assertIn("Renew passport", ns[0].text)

    def test_overplanning(self):
        days = {TODAY - dt.timedelta(days=k): [blk("09:00", "10:00", f"A{k}", "work", status="done"), blk("10:00", "11:00", f"B{k}", "work", status="moved"),
                                              blk("11:00", "12:00", f"C{k}", "work", status="moved")] for k in range(1, 6)}
        self.assertEqual(len([n for n in C.detect(vault(days), TODAY) if n.pattern == "overplanning"]), 1)

    def test_rest_neglect_when_most_days_miss_downtime(self):
        days = {TODAY - dt.timedelta(days=k): [blk("07:30", "22:30", "Packed day", "work")] for k in range(1, 8)}
        ns = [n for n in C.detect(vault(days), TODAY) if n.pattern == "rest"]
        self.assertTrue(any("downtime" in n.text for n in ns), [n.text for n in ns])


class SurfaceTests(unittest.TestCase):
    def test_weekly_review_has_noticing_and_going_well_only_when_on(self):
        v = vault(slipping())
        path, text = S.weekly_review(v.root, dt.date(2026, 3, 23), write=False)
        self.assertIn("What I'm noticing", text)
        self.assertIn("(you decide; nothing changes unless you say so)", text)
        off = vault(slipping(), coaching="off")
        _, t2 = S.weekly_review(off.root, dt.date(2026, 3, 23), write=False)
        self.assertNotIn("noticing", t2)
        self.assertNotIn("Going well", t2)

    def test_cap_per_week_across_patterns(self):
        days = {}
        for t in ("A task", "B task", "C task", "D task", "E task"):
            for d, lines in slipping(4, title=t).items():
                days.setdefault(d, []).extend(lines)
        v = vault({d: [l.replace("10:00-11:00", f"{9 + i}:00-{9 + i}:30") for i, l in enumerate(ls)] for d, ls in days.items()}, extra="coach_per_week: 2\n")
        self.assertEqual(len(C.digest(v, TODAY)), 2)
        self.assertEqual(len(C.digest(v, TODAY + dt.timedelta(days=1))), 0)

    def test_cli_shows_and_never_writes_to_daily_notes(self):
        v = vault(slipping())
        before = {f: open(os.path.join(v.root, "daily", f)).read() for f in os.listdir(os.path.join(v.root, "daily"))}
        rc, out = run("coach", v.root, "--date", str(TODAY))
        self.assertEqual(rc, 0)
        self.assertIn("Write report", out)
        self.assertIn("You could:", out)
        after = {f: open(os.path.join(v.root, "daily", f)).read() for f in os.listdir(os.path.join(v.root, "daily"))}
        self.assertEqual(before, after)

    def test_the_improve_detector_offers_but_never_enables(self):
        from lp import improve as I
        days = {TODAY - dt.timedelta(days=k): [blk("09:00", "10:00", "Study", "study", actual="09:00-10:20")] for k in range(1, 20)}
        v = vault(days, coaching="ask", learning="ask")
        props = [p for p in I.detect(v.root, TODAY) if p.detector == "learning"]
        self.assertEqual(len(props), 2)
        self.assertEqual(L.Settings(v.root).state, "ask")            # detecting changed nothing
        self.assertEqual(C.CoachSettings(Vault(v.root)).state, "ask")


if __name__ == "__main__":
    unittest.main()
