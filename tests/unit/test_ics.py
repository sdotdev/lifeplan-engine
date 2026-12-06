import unittest
from helpers import fake_vault, note
from lp import ics
from lp.model import Day


class IcsTests(unittest.TestCase):
    def day(self):
        return Day.from_text(note(
            "- 09:00-10:30 | Lecture; intro, part 1 | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus",
            "- 11:00-11:30 | Skipped thing | tier=FLEXIBLE | travel_buffer=0 | status=skipped",
            "- 13:00-14:00 | Meeting | tier=ANCHOR | travel_buffer=0 | status=planned | actual=13:00-14:30"))

    def test_output_parses(self):
        text = ics.build_ics([self.day()])
        ev = ics.parse_ics(text)
        names = [e["SUMMARY"] for e in ev]
        self.assertEqual(len(ev), 3)  # lecture, its travel, meeting; skipped excluded
        self.assertIn("Travel to Campus", names)
        self.assertNotIn("Skipped thing", names)

    def test_escaping_and_overrun_end(self):
        ev = ics.parse_ics(ics.build_ics([self.day()]))
        self.assertTrue(any(e["SUMMARY"] == "Lecture\; intro\\, part 1" for e in ev))
        mt = next(e for e in ev if e["SUMMARY"] == "Meeting")
        self.assertEqual(mt["DTEND"], "20260311T143000")

    def test_alarm_and_crlf(self):
        text = ics.build_ics([self.day()], lead=15)
        self.assertIn("TRIGGER:-PT15M", text)
        self.assertTrue(text.endswith("\r\n"))
        self.assertNotIn("\n\n", text.replace("\r\n", ""))

    def test_line_folding(self):
        d = Day.from_text(note("- 09:00-10:00 | " + "x" * 200 + " | tier=FLEXIBLE | travel_buffer=0 | status=planned"))
        text = ics.build_ics([d])
        self.assertTrue(all(len(l.encode()) <= 75 for l in text.split("\r\n")))
        ev = ics.parse_ics(text)
        self.assertEqual(ev[0]["SUMMARY"], "x" * 200)

    def test_malformed_rejected(self):
        with self.assertRaises(ValueError):
            ics.parse_ics("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nEND:VCALENDAR\r\n")

    def test_export_vault(self):
        v = fake_vault(note("- 09:00-10:00 | A | tier=FLEXIBLE | travel_buffer=0 | status=planned"))
        self.assertEqual(len(ics.parse_ics(ics.export_vault(v))), 1)

    def test_all_day_and_overnight(self):
        import datetime as dt
        from lp.model import Day, Block
        d = Day(dt.date(2026, 3, 11))
        d.set_all_day([("Conference", {"mode": "away"}), ("Public holiday", {"mode": "info"})])
        d.blocks = [Block(22 * 60, 25 * 60, "Night shift", "ANCHOR", 0, "planned")]
        ev = {e["SUMMARY"]: e for e in ics.parse_ics(ics.build_ics([d]))}
        self.assertEqual((ev["Conference"]["DTSTART"], ev["Conference"]["DTEND"]), ("20260311", "20260312"))
        self.assertEqual(ev["Conference"]["TRANSP"], "OPAQUE")
        self.assertEqual(ev["Public holiday"]["TRANSP"], "TRANSPARENT")
        self.assertEqual(ev["Night shift"]["DTEND"], "20260312T010000")


if __name__ == "__main__":
    unittest.main()
