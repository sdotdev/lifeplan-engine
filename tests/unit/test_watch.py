import datetime as dt
import json
import os
import subprocess
import sys
import unittest
from helpers import HERE, fake_vault, note
from lp import nudges, stats, watch
from lp.model import Vault
from lp.util import parse_time

D = dt.date(2026, 3, 11)
DAY = note("- 16:00-17:00 | Gym | tier=FLEXIBLE | travel_buffer=15 | status=planned | location=Gym",
           "- 18:00-19:00 | Dinner | tier=FLEXIBLE | travel_buffer=0 | status=planned")


class Collect:
    def __init__(self):
        self.sent = []

    def send(self, kind, msg):
        self.sent.append((kind, msg))


class WatchTests(unittest.TestCase):
    def test_fires_once_then_dedupes_across_ticks_and_restarts(self):
        v = fake_vault(DAY)
        n = Collect()
        self.assertEqual(len(watch.tick(v, D, parse_time("15:45"), n)), 1)
        self.assertEqual(watch.tick(v, D, parse_time("15:46"), n), [])      # same nudge, already sent
        self.assertEqual(watch.tick(v, D, parse_time("15:47"), Collect()), [])  # "restart": state is on disk
        self.assertEqual(len(n.sent), 1)

    def test_mid_block_launch_says_what_you_should_be_doing(self):
        n = Collect()
        sent = watch.tick(fake_vault(DAY), D, parse_time("16:30"), n)
        self.assertTrue(any(k == "now" and "Gym" in m for k, m in sent))

    def test_now_nudge_is_opt_in_for_plain_nudges(self):
        v = fake_vault(DAY)
        self.assertFalse(any(k == "now" for k, _ in nudges.due_nudges(v, D, parse_time("16:30"))))

    def test_editing_the_note_changes_what_fires(self):
        v = fake_vault(DAY)
        n = Collect()
        watch.tick(v, D, parse_time("15:45"), n)
        p = os.path.join(v, "daily", "2026-03-11.md")
        text = open(p).read().replace("16:00-17:00 | Gym", "16:30-17:30 | Gym")
        open(p, "w").write(text)
        sent = watch.tick(v, D, parse_time("16:15"), n)
        self.assertTrue(any("Leave by 16:15" in m for _, m in sent))

    def test_quiet_hours_silent(self):
        self.assertEqual(watch.tick(fake_vault(DAY), D, parse_time("23:00"), Collect()), [])

    def test_command_notifier_receives_json_and_env(self):
        v = fake_vault(DAY)
        out = os.path.join(v, "out.txt")
        cfg = os.path.join(v, "config.md")
        open(cfg, "w").write('---\nnotifier: command\nnotifier_command: "cat > %s"\nquiet_hours_start: "22:30"\nquiet_hours_end: "07:30"\n---\n' % out)
        watch.tick(v, D, parse_time("15:45"))
        got = json.loads(open(out).read())
        self.assertEqual(got["kind"], "start-soon")

    def test_failed_delivery_is_retried_not_recorded(self):
        v = fake_vault(DAY)

        class Flaky(Collect):
            ok = False

            def send(self, kind, msg):
                self.sent.append((kind, msg))
                return self.ok
        n = Flaky()
        self.assertEqual(watch.tick(v, D, parse_time("15:45"), n), [])
        n.ok = True
        self.assertEqual(len(watch.tick(v, D, parse_time("15:46"), n)), 1)

    def test_nonzero_command_exit_counts_as_failure(self):
        v = fake_vault(DAY)
        open(os.path.join(v, "config.md"), "w").write('---\nnotifier: command\nnotifier_command: "exit 3"\n---\n')
        self.assertEqual(watch.tick(v, D, parse_time("15:45")), [])
        self.assertEqual(watch.State(v).sent, {})

    def test_concurrent_ticks_send_once(self):
        import threading
        v = fake_vault(DAY)
        out = os.path.join(v, "out.log")
        open(os.path.join(v, "config.md"), "w").write('---\nnotifier: command\nnotifier_command: "sleep 0.2; cat >> %s"\n---\n' % out)
        ts = [threading.Thread(target=watch.tick, args=(v, D, parse_time("15:45"))) for _ in range(3)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(open(out).read().count("start-soon"), 1)

    def test_default_notifier_is_stdout(self):
        self.assertEqual(watch.Notifier(Vault(fake_vault())).mode, "stdout")

    def test_cli_dedupe_flag(self):
        v = fake_vault(DAY)
        cmd = [sys.executable, os.path.join(HERE, "..", "..", "scripts", "nudges.py"), v, "--date", "2026-03-11", "--now", "15:45", "--dedupe"]
        first = subprocess.run(cmd, capture_output=True, text=True).stdout
        second = subprocess.run(cmd, capture_output=True, text=True).stdout
        self.assertIn("Leave by 15:45", first)
        self.assertEqual(second, "")

    def test_state_is_pruned_to_today(self):
        v = fake_vault(DAY)
        st = watch.State(v)
        st.mark("2026-03-10", "x", "old")
        st.mark("2026-03-11", "x", "new")
        st.save(D)
        self.assertEqual(list(watch.State(v).sent), ["2026-03-11|x|new"])


class OftenSkippedTests(unittest.TestCase):
    def test_weekly_review_flags_repeat_skips(self):
        v = fake_vault()
        os.makedirs(os.path.join(v, "daily"), exist_ok=True)
        for d in ("2026-03-09", "2026-03-10", "2026-03-11"):
            st = "skipped" if d != "2026-03-11" else "done"
            open(os.path.join(v, "daily", d + ".md"), "w").write(
                note("- 17:00-18:00 | Gym | tier=FLEXIBLE | travel_buffer=0 | status=%s | category=gym" % st, date=d))
        _, text = stats.weekly_review(v, dt.date(2026, 3, 9))
        self.assertIn("- Gym (2x)", text)
        self.assertIn("Next week's one focus", text)


if __name__ == "__main__":
    unittest.main()
