"""Proactive layer: a tiny watcher that fires nudges on time, once each.

Idea borrowed from the "closed loop" Obsidian planners (a file watcher next to the vault:
the filesystem is the API): the vault is re-read on every tick, so editing a note (by you,
by Claude, by the replanner) changes what fires next. Standard library only.

  watch.py VAULT            run forever (Ctrl-C to stop)
  watch.py VAULT --once     one tick, for cron / launchd / systemd timers
"""
import contextlib
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time

from .model import Vault
from .nudges import _cfg, due_nudges


try:
    import fcntl
except ImportError:  # Windows: no cross-process lock, single watcher assumed
    fcntl = None


@contextlib.contextmanager
def locked(vault_root):
    """Serialise load/check/send/save so two watchers (or watcher + `nudges --dedupe`) cannot both send."""
    path = os.path.join(vault_root, ".lifeplan", "state", "lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        if fcntl:
            fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_UN)


class State:
    """Remembers what was already sent today (so restarts and overlapping ticks do not repeat)."""

    def __init__(self, vault_root):
        self.path = os.path.join(vault_root, ".lifeplan", "state", "notified.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.sent = json.load(f)
        except (OSError, ValueError):
            self.sent = {}

    def seen(self, date, kind, message):
        return f"{date}|{kind}|{message}" in self.sent

    def mark(self, date, kind, message):
        self.sent[f"{date}|{kind}|{message}"] = True

    def save(self, today):
        self.sent = {k: v for k, v in self.sent.items() if k.startswith(today.isoformat())}
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.sent, f, indent=1, sort_keys=True)


class Notifier:
    """stdout (default) | desktop (notify-send / osascript if present) | command (your script)."""

    def __init__(self, vault):
        mode = str(vault.config.get("notifier", "none")).strip().lower()
        self.mode = "stdout" if mode in ("", "none") or mode.startswith("todo") else mode
        self.command = str(vault.config.get("notifier_command", "") or "")

    def send(self, kind, message):
        """Deliver one nudge. Returns True only if delivery succeeded (failures are retried next tick)."""
        try:
            if self.mode == "command" and self.command:
                env = dict(os.environ, LIFEPLAN_KIND=kind, LIFEPLAN_MESSAGE=message)
                payload = json.dumps({"kind": kind, "message": message})
                r = subprocess.run(self.command, shell=True, input=payload, text=True, env=env, timeout=30)
                return r.returncode == 0
            if self.mode == "desktop" and shutil.which("notify-send"):
                return subprocess.run(["notify-send", "lifeplan", message], timeout=15).returncode == 0
            if self.mode == "desktop" and shutil.which("osascript"):
                safe = message.replace("\\", "\\\\").replace('"', '\\"')
                return subprocess.run(["osascript", "-e", f'display notification "{safe}" with title "lifeplan"'],
                                      timeout=15).returncode == 0
            print(f"[{kind}] {message}", flush=True)
            return True
        except (OSError, subprocess.SubprocessError) as e:
            print(f"lifeplan watch: delivery failed ({e}); will retry", file=sys.stderr, flush=True)
            return False


def tick(vault_path, date, now, notifier=None, state=None, include_now=True):
    """Send every due nudge not yet sent. Returns the list of (kind, message) delivered.
    A nudge whose delivery fails is not recorded, so the next tick retries it."""
    v = Vault(vault_path)
    notifier = notifier or Notifier(v)
    sent = []
    with locked(v.root):
        state = state or State(v.root)
        for kind, msg in due_nudges(vault_path, date, now, include_now=include_now):
            if state.seen(date.isoformat(), kind, msg):
                continue
            if notifier.send(kind, msg) is False:
                continue
            state.mark(date.isoformat(), kind, msg)
            sent.append((kind, msg))
        state.save(date)
    return sent


def run(vault_path, interval=30, once=False):
    while True:
        n = dt.datetime.now()
        tick(vault_path, n.date(), n.hour * 60 + n.minute)
        if once:
            return 0
        time.sleep(interval)
