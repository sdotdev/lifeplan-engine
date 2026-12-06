import datetime as dt
import os
import unittest
from helpers import fake_vault, note
from lp import planner
from lp import ics as ICS
from lp.model import Day, Vault
from lp.recurrence import parse_commitments
from lp.validate import validate_children, validate_commitments, validate_day
from lp.wellbeing import chains, Settings, check_day, demanding_minutes

D = dt.date(2026, 3, 11)
SCHOOL = ["- 09:00-15:00 | School | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus | category=class",
          "  - 09:00-10:30 | Maths | category=class",
          "  - 10:30-10:50 | Break | category=break",
          "  - 10:50-12:30 | Physics | category=class",
          "  - 12:30-13:15 | Lunch | category=meal",
          "  - 13:15-15:00 | History | category=class"]


def day(*lines):
    return Day.from_text(note(*lines))


def codes(d):
    return {i.code for i in validate_children(d)}


class ParseTests(unittest.TestCase):
    def test_children_attach_and_roundtrip(self):
        d = day(*SCHOOL)
        self.assertEqual(len(d.blocks), 1)
        self.assertEqual([c.title for c in d.blocks[0].children], ["Maths", "Break", "Physics", "Lunch", "History"])
        self.assertEqual(d.blocks[0].children[0].tier, "ANCHOR")            # inherited
        before = d.text()
        d.set_blocks(d.blocks)
        self.assertEqual(d.text(), before.replace("- 09:00-10:30 | Maths | category=class", "- 09:00-10:30 | Maths | status=planned | category=class")
                         .replace("| Break | category=break", "| Break | status=planned | category=break")
                         .replace("| Physics | category=class", "| Physics | status=planned | category=class")
                         .replace("| Lunch | category=meal", "| Lunch | status=planned | category=meal")
                         .replace("| History | category=class", "| History | status=planned | category=class"))
        d.set_blocks(d.blocks)       # and stable from then on
        self.assertEqual(len(d.blocks[0].children), 5)

    def test_orphan_and_grandchild_lines_are_errors(self):
        d = day("  - 09:00-10:00 | Lost | category=class")
        self.assertTrue(d.parse_errors)
        d = day(SCHOOL[0], SCHOOL[1], "      - 09:00-09:30 | Deeper | category=class")
        self.assertTrue(any("one level" in m for _, m in d.parse_errors))

    def test_plain_notes_unchanged(self):
        d = day("- 09:00-10:00 | A | tier=FLEXIBLE | travel_buffer=0 | status=planned")
        self.assertEqual(d.blocks[0].children, [])


class ValidatorTests(unittest.TestCase):
    def test_valid_school(self):
        self.assertEqual(codes(day(*SCHOOL)), set())

    def test_child_outside_parent(self):
        self.assertIn("child-outside", codes(day(SCHOOL[0], "  - 08:00-09:30 | Early | category=class")))

    def test_children_overlap(self):
        self.assertIn("child-overlap", codes(day(SCHOOL[0], SCHOOL[1], "  - 10:00-11:00 | Clash | category=class")))

    def test_skipped_child_may_overlap(self):
        self.assertEqual(codes(day(SCHOOL[0], SCHOOL[1], "  - 10:00-11:00 | Clash | status=skipped")), set())

    def test_child_cannot_be_stronger_than_parent(self):
        d = day("- 09:00-11:00 | Block | tier=FLEXIBLE | travel_buffer=0 | status=planned",
                "  - 09:00-10:00 | Fixed | tier=ANCHOR")
        self.assertIn("child-tier", codes(d))

    def test_child_cannot_carry_place_or_travel(self):
        d = day(SCHOOL[0], "  - 09:00-10:00 | X | location=Gym", "  - 10:00-11:00 | Y | travel_buffer=10")
        self.assertEqual([i.code for i in validate_children(d)], ["child-field", "child-field"])

    def test_whole_day_validates_including_travel(self):
        d = day(*SCHOOL)
        v = Vault(fake_vault())
        errs = [i for i in validate_day(d, v.profile_for(D, d)) if i.level == "error"]
        self.assertEqual(errs, [])


class PlannerTests(unittest.TestCase):
    def test_moving_the_parent_moves_its_children(self):
        path = fake_vault(note("- 09:00-10:00 | Prep | tier=FLEXIBLE | travel_buffer=0 | status=planned | category=admin",
                               "- 10:00-12:00 | Study block | tier=FLEXIBLE | travel_buffer=0 | status=planned | category=study",
                               "  - 10:00-11:00 | Reading | category=study",
                               "  - 11:00-11:15 | Break | category=break",
                               "  - 11:15-12:00 | Notes | category=study"))
        v = Vault(path)
        r = planner.replan(v, D, "09:30", {"type": "extend", "block": "Prep", "minutes": 30})
        nd = r.days[D]
        study = [b for b in nd.blocks if b.title == "Study block"][0]
        self.assertEqual(study.start, 10 * 60 + 30)
        self.assertEqual([(c.title, c.start) for c in study.children],
                         [("Reading", 630), ("Break", 690), ("Notes", 705)])
        self.assertEqual([i for i in validate_day(nd, v.profile_for(D, nd)) if i.level == "error"], [])

    def test_anchor_parent_is_never_moved(self):
        path = fake_vault(note(*SCHOOL))
        v = Vault(path)
        r = planner.replan(v, D, "08:00", {"type": "add", "title": "Call", "duration": 30, "start": 10 * 60, "location": "Campus"})
        nd = r.days.get(D)
        if nd is not None:
            school = [b for b in nd.blocks if b.title == "School"][0]
            self.assertEqual((school.start, school.end), (540, 900))
        self.assertFalse(r.auto_apply and nd is not None and any(b.title == "Call" and 540 <= b.start < 900 for b in nd.blocks))

    def test_individual_child_status_is_kept_and_skipped_child_frees_nothing_overlapping(self):
        d = day(SCHOOL[0], SCHOOL[1], "  - 10:30-10:50 | Break | status=skipped | category=break")
        d.set_blocks(d.blocks)
        self.assertEqual([c.status for c in d.blocks[0].children], ["planned", "skipped"])


class WellbeingTests(unittest.TestCase):
    def setUp(self):
        self.v = Vault(fake_vault())
        self.s = Settings(self.v.profile)

    def test_a_break_inside_school_is_a_break(self):
        d = day(*SCHOOL)
        runs = chains(d.blocks, self.s)
        self.assertGreaterEqual(len(runs), 2)                 # the Break (and Lunch) split the day
        self.assertTrue(all(b - a <= self.s.max_continuous for a, b, _ in runs))

    def test_school_without_breaks_warns(self):
        d = day(SCHOOL[0], "  - 09:00-15:00 | Marathon | category=class")
        self.assertIn("no-break", {w.code for w in check_day(d, self.v.profile_for(D, d))})

    def test_breaks_do_not_count_as_demanding_time(self):
        d = day(*SCHOOL)
        self.assertEqual(demanding_minutes(d.blocks, self.s), 90 + 100 + 105)

    def test_skipped_class_is_not_demanding(self):
        d = day(SCHOOL[0], SCHOOL[1], "  - 10:30-12:00 | Physics | status=skipped | category=class")
        self.assertEqual(demanding_minutes(d.blocks, self.s), 90 + (9 * 60 + 360 - (12 * 60)))   # Maths + the uncovered rest of the parent


class IcsTests(unittest.TestCase):
    def test_children_become_events(self):
        d = day(*SCHOOL)
        ev = ICS.parse_ics(ICS.build_ics([d]))
        titles = [e["SUMMARY"] for e in ev if not e["SUMMARY"].startswith("Travel")]
        self.assertEqual(titles.count("School"), 1)
        for t in ("Maths", "Break", "Physics", "Lunch", "History"):
            self.assertIn(t, titles)
        maths = [e for e in ev if e["SUMMARY"] == "Maths"][0]
        self.assertIn("inside School", maths["DESCRIPTION"])


class CommitmentTests(unittest.TestCase):
    TEXT = """# c
- Mon-Fri 08:30-15:30 | School | location=Campus | category=class
  - 08:30-09:30 | Maths | category=class
  - 09:30-09:45 | Break | category=break
"""

    def test_parse(self):
        cs, offs, errs = parse_commitments(self.TEXT)
        self.assertEqual(errs, [])
        self.assertEqual([(c[2]) for c in cs[0].children], ["Maths", "Break"])

    def test_errors(self):
        for bad, frag in (("  - 07:00-08:00 | Early\n", "outside"),
                          ("  - 08:30-09:30 | Maths\n  - 09:00-10:00 | Clash\n", "overlaps"),
                          ("  - 09:00-10:00 | X | location=Gym\n", "can only set"),
                          ("  - 09:00-10:00 | X | travel=5\n", "can only set")):
            cs, _, errs = parse_commitments("- Mon 08:30-15:30 | School | location=Campus\n" + bad)
            self.assertTrue(any(frag in m for _, m in errs), (bad, errs))

    def test_orphan_child_is_an_error(self):
        cs, _, errs = parse_commitments("  - 09:00-10:00 | X\n")
        self.assertTrue(errs)

    def test_child_after_a_habit_or_off_line_is_an_error(self):
        _, _, errs = parse_commitments("- Mon any | Gym | duration=60 | window=16:00-20:00\n  - 16:00-17:00 | X\n")
        self.assertTrue(errs)

    def test_generated_day_carries_children_and_lints_clean(self):
        path = fake_vault()
        with open(os.path.join(path, "commitments.md"), "w") as f:
            f.write(self.TEXT)
        v = Vault(path)
        d = v.generate_day(dt.date(2026, 3, 11))
        school = [b for b in d.blocks if b.title == "School"][0]
        self.assertEqual(len(school.children), 2)
        self.assertEqual(school.children[0].tier, "ANCHOR")
        errs = [i for i in validate_commitments(path, dt.date(2026, 3, 9), 30) if i.level == "error"]
        self.assertEqual(errs, [])

    def test_blank_lines_keep_the_parent_but_prose_ends_it(self):
        cs, _, errs = parse_commitments("- Mon 08:30-15:30 | School | location=Campus\n\n  - 08:30-09:30 | Maths\n")
        self.assertEqual(errs, [])
        cs, _, errs = parse_commitments("- Mon 08:30-15:30 | School | location=Campus\nsome prose\n  - 08:30-09:30 | Maths\n")
        self.assertTrue(errs)


if __name__ == "__main__":
    unittest.main()
