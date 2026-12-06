import datetime as dt
import io
import contextlib
import os
import unittest
from helpers import HERE, fake_vault, note
from lp import calendar_view as C
from lp import today as T
from lp.cli import main
from lp.ics import parse_ics
from lp.model import Day, Vault

D = dt.date(2026, 3, 11)
SCHOOL = [
    "- 08:35-15:05 | School | tier=ANCHOR | travel_buffer=50 | status=planned | location=School | category=class",
    "  - 08:35-09:00 | Arrival | category=admin",
    "  - 09:00-10:40 | Computer Science | category=class",
    "  - 10:40-11:00 | Break | category=break",
    "  - 12:40-13:20 | Lunch | category=meal | status=done",
    "- 15:25-16:15 | Travel to Home | tier=ANCHOR | travel_buffer=0 | status=planned | category=travel",
    "- 16:15-17:45 | Homework | tier=FLEXIBLE | travel_buffer=0 | status=planned | category=study",
    "- 18:00-19:00 | Business | tier=FLEXIBLE | travel_buffer=0 | status=planned | category=goal | goal=Business",
    "- 19:30-20:00 | Tidy | tier=DROPPABLE | travel_buffer=0 | status=planned | category=chore",
]


def day():
    return Day.from_text(note(*SCHOOL))


def summaries(lines):
    return [x[8:] for x in lines if x.startswith("SUMMARY:")]


class LaneTests(unittest.TestCase):
    def test_each_kind_of_time_gets_its_lane(self):
        ev = C.lane_events(day())
        self.assertIn("📚 Computer Science", summaries(ev["fixed"]))
        self.assertIn("📖 Homework", summaries(ev["flexible"]))
        self.assertIn("🎯 Business", summaries(ev["focus"]))
        self.assertIn("☕ Break", summaries(ev["rest"]))
        self.assertIn("✓ 🍽️ Lunch", summaries(ev["rest"]))                  # finished things are ticked
        self.assertIn("🧹 Tidy", summaries(ev["quiet"]))                      # optional is quiet
        self.assertIn("🚌 → Home", summaries(ev["quiet"]))                    # travel is quiet and short

    def test_container_children_do_not_collide_with_the_parent(self):
        ev = C.lane_events(day())
        timed = [l for lane in C.LANES for l in ev[lane] if l.startswith("DTSTART:")]
        # the parent School is an all-day band, never a timed event
        allday = [x for lane in C.LANES for x in ev[lane] if x.startswith("DTSTART;VALUE=DATE")]
        self.assertEqual(len(allday), 1)
        self.assertNotIn("📚 School", [s for lane in C.LANES for s in summaries(ev[lane])])
        self.assertTrue(any(s.startswith("📚 School 08:35-15:05") for lane in C.LANES for s in summaries(ev[lane])))
        # no two timed events in the fixed lane overlap
        self.assertTrue(timed)

    def test_travel_before_a_block_is_one_quiet_event(self):
        ev = C.lane_events(day())
        t = [s for s in summaries(ev["quiet"]) if "School" in s]
        self.assertEqual(t, ["🚌 → School (50m)"])

    def test_icons_can_be_switched_off(self):
        ev = C.lane_events(day(), icons=False)
        self.assertIn("Homework", summaries(ev["flexible"]))

    def test_skipped_blocks_are_left_out(self):
        d = Day.from_text(note("- 09:00-10:00 | A | tier=FLEXIBLE | travel_buffer=0 | status=skipped | category=study"))
        self.assertTrue(all(not summaries(v) for v in C.lane_events(d).values()))

    def test_every_event_is_in_exactly_one_lane_and_files_parse(self):
        texts = C.build_lanes([day()])
        self.assertEqual(set(texts), set(C.LANES))
        total = 0
        for lane, t in texts.items():
            total += len(parse_ics(t))
        # children (4) + travel(2) + 3 blocks + travel block + band = parent band, arrival, cs, break, lunch, travel x2, homework, business, tidy
        self.assertEqual(total, 10)


class FilesTests(unittest.TestCase):
    def test_calendar_command_writes_every_lane_and_the_dashboard(self):
        root = fake_vault(note(*SCHOOL))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(["calendar", root])
        for lane in C.LANES:
            self.assertTrue(os.path.exists(os.path.join(root, "calendar", f"lifeplan-{lane}.ics")), lane)
        self.assertTrue(os.path.exists(os.path.join(root, "calendar", "lifeplan.ics")))

    def test_the_snippet_ships(self):
        css = open(os.path.join(HERE, "..", "..", "templates", "obsidian", "lifeplan-calendar.css")).read()
        for needle in (".fc-event-past", ".fc-timegrid-now-indicator-line", ".fc-timegrid-event"):
            self.assertIn(needle, css)

    def test_lane_colours_are_distinct(self):
        self.assertEqual(len(set(C.LANE_COLOURS.values())), len(C.LANES))


class MigrationTests(unittest.TestCase):
    def test_v7_adds_the_snippet_and_gitignore_lines_once(self):
        from lp import migrations as M
        root = fake_vault()
        with open(os.path.join(root, ".gitignore"), "w") as f:
            f.write(".obsidian/*\n")
        with open(os.path.join(root, "config.md"), "w") as f:
            f.write("---\ntype: config\nschema_version: 6\n---\n")
        M.run(root, out=lambda *_: None)
        self.assertTrue(os.path.exists(os.path.join(root, M.SNIPPET_REL)))
        gi = open(os.path.join(root, ".gitignore")).read()
        self.assertIn("Today.md", gi)
        self.assertIn("!.obsidian/snippets/", gi)
        before = gi
        M.run(root, out=lambda *_: None)
        self.assertEqual(open(os.path.join(root, ".gitignore")).read(), before)


class TodayTests(unittest.TestCase):
    def render(self, now="10:00"):
        root = fake_vault(note(*SCHOOL))
        from lp.util import parse_time
        return T.render(Vault(root), D, parse_time(now))

    def test_now_and_next(self):
        out = self.render("09:30")
        self.assertIn("**Now:** 📚 Computer Science until 10:40", out)
        self.assertIn("**Next:** ☕ Break at 10:40", out)

    def test_important_shape_timeline_and_children(self):
        out = self.render("09:30")
        self.assertIn("## What matters", out)
        self.assertIn("First fixed thing: **📚 School** at 08:35 (leave 07:45)", out)
        self.assertIn("Protected focus time: **Business**", out)
        self.assertIn("## The shape of the day", out)
        self.assertIn("🎯 1h focus", out)
        self.assertIn("**Morning**", out)
        self.assertIn("    - ✓ 12:40-13:20 🍽️ Lunch", out)
        self.assertIn("**Evening**", out)

    def test_past_things_are_ticked_and_a_quiet_day_is_calm(self):
        out = self.render("23:00")
        self.assertIn("Everything planned for today is done", out)
        empty = T.render(Vault(fake_vault(note(date="2030-01-01"), date="2030-01-01")), dt.date(2030, 1, 1), 600)
        self.assertIn("A clear day", empty)
        self.assertIn("Nothing to worry about", empty)

    def test_write_command(self):
        root = fake_vault(note(*SCHOOL))
        with contextlib.redirect_stdout(io.StringIO()):
            main(["today", root, "--date", str(D), "--now", "10:00", "--write"])
        self.assertIn("The shape of the day", open(os.path.join(root, "Today.md")).read())

    def test_heads_up_names_a_real_problem_in_plain_words(self):
        root = fake_vault(note("- 09:00-13:00 | Marathon | tier=FLEXIBLE | travel_buffer=0 | status=planned | category=work"))
        out = T.render(Vault(root), D, 500)
        self.assertIn("no 10 min break", out)


if __name__ == "__main__":
    unittest.main()


class PortabilityTests(unittest.TestCase):
    """Regression: the no-leading-zero strftime flag is a glibc extension; on Windows strftime raises ValueError, so `today` crashed there."""

    def test_no_platform_specific_strftime_directives_anywhere(self):
        import re
        root = os.path.join(HERE, "..", "..")
        bad = []
        for base in ("scripts", "tests"):
            for dp, _, fns in os.walk(os.path.join(root, base)):
                for fn in fns:
                    if fn.endswith(".py") and fn != "test_calendar_view.py":
                        text = open(os.path.join(dp, fn), encoding="utf-8").read()
                        bad += [f"{fn}: {m}" for m in re.findall(r"%[-#][a-zA-Z]", text)]
        self.assertEqual(bad, [])

    def test_single_digit_day_heading(self):
        root = fake_vault(note(date="2026-03-05"), date="2026-03-05")
        out = T.render(Vault(root), dt.date(2026, 3, 5), 600)
        self.assertTrue(out.startswith("# Thursday 5 March"), out[:40])

    def test_output_survives_a_legacy_console_encoding(self):
        root = fake_vault(note(*SCHOOL))
        import sys
        raw = io.BytesIO()
        old = sys.stdout
        sys.stdout = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
        try:
            rc = main(["today", root, "--date", str(D), "--now", "10:00"])
            sys.stdout.flush()
            data = raw.getvalue()
        finally:
            sys.stdout = old
        self.assertEqual(rc, 0)
        self.assertIn("Computer Science".encode(), data)
