import datetime as dt
import io
import contextlib
import os
import unittest
from helpers import fake_vault
from lp import improve as I
from lp import migrations as M
from lp.cli import main
from lp.model import Vault
from lp.recurrence import parse_commitments

TODAY = dt.date(2026, 4, 1)


def write_day(root, date, *lines):
    os.makedirs(os.path.join(root, "daily"), exist_ok=True)
    with open(os.path.join(root, "daily", f"{date}.md"), "w") as f:
        f.write(f"---\ndate: {date}\ntype: daily\n---\n\n## Blocks\n\n" + "\n".join(lines) + "\n")


TRAIN = "- 10:00-11:30 | Training | tier=FLEXIBLE | travel_buffer=0 | status=planned | category=fitness"
READ = "- 14:00-15:00 | Reading | tier=FLEXIBLE | travel_buffer=0 | status=planned"


def sundays(start, end):
    d = start + dt.timedelta(days=(6 - start.weekday()) % 7)
    while d <= end:
        yield d
        d += dt.timedelta(days=7)


def vault_with(select, other_notes=True, start=dt.date(2026, 1, 1), end=dt.date(2026, 3, 29)):
    root = fake_vault()
    for d in sundays(start, end):
        if select(d):
            write_day(root, d, TRAIN)
        elif other_notes:
            write_day(root, d, READ)
    return root


def lines_of(props):
    return [a for p in props for a in p.after]


def proposals(root, today=TODAY, title="Training"):
    return [p for p in I.detect(root, today) if p.detector == "recurrence" and f"| {title} |" in p.after[1]]


def cli(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(list(argv))
    return rc, buf.getvalue()


class RecurrenceDetectorTests(unittest.TestCase):
    def test_first_and_third_sunday_become_an_nth_rule(self):
        root = vault_with(lambda d: (d.day - 1) // 7 + 1 in (1, 3))
        (p,) = proposals(root)
        line = p.after[1].strip()
        self.assertIn("Sun 10:00-11:30 | Training", line)
        self.assertIn("nth=1,3", line)
        cs, _, errs = parse_commitments(line + "\n")
        self.assertEqual(errs, [])
        dates = [d for d in sundays(dt.date(2026, 1, 1), dt.date(2026, 3, 29)) if cs[0].rule.matches(d)]
        self.assertEqual(dates, [d for d in sundays(dt.date(2026, 1, 1), dt.date(2026, 3, 29)) if (d.day - 1) // 7 + 1 in (1, 3)])

    def test_every_sunday_is_weekly(self):
        root = vault_with(lambda d: True)
        (p,) = proposals(root)
        self.assertIn("Sun 10:00-11:30 | Training", p.after[1])
        self.assertNotIn("nth", p.after[1])

    def test_every_other_sunday_is_every_2w(self):
        first = dt.date(2026, 1, 4)
        root = vault_with(lambda d: ((d - first).days // 7) % 2 == 0)
        (p,) = proposals(root)
        self.assertIn("every=2w", p.after[1])
        self.assertIn("anchor=2026-01-04", p.after[1])

    def test_last_sunday_of_the_month(self):
        root = vault_with(lambda d: (d + dt.timedelta(days=7)).month != d.month)
        (p,) = proposals(root)
        self.assertIn("nth=-1", p.after[1])

    def test_monthly_by_date(self):
        root = fake_vault()
        for m in (1, 2, 3):
            write_day(root, dt.date(2026, m, 15), TRAIN)
        for d in (dt.date(2026, 1, 20), dt.date(2026, 2, 20)):
            write_day(root, d, READ)
        (p,) = proposals(root)
        self.assertIn("monthday=15", p.after[1])

    def test_weekdays_pattern_with_one_skipped_day_becomes_a_rule_with_an_exception(self):
        root = fake_vault()
        d = dt.date(2026, 3, 2)
        for i in range(25):
            day = d + dt.timedelta(days=i)
            if day.weekday() < 5:
                write_day(root, day, TRAIN if day != dt.date(2026, 3, 11) else READ)
        (p,) = proposals(root)
        self.assertIn("Weekdays 10:00-11:30 | Training", p.after[1])
        self.assertIn("except=2026-03-11", p.after[1])

    def test_a_pattern_the_notes_contradict_is_not_proposed(self):
        root = fake_vault()
        for i, d in enumerate(sundays(dt.date(2026, 1, 1), dt.date(2026, 3, 29))):
            write_day(root, d, TRAIN if i in (0, 5, 6) else READ)    # irregular
        self.assertEqual(proposals(root), [])

    def test_fewer_than_three_or_stale_or_already_a_commitment_is_ignored(self):
        root = vault_with(lambda d: d in (dt.date(2026, 1, 4), dt.date(2026, 1, 18)), other_notes=False)
        self.assertEqual(proposals(root), [])
        root = vault_with(lambda d: True)
        self.assertEqual(proposals(root, dt.date(2027, 1, 1)), [])           # stopped long ago
        with open(os.path.join(root, "commitments.md"), "w") as f:
            f.write("# c\n- Sun 10:00-11:30 | Training | tier=FLEXIBLE | category=fitness\n")
        self.assertEqual(proposals(root), [])                                  # the rule already exists

    def test_demo_notes_are_ignored(self):
        root = fake_vault()
        for d in sundays(dt.date(2026, 1, 1), dt.date(2026, 3, 29)):
            write_day(root, d, TRAIN)
            p = os.path.join(root, "daily", f"{d}.md")
            t = open(p).read().replace("type: daily", "type: daily\nsample: true")
            open(p, "w").write(t)
        self.assertEqual(proposals(root), [])

    def test_detect_changes_nothing(self):
        root = vault_with(lambda d: (d.day - 1) // 7 + 1 in (1, 3))
        before = {f: open(os.path.join(dp, f)).read() for dp, _, fs in os.walk(root) for f in fs}
        proposals(root)
        cli("upgrade", root, "--improve", "--today", str(TODAY))
        after = {f: open(os.path.join(dp, f)).read() for dp, _, fs in os.walk(root) for f in fs}
        self.assertEqual(before, after)


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.root = vault_with(lambda d: (d.day - 1) // 7 + 1 in (1, 3))
        M.run(self.root, today=TODAY, out=lambda *_: None)      # stamp the vault

    def test_listing_shows_before_and_after(self):
        rc, out = cli("upgrade", self.root, "--improve", "--today", str(TODAY))
        self.assertEqual(rc, 0)
        self.assertIn("before:", out)
        self.assertIn("after:", out)
        self.assertIn("nth=1,3", out)
        self.assertIn("nothing has been changed", out)

    def test_apply_adds_one_line_and_leaves_notes_alone_and_new_days_use_it(self):
        notes = {f: open(os.path.join(self.root, "daily", f)).read() for f in os.listdir(os.path.join(self.root, "daily"))}
        (p,) = proposals(self.root)
        rc, out = cli("upgrade", self.root, "--improve", "--apply", p.id, "--today", str(TODAY))
        self.assertEqual(rc, 0, out)
        self.assertEqual({f: open(os.path.join(self.root, "daily", f)).read() for f in os.listdir(os.path.join(self.root, "daily"))}, notes)
        v = Vault(self.root)
        self.assertEqual(v.commitment_errors, [])
        self.assertTrue(any(c.title == "Training" for c in v.commitments))
        d = v.generate_day(dt.date(2026, 5, 3))              # the 1st Sunday of May
        self.assertTrue(any(b.title == "Training" for b in d.blocks))
        d = v.generate_day(dt.date(2026, 5, 10))             # the 2nd Sunday
        self.assertFalse(any(b.title == "Training" for b in d.blocks))
        self.assertEqual(proposals(self.root), [])           # nothing left to propose
        self.assertTrue(os.listdir(os.path.join(self.root, ".lifeplan", "backups")))

    def test_rollback_undoes_an_applied_improvement(self):
        before = open(os.path.join(self.root, "commitments.md")).read()
        cli("upgrade", self.root, "--improve", "--apply", "all", "--today", str(TODAY))
        self.assertNotEqual(open(os.path.join(self.root, "commitments.md")).read(), before)
        cli("upgrade", self.root, "--rollback")
        self.assertEqual(open(os.path.join(self.root, "commitments.md")).read(), before)

    def test_unknown_id_changes_nothing(self):
        before = open(os.path.join(self.root, "commitments.md")).read()
        rc, out = cli("upgrade", self.root, "--improve", "--apply", "zzzzzz", "--today", str(TODAY))
        self.assertEqual(rc, 2)
        self.assertEqual(open(os.path.join(self.root, "commitments.md")).read(), before)

    def test_dismissed_proposals_do_not_come_back(self):
        (p,) = proposals(self.root)
        cli("upgrade", self.root, "--improve", "--dismiss", p.id)
        self.assertEqual(proposals(self.root), [])

    def test_a_change_that_makes_things_worse_is_rolled_back(self):
        (p,) = proposals(self.root)
        bad = I.Proposal("recurrence", "bad", "bad", ["x"], ["y"], lambda ctx: ctx.write("commitments.md", "# c\n- Mon 99:00-10:00 | Broken | tier=ANCHOR\n"))
        orig = I.detect
        I.detect = lambda *a, **k: [bad]
        try:
            before = open(os.path.join(self.root, "commitments.md")).read()
            rc, out = cli("upgrade", self.root, "--improve", "--apply", bad.id, "--today", str(TODAY))
        finally:
            I.detect = orig
        self.assertEqual(rc, 1)
        self.assertIn("Rolled back", out)
        self.assertEqual(open(os.path.join(self.root, "commitments.md")).read(), before)

    def test_update_prints_proposals_for_a_vault_upgraded_from_an_older_version(self):
        root = vault_with(lambda d: (d.day - 1) // 7 + 1 in (1, 3))        # unversioned = schema 1
        rc, out = cli("upgrade", root, "--today", str(TODAY))
        self.assertIn("Improvements you can approve", out)
        self.assertIn("nth=1,3", out)
        rc, out = cli("upgrade", root, "--today", str(TODAY))                # already current: not repeated
        self.assertNotIn("Improvements you can approve", out)


class ContainerDetectorTests(unittest.TestCase):
    def school(self, root, d):
        write_day(root, d,
                  "- 09:00-10:00 | Maths | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus | category=class",
                  "- 10:00-11:00 | Physics | tier=ANCHOR | travel_buffer=0 | status=planned | location=Campus | category=class",
                  "- 11:10-12:00 | History | tier=ANCHOR | travel_buffer=0 | status=planned | location=Campus | category=class")

    def test_repeated_run_becomes_one_container_and_validates(self):
        from lp.validate import validate_day
        from lp.model import Day
        root = fake_vault()
        for d in (dt.date(2026, 4, 6), dt.date(2026, 4, 8)):
            self.school(root, d)
        M.run(root, today=TODAY, out=lambda *_: None)
        (p,) = [p for p in I.detect(root, TODAY) if p.detector == "container"]
        rc, out = cli("upgrade", root, "--improve", "--apply", p.id, "--today", str(TODAY))
        self.assertEqual(rc, 0, out)
        for d in (dt.date(2026, 4, 6), dt.date(2026, 4, 8)):
            day = Day.load(os.path.join(root, "daily", f"{d}.md"))
            self.assertEqual(len(day.blocks), 1)
            self.assertEqual([c.title for c in day.blocks[0].children], ["Maths", "Physics", "History"])
            self.assertEqual(day.blocks[0].travel_buffer, 25)
            v = Vault(root)
            self.assertEqual([i for i in validate_day(day, v.profile_for(d, day)) if i.level == "error"], [])
        self.assertEqual([p for p in I.detect(root, TODAY) if p.detector == "container"], [])

    def test_single_day_or_mixed_tiers_or_past_days_are_not_proposed(self):
        root = fake_vault()
        self.school(root, dt.date(2026, 4, 6))
        self.school(root, dt.date(2026, 3, 9))                      # in the past
        self.assertEqual([p for p in I.detect(root, TODAY) if p.detector == "container"], [])


class VersionMapTests(unittest.TestCase):
    def test_every_detector_ships_in_a_known_version_and_is_in_the_changelog(self):
        text = open(os.path.join(M.ROOT, "CHANGELOG.md")).read()
        for name, (ver, desc, fn) in I.DETECTORS.items():
            self.assertLessEqual(ver, M.SCHEMA_VERSION)
            section = text.split(f"## {ver} - ")[1].split("\n## ")[0]
            self.assertIn(f"`{name}`", section, name)
            self.assertTrue(desc)


if __name__ == "__main__":
    unittest.main()
