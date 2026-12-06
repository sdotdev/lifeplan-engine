import datetime as dt
import os
import shutil
import tempfile
import unittest
from helpers import HERE, fake_vault, note
from lp import learning as L
from lp import leakcheck, planner
from lp.cli import main
from lp.model import Vault

TODAY = dt.date(2026, 3, 30)
LEARN = "---\ntype: learning\nlearning: {state}\ncoaching: off\n{extra}---\n\n# Learning (fictional)\n"


def blk(start, end, title, cat, status="done", actual=None, tier="FLEXIBLE", **kv):
    parts = [title, f"tier={tier}", "travel_buffer=0", f"status={status}", "location=Home", f"category={cat}"]
    if actual:
        parts.append(f"actual={actual}")
    parts += [f"{k}={v}" for k, v in kv.items()]
    return f"- {start}-{end} | " + " | ".join(parts)


def days_back(n, end=dt.date(2026, 3, 27)):
    return [end - dt.timedelta(days=i) for i in range(n)]


def mkvault(per_day, n=14, state="on", extra="", front=""):
    """per_day(date) -> list of block lines. Writes n days ending 2026-03-27 and a learning.md."""
    path = fake_vault()
    with open(os.path.join(path, "learning.md"), "w") as f:
        f.write(LEARN.format(state=state, extra=extra))
    for d in days_back(n):
        text = note(*per_day(d), date=d.isoformat())
        if front:
            text = text.replace("type: daily\n", "type: daily\n" + front.format(d=d), 1)
        with open(os.path.join(path, "daily", f"{d}.md"), "w") as f:
            f.write(text)
    return path


def study_over(d):
    return [blk("09:00", "10:00", "Chapter work", "study", actual="09:00-10:25", why="underestimated")]


def run(*argv):
    import contextlib, io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(list(argv))
    return rc, buf.getvalue()


def ids_of(path, kind=None):
    v = Vault(path)
    L.refresh(v, TODAY)
    return {i.key: i for i in L.analyse(v, L.read_ledger(path), TODAY) if kind in (None, i.kind)}


class ConsentTests(unittest.TestCase):
    def test_no_learning_file_means_nothing_recorded(self):
        p = mkvault(study_over)
        os.remove(os.path.join(p, "learning.md"))
        v = Vault(p)
        self.assertEqual(L.refresh(v, TODAY), ([], []))
        self.assertFalse(os.path.exists(os.path.join(p, "learning")))

    def test_ask_is_off_until_yes(self):
        p = mkvault(study_over, state="ask")
        L.refresh(Vault(p), TODAY)
        self.assertFalse(os.path.exists(os.path.join(p, "learning")))
        self.assertIn("ASK", L.explain(Vault(p)))

    def test_on_command_flips_the_switch_and_keeps_comments(self):
        p = mkvault(study_over, state="ask")
        shutil.copy(os.path.join(HERE, "..", "..", "templates", "learning.md"), os.path.join(p, "learning.md"))
        rc, out = run("learn", p, "on")
        self.assertEqual(rc, 0)
        text = open(os.path.join(p, "learning.md")).read()
        self.assertIn("learning: on", text)
        self.assertIn("# on | off | ask", text)
        self.assertTrue(L.Settings(p).active)
        run("learn", p, "signal", "energy", "off")
        self.assertFalse(L.Settings(p).signals["energy"])
        self.assertTrue(L.Settings(p).signals["durations"])

    def test_explain_lists_what_is_never_collected(self):
        text = L.explain(Vault(mkvault(study_over)))
        for w in ("Never recorded", "block titles", "check-in answers", "no app, screen"):
            self.assertIn(w, text)


class LedgerTests(unittest.TestCase):
    def test_ledger_is_minimal_and_readable(self):
        def day(d):
            return [blk("09:00", "10:00", "Secret therapy prep", "study", actual="09:00-10:20", with_="x", note="private thing")]
        p = mkvault(lambda d: [blk("09:00", "10:00", "Secret plan title", "study", actual="09:00-10:20", **{"with": "Dana Example"}, note="private thing")])
        L.refresh(Vault(p), TODAY)
        text = "".join(open(os.path.join(p, "learning", "ledger", f)).read() for f in os.listdir(os.path.join(p, "learning", "ledger")))
        for secret in ("Secret plan title", "Dana", "private thing", "Home"):
            self.assertNotIn(secret, text)
        self.assertIn("cat=study", text)
        self.assertIn("planned=60 | actual=80", text)

    def test_titles_only_when_asked(self):
        p = mkvault(lambda d: [blk("09:00", "10:00", "Chapter work", "study", actual="09:00-10:20")], extra="titles: on\n")
        L.refresh(Vault(p), TODAY)
        text = open(os.path.join(p, "learning", "ledger", "2026-03.md")).read()
        self.assertIn("title=Chapter work", text)

    def test_signal_off_drops_its_fields_and_its_insights(self):
        p = mkvault(study_over, extra="signals:\n  durations: off\n")
        L.refresh(Vault(p), TODAY)
        text = open(os.path.join(p, "learning", "ledger", "2026-03.md")).read()
        self.assertNotIn("planned=", text)
        self.assertNotIn("actual=", text)
        self.assertEqual([k for k in ids_of(p) if k.startswith("overrun")], [])

    def test_excluded_category_never_recorded(self):
        p = mkvault(lambda d: [blk("09:00", "10:00", "A", "therapy"), blk("11:00", "12:00", "B", "study")], extra="exclude_categories: [therapy]\n")
        L.refresh(Vault(p), TODAY)
        text = open(os.path.join(p, "learning", "ledger", "2026-03.md")).read()
        self.assertNotIn("therapy", text)
        self.assertIn("cat=study", text)

    def test_rebuild_is_idempotent_and_sample_days_are_ignored(self):
        p = mkvault(study_over)
        with open(os.path.join(p, "daily", "2026-03-20.md"), "w") as f:
            f.write(note(blk("09:00", "10:00", "Demo", "demo"), date="2026-03-20").replace("type: daily\n", "type: daily\nsample: true\n"))
        v = Vault(p)
        a = L.observe(v, TODAY)
        b = L.observe(v, TODAY)
        self.assertEqual(a, b)
        self.assertNotIn("demo", open(os.path.join(p, "learning", "ledger", "2026-03.md")).read())

    def test_retention_prunes_old_lines_and_forget_deletes(self):
        p = mkvault(study_over, n=14, extra="retention_days: 10\n")
        rows = L.observe(Vault(p), TODAY)
        self.assertTrue(rows and min(r["date"] for r in rows) >= "2026-03-20")
        p2 = mkvault(study_over, n=14, extra="")
        v = Vault(p2)
        L.observe(v, TODAY)
        msg = L.forget(v, signal="reasons")
        self.assertIn("Would remove", msg[0])
        self.assertIn("why=", open(os.path.join(p2, "learning", "ledger", "2026-03.md")).read())      # dry run deleted nothing
        L.forget(v, signal="reasons", yes=True)
        self.assertNotIn("why=", open(os.path.join(p2, "learning", "ledger", "2026-03.md")).read())
        self.assertFalse(L.Settings(p2).signals["reasons"])
        L.forget(v, everything=True, yes=True)
        self.assertFalse(os.path.exists(os.path.join(p2, "learning")))


class OverrunTests(unittest.TestCase):
    def test_needs_enough_samples(self):
        self.assertNotIn("overrun:study", ids_of(mkvault(study_over, n=4)))

    def test_chronic_overrun_is_proposed_not_applied(self):
        p = mkvault(study_over)
        ins = ids_of(p)["overrun:study"]
        self.assertEqual(ins.action, {"type": "pad", "category": "study", "value": 1.4})
        self.assertIn("never touches blocks you already placed", ins.advice)
        self.assertEqual(Vault(p).multiplier("study"), 1.0)          # a proposal changes nothing
        self.assertTrue(os.path.exists(os.path.join(p, "learning", "insights.md")))

    def test_accepting_pads_new_items_and_revoking_undoes_it(self):
        p = mkvault(study_over)
        i = ids_of(p)["overrun:study"]
        rc, out = run("learn", p, "accept", i.id, "--date", str(TODAY))
        self.assertIn("planned x1.4", out)
        v = Vault(p)
        self.assertEqual(v.multiplier("study"), 1.4)
        res = planner.replan(v, dt.date(2026, 3, 31), 8 * 60, {"type": "add", "title": "Read", "duration": 60, "category": "study"})
        got = next(b for b in res.days[dt.date(2026, 3, 31)].blocks if b.title == "Read")
        self.assertEqual(got.duration, 85)
        self.assertIn("padding you approved", got.extra.get("note", ""))
        exact = planner.replan(v, dt.date(2026, 3, 31), 8 * 60, {"type": "add", "title": "Read2", "duration": 60, "category": "study", "exact": True})
        self.assertEqual(next(b for b in exact.days[dt.date(2026, 3, 31)].blocks if b.title == "Read2").duration, 60)
        run("learn", p, "revoke", i.id)
        self.assertEqual(Vault(p).multiplier("study"), 1.0)

    def test_global_off_disables_an_approved_pad(self):
        p = mkvault(study_over)
        run("learn", p, "accept", ids_of(p)["overrun:study"].id, "--date", str(TODAY))
        run("learn", p, "off")
        self.assertEqual(Vault(p).multiplier("study"), 1.0)
        run("learn", p, "on")
        self.assertEqual(Vault(p).multiplier("study"), 1.4)

    def test_dismissed_stays_dismissed(self):
        p = mkvault(study_over)
        i = ids_of(p)["overrun:study"]
        run("learn", p, "dismiss", i.id, "--date", str(TODAY))
        v = Vault(p)
        ins = L.analyse(v, L.read_ledger(p), TODAY)
        self.assertNotIn("overrun:study", [x.key for x in L.pending(v, ins)])
        self.assertNotIn("overrun:study", [x.key for x in L.surface(v, TODAY, mark=False)])

    def test_no_proposal_when_estimates_are_fine(self):
        p = mkvault(lambda d: [blk("09:00", "10:00", "Chapter", "study", actual="09:00-10:03")])
        self.assertNotIn("overrun:study", ids_of(p))

    def test_anchors_are_never_padded_or_proposed(self):
        p = mkvault(lambda d: [blk("09:00", "10:00", "Meeting", "meeting", actual="09:00-10:40", tier="ANCHOR")])
        self.assertEqual([k for k in ids_of(p) if k.startswith("overrun")], [])

    def test_review_notices_a_padding_that_works_or_is_too_big(self):
        p = mkvault(study_over)
        run("learn", p, "accept", ids_of(p)["overrun:study"].id, "--date", "2026-02-01")
        # after approval: blocks planned at 85 finish in 85 -> working
        def good(d):
            return [blk("09:00", "10:25", "Chapter work", "study", actual="09:00-10:27")]
        for d in days_back(14):
            open(os.path.join(p, "daily", f"{d}.md"), "w").write(note(*good(d), date=d.isoformat()))
        self.assertIn("working:overrun:study", ids_of(p))
        def easy(d):
            return [blk("09:00", "10:25", "Chapter work", "study", actual="09:00-09:50")]
        for d in days_back(14):
            open(os.path.join(p, "daily", f"{d}.md"), "w").write(note(*easy(d), date=d.isoformat()))
        r = ids_of(p)["review:overrun:study"]
        self.assertLess(r.action["value"], 1.4)
        run("learn", p, "accept", r.id, "--date", str(TODAY))
        self.assertEqual(Vault(p).multiplier("study"), r.action["value"])


class ReviewFindingTests(unittest.TestCase):
    def test_a_padding_stuck_at_the_cap_is_never_reported_as_working(self):
        p = mkvault(study_over)
        open(os.path.join(p, "learning", "choices.md"), "w").write(
            "---\ntype: learning-choices\n---\n\n- accept 3f2a91 | key=overrun:study | on=2026-02-01 | kind=pad | category=study | value=2\n") if os.makedirs(os.path.join(p, "learning"), exist_ok=True) is None else None
        for d in days_back(14):
            open(os.path.join(p, "daily", f"{d}.md"), "w").write(note(blk("09:00", "11:00", "Chapter work", "study", actual="09:00-12:30"), date=d.isoformat()))
        ins = ids_of(p)
        self.assertNotIn("working:overrun:study", ins)
        self.assertIn("stuck:overrun:study", ins)
        self.assertIn("Padding cannot fix", ins["stuck:overrun:study"].advice)

    def test_best_time_with_a_zero_scoring_runner_up_does_not_crash(self):
        def day(d):
            return [blk("09:00", "10:00", "Deep work", "study", status="skipped"), blk("15:00", "16:00", "Late work", "study", actual="15:00-15:58")]
        ins = ids_of(mkvault(day, n=14))
        self.assertIn("besttime:afternoon", ins)
        self.assertTrue(ins["besttime:afternoon"].score > 0)


class WhyAndTimeTests(unittest.TestCase):
    def test_overrun_drivers_name_the_context(self):
        def day(d):
            return [blk("09:00", "10:00", "Morning study", "study", actual="09:00-09:58"),
                    blk("15:00", "16:00", "Afternoon study", "study", actual="15:00-16:30")]
        ins = ids_of(mkvault(day))
        self.assertTrue(any(k.startswith("driver:time of day=afternoon") for k in ins), list(ins))
        self.assertFalse(any(k.startswith("driver:time of day=morning") for k in ins))

    def test_reason_tags_are_summarised(self):
        ins = ids_of(mkvault(study_over))
        self.assertIn("reason:underestimated", ins)
        self.assertIn("padding multiplier fits", ins["reason:underestimated"].advice)

    def test_best_time_is_learned_from_what_gets_done(self):
        def day(d):
            return [blk("09:00", "10:00", "Deep work", "study", actual="09:00-09:55"),
                    blk("15:00", "16:00", "Late work", "study", status="skipped" if d.day % 2 else "done", actual=None if d.day % 2 else "15:00-16:40")]
        p = mkvault(day, n=20)
        # profile says mornings; make the data say afternoons instead
        def day2(d):
            return [blk("09:00", "10:00", "Deep work", "study", status="skipped" if d.day % 3 else "done", actual=None if d.day % 3 else "09:00-10:30"),
                    blk("15:00", "16:00", "Late work", "study", actual="15:00-15:58")]
        p = mkvault(day2, n=20)
        ins = ids_of(p)
        bt = ins["besttime:afternoon"]
        self.assertEqual(bt.action["window"], "12:00-17:00")
        self.assertIn("study", bt.action["categories"])
        self.assertEqual(Vault(p).profile.energy_windows("high"), [(360, 720)])        # still the profile's guess
        run("learn", p, "accept", bt.id, "--date", str(TODAY))
        v = Vault(p)
        self.assertEqual(v.profile.energy_windows("high"), [(720, 1020)])
        self.assertEqual(v.profile_for(dt.date(2026, 4, 1)).energy_windows("high"), [(720, 1020)])
        self.assertIn("study", v.profile.learned_focus)

    def test_learned_placement_beats_the_default_guess_and_leaves_anchors(self):
        def day2(d):
            return [blk("09:00", "10:00", "Deep work", "study", status="skipped" if d.day % 3 else "done", actual=None if d.day % 3 else "09:00-10:30"),
                    blk("15:00", "16:00", "Late work", "study", actual="15:00-15:58")]
        p = mkvault(day2, n=20)
        date = dt.date(2026, 3, 31)
        ev = {"type": "add", "title": "Read", "duration": 60, "category": "study"}
        before = planner.replan(Vault(p), date, 8 * 60, ev).days[date]
        t0 = next(b.start for b in before.blocks if b.title == "Read")
        run("learn", p, "accept", ids_of(p)["besttime:afternoon"].id, "--date", str(TODAY))
        after = planner.replan(Vault(p), date, 8 * 60, ev).days[date]
        t1 = next(b.start for b in after.blocks if b.title == "Read")
        self.assertLess(t0, 720)
        self.assertGreaterEqual(t1, 720)


class OtherInsightTests(unittest.TestCase):
    def test_skipped_weekday_and_breaks_and_start_drift(self):
        def day(d):
            out = [blk("10:00", "10:45", "Run", "gym", status="skipped" if d.weekday() == 4 else "done", actual=None if d.weekday() == 4 else "10:00-10:45"),
                   blk("12:00", "12:10", "Pause", "break", status="skipped"),
                   blk("14:00", "15:00", "Work block", "work", actual="14:15-15:15")]
            return out
        ins = ids_of(mkvault(day, n=28))
        self.assertIn("skip:gym@Fri", ins)
        self.assertIn("breaks:skipped", ins)
        self.assertTrue(any(k.startswith("startdrift:blocks in the afternoon") for k in ins), list(ins))

    def test_overbooked_weekday(self):
        def day(d):
            if d.weekday() == 1:
                return [blk("08:00", "20:00", "Everything", "work", status="skipped"), blk("20:00", "21:00", "x", "work", status="skipped")]
            return [blk("09:00", "10:00", "Light", "work", actual="09:00-10:00")]
        ins = ids_of(mkvault(day, n=28))
        self.assertIn("overbooked:Tue", ins)
        self.assertEqual(ins["overbooked:Tue"].action, {"type": "light_day", "dow": "Tue"})

    def test_rhythm_and_energy(self):
        def day(d):
            return [blk("09:00", "10:00", "Study", "study", actual="09:00-10:00")]
        p = mkvault(day, n=14, front='woke: "08:10"\nslept: "00:05"\nenergy_rating: {d.day}\n')
        ins = ids_of(p)
        self.assertIn("rhythm:wake", ins)
        self.assertIn("rhythm:sleep", ins)
        self.assertIn("minutes later", ins["rhythm:wake"].text)

    def test_low_actual_coverage_is_called_out(self):
        def day(d):
            return [blk("09:00", "10:00", "A", "study"), blk("11:00", "12:00", "B", "study", actual="11:00-12:30")] if d.day % 4 == 0 else [blk("09:00", "10:00", "A", "study")]
        self.assertIn("quality:actuals", ids_of(mkvault(day, n=28)))

    def test_forecast_warns_but_changes_nothing(self):
        p = mkvault(study_over)
        d = dt.date(2026, 3, 31)
        with open(os.path.join(p, "daily", f"{d}.md"), "w") as f:
            f.write(note(blk("14:00", "15:00", "Chapter", "study", status="planned"),
                         blk("15:10", "16:00", "Dentist", "errand", status="planned", tier="ANCHOR"), date=d.isoformat()))
        before = open(os.path.join(p, "daily", f"{d}.md")).read()
        w = L.forecast(Vault(p), d, 0, TODAY)
        self.assertEqual(len(w), 1)
        self.assertIn("'Chapter'", w[0])
        self.assertIn("Dentist", w[0])
        self.assertIn("nothing was changed", w[0])
        self.assertEqual(open(os.path.join(p, "daily", f"{d}.md")).read(), before)
        run("learn", p, "accept", ids_of(p)["overrun:study"].id, "--date", str(TODAY))
        self.assertEqual(L.forecast(Vault(p), d, 0, TODAY), [])      # once padded the plan already includes the extra time


class SurfaceTests(unittest.TestCase):
    def test_at_most_n_proposals_a_week_and_not_repeated(self):
        def day(d):
            return [blk("09:00", "10:00", "Chapter", "study", actual="09:00-10:25"),
                    blk("12:00", "12:10", "Pause", "break", status="skipped"),
                    blk("14:00", "15:00", "Work block", "work", actual="14:15-15:40")]
        p = mkvault(day, n=28, extra="proposals_per_week: 2\n")
        v = Vault(p)
        first = L.surface(v, TODAY)
        self.assertEqual(len(first), 2)
        self.assertEqual(L.surface(v, TODAY + dt.timedelta(days=1)), [])
        later = L.surface(v, TODAY + dt.timedelta(days=8))
        self.assertTrue(all(i.id not in {x.id for x in first} for i in later))     # not within 14 days


class ToolsTests(unittest.TestCase):
    def test_log_roundtrip_and_lint(self):
        p = mkvault(study_over)
        d = dt.date(2026, 3, 27)
        v = Vault(p)
        L.tag_block(v, d, "Chapter work", why="tired", felt=2)
        L.tag_day(v, d, energy=4, woke="07:40", slept="23:30")
        v = Vault(p)
        day = v.load_day(d)
        self.assertEqual(day.blocks[0].extra["why"], "tired")
        self.assertEqual(day.blocks[0].extra["felt"], "2")
        self.assertEqual(day.front["energy_rating"], 4)
        self.assertEqual(L.lint_learning(v), [])
        with self.assertRaises(ValueError):
            L.tag_block(v, d, "Chapter work", why="nonsense")
        with open(os.path.join(p, "daily", f"{d}.md")) as f:
            text = f.read().replace("felt=2", "felt=9")
        open(os.path.join(p, "daily", f"{d}.md"), "w").write(text)
        self.assertTrue(any(c == "felt" for _, c, _ in L.lint_learning(Vault(p))))

    def test_leak_check_refuses_learning_data_in_the_engine(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "scripts"))
        f = os.path.join(d, "scripts", "month.md")
        open(f, "w").write("---\ntype: ledger\nmonth: 2026-03\n---\n- 2026-03-01 | block | cat=study\n")
        self.assertEqual([x.kind for x in leakcheck.scan(d, files=[f])], ["learning-data"])
        ok = os.path.join(d, "vault-example", "month.md")
        os.makedirs(os.path.dirname(ok))
        shutil.copy(f, ok)
        self.assertEqual(leakcheck.scan(d, files=[ok]), [])

    def test_learning_never_touches_the_hard_invariants_files(self):
        import re
        root = os.path.join(HERE, "..", "..")
        for mod in ("learning.py", "coach.py"):
            src = open(os.path.join(root, "scripts", "lp", mod)).read()
            self.assertNotIn("PROTECTED", src)
            self.assertNotIn("AUTO_MAX_SHIFT", src)


if __name__ == "__main__":
    unittest.main()
