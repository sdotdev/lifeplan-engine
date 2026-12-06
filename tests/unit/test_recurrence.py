import datetime as dt
import os
import unittest
from helpers import fake_vault
from lp.model import Vault
from lp.recurrence import parse_commitments, RecurrenceError
from lp.validate import validate_commitments

D = dt.date


def vault(commitments, profile_extra=""):
    v = fake_vault()
    with open(os.path.join(v, "commitments.md"), "w") as f:
        f.write(commitments)
    return Vault(v)


def titles(v, date):
    return sorted(c.title for c in v.commitments_on(date))


class RecurrenceTests(unittest.TestCase):
    def test_old_syntax_still_works(self):
        v = vault("- Mon,Wed,Fri 09:00-10:30 | Lecture | tier=ANCHOR | location=Campus\n- Weekends 10:00-11:00 | Brunch\n- Daily 07:00-07:30 | X\n- Weekdays 08:00-08:30 | Y\n")
        self.assertEqual(titles(v, D(2026, 3, 9)), ["Lecture", "X", "Y"])   # Monday
        self.assertEqual(titles(v, D(2026, 3, 14)), ["Brunch", "X"])        # Saturday
        self.assertEqual(v.commitment_errors, [])

    def test_day_ranges(self):
        v = vault("- Mon-Wed 09:00-10:00 | A\n- Fri-Mon 11:00-12:00 | B\n")
        self.assertEqual(titles(v, D(2026, 3, 10)), ["A"])       # Tue
        self.assertEqual(titles(v, D(2026, 3, 14)), ["B"])       # Sat (Fri-Mon wraps)
        self.assertEqual(titles(v, D(2026, 3, 11)), ["A"])       # Wed

    def test_nth_weekday(self):
        v = vault("- Sun 09:00-10:00 | T | nth=1,3\n")
        got = [d for d in (D(2026, 3, n) for n in (1, 8, 15, 22, 29)) if titles(v, d)]
        self.assertEqual(got, [D(2026, 3, 1), D(2026, 3, 15)])

    def test_last_weekday_of_month(self):
        v = vault("- Fri 17:00-18:00 | Review | nth=-1\n")
        self.assertTrue(titles(v, D(2026, 3, 27)))
        self.assertFalse(titles(v, D(2026, 3, 20)))
        self.assertTrue(titles(v, D(2026, 2, 27)))  # Feb 27 2026 is the last Friday

    def test_nth_needs_days(self):
        _, _, errs = parse_commitments("- 09:00-10:00 | T | nth=1 | on=2026-03-01\n")
        self.assertTrue(errs)

    def test_even_odd_weeks(self):
        v = vault("- Tue 18:00-19:00 | Even | weeks=even\n- Tue 18:00-19:00 | Odd | weeks=odd\n")
        for d in (D(2026, 3, 3), D(2026, 3, 10), D(2026, 3, 17)):
            self.assertEqual(len(titles(v, d)), 1)
        self.assertNotEqual(titles(v, D(2026, 3, 3)), titles(v, D(2026, 3, 10)))

    def test_every_two_weeks_from_anchor(self):
        v = vault("- Thu 18:00-19:00 | Bins | every=2w | anchor=2026-03-05\n")
        self.assertTrue(titles(v, D(2026, 3, 5)))
        self.assertFalse(titles(v, D(2026, 3, 12)))
        self.assertTrue(titles(v, D(2026, 3, 19)))
        self.assertFalse(titles(v, D(2026, 3, 6)))

    def test_every_n_days(self):
        v = vault("- 07:00-07:30 | Meds | every=3d | anchor=2026-03-01\n")
        hits = [n for n in range(1, 11) if titles(v, D(2026, 3, n))]
        self.assertEqual(hits, [1, 4, 7, 10])

    def test_every_needs_anchor(self):
        self.assertTrue(parse_commitments("- Mon 09:00-10:00 | T | every=2w\n")[2])

    def test_specific_dates_and_ranges(self):
        v = vault("- 14:00-15:00 | Dentist | on=2026-03-14,2026-04-01..2026-04-03\n")
        self.assertTrue(titles(v, D(2026, 3, 14)))
        self.assertTrue(titles(v, D(2026, 4, 2)))
        self.assertFalse(titles(v, D(2026, 3, 15)))
        self.assertFalse(titles(v, D(2026, 4, 4)))

    def test_from_until(self):
        v = vault("- Mon 09:00-10:00 | Course | from=2026-03-02 | until=2026-03-16\n")
        self.assertFalse(titles(v, D(2026, 2, 23)))
        self.assertTrue(titles(v, D(2026, 3, 9)))
        self.assertTrue(titles(v, D(2026, 3, 16)))
        self.assertFalse(titles(v, D(2026, 3, 23)))

    def test_except_dates_and_ranges(self):
        v = vault("- Mon 09:00-10:00 | C | except=2026-03-09,2026-03-23..2026-03-30\n")
        self.assertFalse(titles(v, D(2026, 3, 9)))
        self.assertTrue(titles(v, D(2026, 3, 16)))
        self.assertFalse(titles(v, D(2026, 3, 23)))
        self.assertFalse(titles(v, D(2026, 3, 30)))

    def test_monthday_and_last(self):
        v = vault("- 09:00-09:30 | Rent | monthday=1,15\n- 17:00-17:30 | Report | monthday=last\n")
        self.assertTrue(titles(v, D(2026, 3, 15)))
        self.assertFalse(titles(v, D(2026, 3, 16)))
        self.assertEqual(titles(v, D(2026, 2, 28)), ["Report"])
        self.assertEqual(titles(v, D(2026, 3, 31)), ["Report"])

    def test_multiple_windows(self):
        v = vault("- Mon 08:00-09:00,18:00-19:00 | Practice | location=Campus\n")
        day = v.generate_day(D(2026, 3, 9))
        self.assertEqual([(b.start, b.end) for b in sorted(day.blocks, key=lambda b: b.start)],
                         [(480, 540), (1080, 1140)])

    def test_unless_replaces(self):
        v = vault("- Sun 08:15-09:45 | Training | nth=1,3\n- Sun 09:00-10:00 | Church | unless=Training\n")
        self.assertEqual(titles(v, D(2026, 3, 1)), ["Training"])
        self.assertEqual(titles(v, D(2026, 3, 8)), ["Church"])

    def test_unless_chain_and_multiple(self):
        v = vault("- Sun 08:00-09:00 | A | on=2026-03-01\n- Sun 08:30-09:30 | B | unless=A\n- Sun 09:00-10:00 | C | unless=A;B\n")
        self.assertEqual(titles(v, D(2026, 3, 1)), ["A"])
        self.assertEqual(titles(v, D(2026, 3, 8)), ["B"])  # C blocked because B applies

    def test_unless_unknown_and_loop_are_errors(self):
        self.assertTrue(vault("- Sun 08:00-09:00 | A | unless=Nope\n").commitment_errors)
        loop = vault("- Sun 08:00-09:00 | A | unless=B\n- Sun 08:30-09:30 | B | unless=A\n")
        self.assertTrue(any("loop" in m for _, m in loop.commitment_errors))

    def test_off_period_all_and_targeted(self):
        v = vault("- Mon 09:00-10:00 | Lecture\n- Mon 11:00-12:00 | Gym\n- off 2026-03-09..2026-03-13 | Reading week | applies=Lecture\n- off 2026-03-16 | Holiday\n")
        self.assertEqual(titles(v, D(2026, 3, 9)), ["Gym"])
        self.assertEqual(titles(v, D(2026, 3, 16)), [])
        self.assertEqual(titles(v, D(2026, 3, 23)), ["Gym", "Lecture"])

    def test_travel_each_way_feeds_profile_and_buffer(self):
        v = vault("- Sun 08:15-09:45 | Training | location=Gymnasium | travel=10\n")
        self.assertEqual(v.profile.travel("Home", "Gymnasium"), 10)
        self.assertEqual(v.generate_day(D(2026, 3, 1)).blocks[0].travel_buffer, 10)

    def test_missing_buffer_is_derived_from_profile(self):
        v = vault("- Mon 09:00-10:00 | Lecture | location=Campus\n")
        self.assertEqual(v.generate_day(D(2026, 3, 9)).blocks[0].travel_buffer, 25)

    def test_habit_is_placed_in_free_time(self):
        v = vault("- Mon 09:00-10:00 | Lecture | location=Campus\n- Mon any | Gym | duration=60 | window=09:30-20:00 | location=Gym | tier=FLEXIBLE\n")
        day = v.generate_day(D(2026, 3, 9))
        gym = next(b for b in day.blocks if b.title == "Gym")
        self.assertGreaterEqual(gym.start, 10 * 60 + 15)   # after lecture + Campus->Gym travel
        self.assertEqual(gym.tier, "FLEXIBLE")

    def test_habit_needs_duration_and_window(self):
        self.assertTrue(parse_commitments("- Mon any | Gym\n")[2])

    def test_syntax_errors_are_reported_not_swallowed(self):
        for bad in ("- Funday 09:00-10:00 | X\n", "- Mon 09:00-08:00 | X\n", "- Mon 09:00-10:00 | X | nth=9\n",
                    "- Mon 09:00-10:00 | X | frm=2026-01-01\n", "- every other Monday | X\n", "- 09:00-10:00 | X\n"):
            self.assertTrue(parse_commitments(bad)[2], bad)

    def test_todo_and_fenced_lines_ignored(self):
        c, o, e = parse_commitments("- Mon 09:00-10:00 | TODO title\n```\n- Mon 09:00-10:00 | Example\n```\n")
        self.assertEqual((c, o, e), ([], [], []))

    def test_lint_flags_overlap_with_hint_and_unless_fixes_it(self):
        bad = vault("- Sun 08:15-09:45 | Training | nth=1,3\n- Sun 09:00-10:00 | Church\n")
        issues = validate_commitments(bad.root, D(2026, 3, 1), 60)
        self.assertTrue(any(i.code == "commitments-overlap" and "unless=" in i.msg for i in issues))
        good = vault("- Sun 08:15-09:45 | Training | nth=1,3\n- Sun 09:00-10:00 | Church | unless=Training\n")
        self.assertEqual([i for i in validate_commitments(good.root, D(2026, 3, 1), 60) if i.level == "error"], [])

    def test_lint_warns_when_a_rule_never_applies(self):
        v = vault("- Sun 09:00-10:00 | Odd | nth=5 | until=2026-03-01\n")
        issues = validate_commitments(v.root, D(2026, 3, 2), 60)
        self.assertTrue(any(i.code == "commitment-never" for i in issues))

    def test_lint_flags_hours_outside_waking(self):
        v = vault("- Mon 05:00-06:00 | Early\n")
        self.assertTrue(any(i.code == "commitments-outside-waking" for i in validate_commitments(v.root, D(2026, 3, 1), 14)))


if __name__ == "__main__":
    unittest.main()


class ComplexityTests(unittest.TestCase):
    def gen(self, text, date):
        v = vault(text)
        return v, v.generate_day(date)

    def test_multi_day_allday_event_and_away_suppresses_habits(self):
        v, d = self.gen("- allday | Conference | on=2026-03-10..2026-03-12 | mode=away\n"
                        "- Daily any | Gym | duration=60 | window=17:00-20:00 | tier=FLEXIBLE\n", D(2026, 3, 11))
        self.assertEqual([t for t, _ in d.all_day()], ["Conference"])
        self.assertFalse([b for b in d.blocks if b.title == "Gym"])
        d2 = v.generate_day(D(2026, 3, 13))
        self.assertTrue([b for b in d2.blocks if b.title == "Gym"])
        self.assertEqual(d2.all_day(), [])

    def test_prep_block_before_commitment(self):
        v, d = self.gen("- Wed 14:00-15:00 | Exam | location=Campus | travel=20 | prep=30\n", D(2026, 3, 11))
        prep = [b for b in d.blocks if b.title == "Prep: Exam"][0]
        self.assertEqual((prep.start, prep.end), (13 * 60 + 30, 14 * 60))
        self.assertEqual(sorted(x.title for x in d.blocks), ["Exam", "Prep: Exam"])

    def test_return_buffer_and_buffer_after_carry_into_block(self):
        v, d = self.gen("- Wed 17:00-18:00 | Training | location=Campus | travel=25 | return_buffer=40 | buffer_after=10\n", D(2026, 3, 11))
        b = d.blocks[0]
        self.assertEqual((b.return_buffer, b.buffer_after), (40, 10))

    def test_overnight_window(self):
        v, d = self.gen("- Wed 22:00-25:00 | Night shift | tier=ANCHOR\n", D(2026, 3, 11))
        self.assertEqual(d.blocks[0].end, 25 * 60)
        nxt = v.profile_for(D(2026, 3, 12))
        self.assertTrue(any(s == 0 and e == 60 for s, e, _ in nxt.extra_busy), nxt.extra_busy)

    def test_generated_days_validate_with_return_trip(self):
        v = vault("- Sun 08:15-09:45 | Training | nth=1,3 | location=Gym | travel=10 | return_buffer=15\n"
                  "- Sun 09:00-10:00 | Church | unless=Training | location=Campus | travel=15\n")
        self.assertEqual([i for i in validate_commitments(v.root, D(2026, 3, 1), 60) if i.level == "error"], [])

    def test_unknown_key_is_a_clear_error(self):
        v = vault("- Wed 14:00-15:00 | Exam | locaton=Campus\n")
        self.assertTrue(any("locaton" in m for _, m in v.commitment_errors))

    def test_timezone_key_is_refused_with_explanation(self):
        v = vault("- Wed 14:00-15:00 | Call | tz=Europe/Paris\n")
        self.assertTrue(any("timezones are not supported" in m for _, m in v.commitment_errors))

    def test_template_examples_all_parse(self):
        import re
        here = os.path.dirname(os.path.abspath(__file__))
        t = open(os.path.join(here, "..", "..", "templates", "commitments.md")).read()
        block = re.search(r"```\n(.*?)```", t, re.S).group(1)
        c, o, errs = parse_commitments("\n".join(l for l in block.splitlines() if l.startswith("- ")))
        self.assertEqual(errs, [])
        self.assertGreaterEqual(len(c), 12)
