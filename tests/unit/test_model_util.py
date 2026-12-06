import unittest
from helpers import fake_vault, note
from lp.model import Block, Day, Vault
from lp.util import fmt_time, parse_time, parse_yaml, split_frontmatter


class Tests(unittest.TestCase):
    def test_time(self):
        self.assertEqual(parse_time("07:05"), 425)
        self.assertEqual(fmt_time(1440), "24:00")
        with self.assertRaises(ValueError):
            parse_time("25:00")

    def test_yaml_subset(self):
        d = parse_yaml('a: 1\nb: "x y"\nc: [p, q]\nd:\n  - 1\n  - 2\ne:\n  k~l: 5\nf: TODO\n')
        self.assertEqual(d, {"a": 1, "b": "x y", "c": ["p", "q"], "d": [1, 2], "e": {"k~l": 5}, "f": "TODO"})

    def test_frontmatter_split(self):
        fm, body = split_frontmatter("---\nx: 1\n---\nhello")
        self.assertEqual((fm, body), ({"x": 1}, "hello"))

    def test_block_roundtrip(self):
        line = "- 09:00-10:30 | Lecture | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus | category=class | with=Prof | custom=1"
        self.assertEqual(Block.from_line(line).to_line(), line)

    def test_day_preserves_prose_and_sorts(self):
        text = note("- 11:00-12:00 | B | tier=FLEXIBLE | travel_buffer=0 | status=planned",
                    "- 09:00-10:00 | A | tier=FLEXIBLE | travel_buffer=0 | status=planned") + "\n## Notes\n\nkeep me\n"
        d = Day.from_text(text)
        d.set_blocks(d.blocks)
        self.assertIn("keep me", d.text())
        self.assertLess(d.text().index("| A |"), d.text().index("| B |"))

    def test_changes_log_and_checkin(self):
        d = Day.from_text(note())
        d.add_changes(["one", "two"])
        d.set_checkin("How did it go?")
        self.assertIn("## Changes", d.text())
        self.assertEqual(d.checkin(), ("How did it go?", ""))

    def test_generate_day_from_commitments(self):
        import datetime as dt
        v = Vault(fake_vault())
        wed = v.generate_day(dt.date(2026, 3, 11))
        self.assertEqual(sorted(b.title for b in wed.blocks), ["Lecture", "Team meeting"])
        thu = v.generate_day(dt.date(2026, 3, 12))
        self.assertEqual([b.title for b in thu.blocks], ["Seminar"])

    def test_travel_lookup(self):
        p = Vault(fake_vault()).profile
        self.assertEqual(p.travel("Home", "Campus"), 25)
        self.assertEqual(p.travel("Campus", "Home"), 25)
        self.assertEqual(p.travel("Campus", "Nowhere"), 20)
        self.assertEqual(p.travel("A", "A"), 0)


if __name__ == "__main__":
    unittest.main()


class CommentTests(unittest.TestCase):
    def test_inline_comments(self):
        d = parse_yaml('a: "07:00"   # wake\nb: 7 # hours\nc: [x, y] # list\nd: TODO     # fill in\ne: "has # hash"\n')
        self.assertEqual(d, {"a": "07:00", "b": 7, "c": ["x", "y"], "d": "TODO", "e": "has # hash"})

    def test_template_commitments_are_inert(self):
        import datetime as dt, os, shutil, tempfile
        t = tempfile.mkdtemp()
        shutil.copy(os.path.join(os.path.dirname(__file__), "..", "..", "templates", "commitments.md"), t)
        self.assertEqual(Vault(t).commitments, [])
