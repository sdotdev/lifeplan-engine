import os
import unittest
from helpers import fake_vault, note
from lp.lint import lint_config, lint_inbox, lint_profile, lint_vault
from lp.model import Day, Vault
from lp.validate import validate_day


def codes(issues, level="error"):
    return {i.code for i in issues if i.level == level}


def vault_with(inbox):
    p = fake_vault()
    open(os.path.join(p, "inbox.md"), "w").write("# Inbox\n\n" + "\n".join(inbox) + "\n")
    return Vault(p)


class LintTests(unittest.TestCase):
    def test_base_vault_is_clean(self):
        self.assertEqual(codes(lint_vault(fake_vault())), set())

    def test_profile_bad_time_and_travel(self):
        fm = {"wake": "seven", "sleep": "23:00", "travel_minutes": {"HomeCampus": 25, "Home~Gym": "ten"}}
        self.assertEqual(codes(lint_profile(fm)), {"time", "travel"})

    def test_profile_sleep_window_too_short(self):
        self.assertIn("sleep-window", codes(lint_profile({"wake": "07:00", "sleep": "24:30", "min_sleep_hours": 9})))

    def test_after_midnight_bedtime_ok(self):
        self.assertEqual(codes(lint_profile({"wake": "08:00", "sleep": "24:30", "min_sleep_hours": 7})), set())

    def test_sleep_earlier_than_wake_warns(self):
        self.assertIn("sleep-before-wake", codes(lint_profile({"wake": "07:00", "sleep": "01:00", "min_sleep_hours": 1}), "warn"))

    def test_timezone_is_called_out(self):
        self.assertIn("timezone", codes(lint_profile({"timezone": "Europe/Paris"}), "warn"))

    def test_peak_hours_must_parse(self):
        self.assertIn("time", codes(lint_profile({"peak_hours": "mornings"})))
        self.assertEqual(codes(lint_profile({"peak_hours": "07:30-09:00,16:30-18:30"})), set())

    def test_inbox_errors(self):
        v = vault_with(["- [ ] A | duration=soon", "- [ ] B | duration=30 | due=2026-13-45",
                        "- [ ] C | priority=9 | energy=medium", "- [ ] D | duration=30 | tier=ANCHOR",
                        "- [ ] E | duration=30 | after=E"])
        self.assertEqual(codes(lint_inbox(v)), {"duration", "due", "priority", "energy", "tier", "after", "after-cycle"})

    def test_inbox_warnings_and_cycle(self):
        v = vault_with(["- [ ] A | duration=30 | after=B", "- [ ] B | duration=30 | after=A",
                        "- [ ] C | duration=30 | colour=red", "- [ ] D"])
        self.assertIn("after-cycle", codes(lint_inbox(v)))
        self.assertEqual(codes(lint_inbox(v), "warn"), {"unknown-key", "duration"})

    def test_inbox_duration_range_ok(self):
        self.assertEqual(codes(lint_inbox(vault_with(["- [ ] A | duration=45-90 | due=2026-03-20 18:00 | priority=1"]))), set())

    def test_config(self):
        self.assertEqual(codes(lint_config({"notifier": "pigeon", "quiet_hours_start": "late", "nudge_lead_minutes": "x"})),
                         {"notifier", "time", "number"})
        self.assertIn("notifier", codes(lint_config({"notifier": "command"})))

    def test_day_fields(self):
        v = Vault(fake_vault())
        t = note("- 09:00-10:00 | A | tier=FLEXIBLE | travel_buffer=0 | status=planned | priority=9 | energy=meh | buffer_after=x | actual=oops")
        t = t.replace("type: daily\n", "type: daily\nwake: late\nblocked: afternoon\n")
        got = {i.code for i in validate_day(Day.from_text(t), v.profile) if i.level == "error"}
        self.assertEqual(got, {"field", "day-field"})
        msgs = " ".join(i.msg for i in validate_day(Day.from_text(t), v.profile))
        for needle in ("priority", "energy", "buffer_after", "actual", "wake", "blocked"):
            self.assertIn(needle, msgs)


if __name__ == "__main__":
    unittest.main()
