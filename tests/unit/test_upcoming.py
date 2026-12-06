import datetime as dt
import io
import os
import contextlib
import unittest
from helpers import fake_vault, note
from lp import today as T
from lp.cli import main
from lp.model import Vault

D = dt.date(2026, 3, 11)


def vault_with_next_day():
    nxt = D + dt.timedelta(days=1)
    return fake_vault(note("- 09:00-10:00 | Dentist | tier=ANCHOR | location=Clinic", "- 10:30-12:00 | Write report | tier=FLEXIBLE | goal=Thesis", date=nxt.isoformat()), date=nxt.isoformat())


class UpcomingTests(unittest.TestCase):
    def test_lists_each_following_day_not_today(self):
        v = Vault(vault_with_next_day())
        out = T.render_upcoming(v, D, 3)
        self.assertIn("# The next 3 days", out)
        heads = [l for l in out.splitlines() if l.startswith("## ") and "March" in l]
        self.assertEqual(len(heads), 3)
        self.assertIn("Thursday 12 March · tomorrow", out)
        self.assertIn("Friday 13 March", out)
        self.assertNotIn("## Wednesday 11 March", out)

    def test_shows_the_skeleton_of_a_planned_day(self):
        out = T.render_upcoming(Vault(vault_with_next_day()), D, 2)
        self.assertIn("09:00-10:00", out)
        self.assertIn("Dentist", out)
        self.assertIn("Write report", out)          # goal time is part of the skeleton
        self.assertNotIn("Not planned yet: this is what your routine", out.split("## Friday")[0])

    def test_unplanned_days_are_labelled(self):
        out = T.render_upcoming(Vault(vault_with_next_day()), D, 2)
        self.assertIn("Not planned yet", out.split("## Friday")[1])

    def test_days_are_clamped_and_command_writes_the_file(self):
        root = vault_with_next_day()
        self.assertIn("# The next 31 days", T.render_upcoming(Vault(root), D, 99))
        with contextlib.redirect_stdout(io.StringIO()):
            rc = main(["upcoming", root, "--date", str(D), "--days", "2", "--write"])
        self.assertEqual(rc, 0)
        self.assertIn("The next 2 days", open(os.path.join(root, "Upcoming.md")).read())

    def test_off_switch_and_days_setting(self):
        from lp import cli
        root = vault_with_next_day()
        cfg = os.path.join(root, "config.md")
        txt = open(cfg).read() if os.path.exists(cfg) else "---\ntype: config\n---\n"
        open(cfg, "w").write(txt.replace("---\n", "---\nupcoming: off\n", 1))
        self.assertEqual(cli._upcoming_target(Vault(root)), (None, 0))
        open(cfg, "w").write(txt.replace("---\n", "---\nupcoming_days: 5\n", 1))
        self.assertEqual(cli._upcoming_target(Vault(root)), ("Upcoming.md", 5))

    def test_refreshed_with_the_calendar(self):
        root = vault_with_next_day()
        cfg = os.path.join(root, "config.md")
        txt = open(cfg).read() if os.path.exists(cfg) else "---\ntype: config\n---\n"
        open(cfg, "w").write(txt.replace("---\n", "---\ncalendar_ics: calendar/lifeplan.ics\n", 1))
        with contextlib.redirect_stdout(io.StringIO()):
            main(["calendar", root])
        self.assertTrue(os.path.exists(os.path.join(root, "Upcoming.md")))


if __name__ == "__main__":
    unittest.main()
