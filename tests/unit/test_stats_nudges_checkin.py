import datetime as dt
import os
import unittest
from helpers import fake_vault, note
from lp import checkin, nudges, stats
from lp.model import Vault
from lp.util import parse_time


def done(title, planned, actual, cat="study"):
    return f"- {planned} | {title} | tier=FLEXIBLE | travel_buffer=0 | status=done | category={cat} | actual={actual}"


class StatsTests(unittest.TestCase):
    def vault(self):
        v = fake_vault()
        d = os.path.join(v, "daily")
        os.makedirs(d, exist_ok=True)
        for i, (p, a) in enumerate([("09:00-10:00", "09:00-10:30"), ("11:00-12:00", "11:00-12:30"), ("14:00-15:00", "14:00-15:30")]):
            day = f"2026-03-0{i + 1}"
            open(os.path.join(d, day + ".md"), "w").write(note(done("Study", p, a), date=day))
        return v

    def test_error_and_multiplier(self):
        rows = stats.compute(Vault(self.vault()))
        self.assertEqual(rows["study"]["n"], 3)
        self.assertEqual(rows["study"]["mean_error_min"], 30.0)
        self.assertEqual(rows["study"]["multiplier"], 1.5)

    def test_too_few_samples_no_multiplier(self):
        v = fake_vault()
        os.makedirs(os.path.join(v, "daily"), exist_ok=True)
        open(os.path.join(v, "daily", "2026-03-01.md"), "w").write(note(done("S", "09:00-10:00", "09:00-11:00"), date="2026-03-01"))
        self.assertEqual(stats.compute(Vault(v))["study"]["multiplier"], 1.0)

    def test_write_stats_roundtrip_feeds_planner(self):
        v = self.vault()
        stats.write_stats(v)
        self.assertEqual(Vault(v).multiplier("study"), 1.5)
        self.assertEqual(Vault(v).multiplier("other"), 1.0)

    def test_weekly_review(self):
        v = self.vault()
        path, text = stats.weekly_review(v, dt.date(2026, 3, 1))
        self.assertTrue(os.path.exists(path))
        self.assertIn("| study | 180 | 270 | +90 |", text)
        self.assertIn("Biggest overruns", text)


class NudgeTests(unittest.TestCase):
    def vault(self):
        return fake_vault(note(
            "- 16:00-17:00 | Gym | tier=FLEXIBLE | travel_buffer=15 | status=planned | location=Gym",
            "- 18:00-19:00 | Dinner | tier=FLEXIBLE | travel_buffer=0 | status=planned",
            "- 10:00-11:00 | Done thing | tier=FLEXIBLE | travel_buffer=0 | status=done") +
            "\n## Check-in\n\n- Q: How did yesterday go?\n- A: \n")

    def at(self, v, t):
        return nudges.due_nudges(v, dt.date(2026, 3, 11), parse_time(t))

    def test_leave_by(self):
        out = self.at(self.vault(), "15:45")
        self.assertEqual(len(out), 1)
        self.assertIn("Leave by 15:45", out[0][1])

    def test_start_soon_without_travel(self):
        self.assertTrue(any("starts at 18:00" in m for _, m in self.at(self.vault(), "17:55")))

    def test_overdue(self):
        out = self.at(self.vault(), "17:15")
        self.assertEqual([k for k, _ in out], ["overdue"])

    def test_done_blocks_never_nudge(self):
        self.assertFalse(any("Done thing" in m for _, m in self.at(self.vault(), "12:00")))

    def test_checkin_after_checkin_time_only(self):
        self.assertFalse(any(k == "checkin" for k, _ in self.at(self.vault(), "19:30")))
        self.assertTrue(any(k == "checkin" for k, _ in self.at(self.vault(), "20:30")))

    def test_quiet_hours_silence_everything(self):
        self.assertEqual(self.at(self.vault(), "23:00"), [])
        self.assertEqual(self.at(self.vault(), "07:10"), [])

    def test_quiet_hours_wraparound(self):
        self.assertTrue(nudges.in_quiet_hours(23 * 60, 22 * 60 + 30, 7 * 60 + 30))
        self.assertFalse(nudges.in_quiet_hours(12 * 60, 22 * 60 + 30, 7 * 60 + 30))

    def test_no_note_no_nudges(self):
        self.assertEqual(nudges.due_nudges(fake_vault(), dt.date(2026, 5, 1), 600), [])


class CheckinTests(unittest.TestCase):
    def test_one_question_max(self):
        d = os.path.join
        v = fake_vault()
        os.makedirs(d(v, "daily"), exist_ok=True)
        open(d(v, "daily", "2026-03-10.md"), "w").write(note(
            done("A", "09:00-10:00", "09:00-10:20"), done("B", "11:00-12:00", "11:00-12:45"),
            "- 14:00-15:00 | C | tier=FLEXIBLE | travel_buffer=0 | status=planned", date="2026-03-10"))
        q = checkin.write_question(v, dt.date(2026, 3, 11))
        self.assertIn("'B'", q)
        self.assertIsNone(checkin.write_question(v, dt.date(2026, 3, 11)))
        self.assertEqual(open(d(v, "daily", "2026-03-11.md")).read().count("- Q:"), 1)

    def test_no_history_no_question(self):
        self.assertIsNone(checkin.pick(fake_vault(), dt.date(2026, 3, 11)))


if __name__ == "__main__":
    unittest.main()
