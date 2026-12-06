"""Clear, early errors for the files a person edits by hand: profile.md, inbox.md, config.md and the
extra fields on daily-note blocks. Nothing here changes behaviour; it makes malformed or ambiguous input
fail loudly with a sentence that says what to fix."""
import datetime as dt
import re

from .model import Vault
from .util import is_todo, parse_duration, parse_time, parse_time_ranges

INBOX_KEYS = {"duration", "due", "category", "location", "with", "tier", "priority", "energy", "after",
              "min_chunk", "note", "return_buffer", "buffer_after", "earliest", "exact"}
NOTIFIERS = {"stdout", "desktop", "command", "none", ""}


class LintIssue:
    def __init__(self, level, code, msg):
        self.level, self.code, self.msg = level, code, msg

    def __repr__(self):
        return f"{self.level.upper()} {self.code}: {self.msg}"


def _int_in(v, lo, hi):
    try:
        return lo <= int(v) <= hi
    except (TypeError, ValueError):
        return False


def lint_profile(fm):
    out = []
    e = lambda c, m: out.append(LintIssue("error", c, "profile.md: " + m))
    w = lambda c, m: out.append(LintIssue("warn", c, "profile.md: " + m))
    times = {}
    for k in ("wake", "sleep"):
        v = fm.get(k)
        if v is None or is_todo(v):
            continue
        try:
            times[k] = parse_time(v)
        except ValueError:
            e("time", f"{k}: {v!r} is not a time (use \"07:00\"; after-midnight bedtimes may be 24:30)")
    if "wake" in times and "sleep" in times:
        sl = times["sleep"] % 1440 if times["sleep"] >= 1440 else times["sleep"]
        window = (times["wake"] + 1440 - sl) % 1440 or 1440
        try:
            need = int(float(fm.get("min_sleep_hours", 7)) * 60)
        except (TypeError, ValueError):
            need = 0
            e("number", f"min_sleep_hours: {fm.get('min_sleep_hours')!r} is not a number")
        if times["sleep"] < times["wake"] and times["sleep"] < 1440:
            w("sleep-before-wake", f"sleep ({fm.get('sleep')}) is earlier than wake ({fm.get('wake')}); "
              "for a bedtime after midnight write it as 24:30 / 25:00, otherwise the day is empty")
        elif window < need:
            e("sleep-window", f"sleep window is {window // 60}h{window % 60:02d} but min_sleep_hours is {need // 60}")
    tm = fm.get("travel_minutes")
    if tm is not None and not isinstance(tm, dict):
        e("travel", "travel_minutes must be a list of `A~B: minutes` lines")
    elif isinstance(tm, dict):
        for k, v in tm.items():
            if "~" not in str(k):
                e("travel", f"travel_minutes key {k!r} must look like Home~Campus")
                continue
            parts = str(v).split("/")
            if len(parts) > 2 or not all(p.strip().isdigit() for p in parts):
                if not is_todo(v):
                    e("travel", f"travel_minutes {k}: {v!r} must be minutes (25) or off-peak/peak (25/40)")
    for k in ("peak_hours", "energy_high", "energy_low"):
        v = fm.get(k)
        if v is not None and not is_todo(v):
            try:
                parse_time_ranges(v)
            except ValueError:
                e("time", f"{k}: {v!r} must be time ranges like \"09:00-12:00,14:00-15:00\"")
    for k in ("default_travel_minutes", "morning_buffer_minutes"):
        v = fm.get(k)
        if v is not None and not is_todo(v) and not _int_in(v, 0, 600):
            e("number", f"{k}: {v!r} must be a whole number of minutes")
    for k, lo, hi in (("max_continuous_minutes", 30, 600), ("break_minutes", 1, 120), ("min_downtime_minutes", 0, 600),
                      ("heavy_day_minutes", 60, 1000), ("max_week_minutes", 600, 6000), ("max_booked_percent", 30, 100)):
        v = fm.get(k)
        if v is not None and not is_todo(v) and not _int_in(v, lo, hi):
            e("number", f"{k}: {v!r} must be a whole number between {lo} and {hi}")
    if fm.get("wellbeing") is not None and str(fm["wellbeing"]).lower() not in ("on", "off") and not is_todo(fm["wellbeing"]):
        e("wellbeing", "wellbeing must be on or off")
    v = fm.get("evening_hard_stop")
    if v is not None and not is_todo(v):
        try:
            parse_time(v)
        except ValueError:
            e("time", f"evening_hard_stop: {v!r} is not a time")
    if fm.get("timezone") or fm.get("tz"):
        w("timezone", "one timezone is assumed: all times are your local wall-clock time. On a trip, "
          "add the trip as an all-day `mode=away` entry and write times in the local time of where you are")
    return out


def lint_inbox(v):
    out = []
    titles = {i.title for i in v.inbox}
    seen = set()
    for n, i in enumerate(v.inbox, 1):
        if i.done:
            continue
        where = f"inbox.md '{i.title}'"
        e = lambda c, m, where=where: out.append(LintIssue("error", c, f"{where}: {m}"))
        w = lambda c, m, where=where: out.append(LintIssue("warn", c, f"{where}: {m}"))
        if i.title in seen:
            w("duplicate", "appears twice")
        seen.add(i.title)
        for k in i.kv:
            if k not in INBOX_KEYS:
                w("unknown-key", f"unknown field {k!r} (known: {', '.join(sorted(INBOX_KEYS))})")
        if "duration" in i.kv:
            try:
                parse_duration(i.kv["duration"])
            except ValueError as ex:
                e("duration", str(ex))
        else:
            w("duration", "no duration: assuming 30 min")
        if i.kv.get("due"):
            d = i.kv["due"]
            m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}:\d{2}))?", d)
            if not m:
                e("due", f"due={d!r} must be YYYY-MM-DD or YYYY-MM-DD HH:MM")
            else:
                try:
                    dt.date.fromisoformat(m.group(1))
                    if m.group(2):
                        parse_time(m.group(2))
                except ValueError:
                    e("due", f"due={d!r} is not a real date/time")
        if "priority" in i.kv and not _int_in(i.kv["priority"], 1, 5):
            e("priority", "priority must be 1 (most important) to 5")
        if i.kv.get("energy") and i.kv["energy"] not in ("high", "low"):
            e("energy", "energy must be high or low")
        if i.kv.get("tier") and i.kv["tier"] not in ("FLEXIBLE", "DROPPABLE"):
            e("tier", "inbox items can only be FLEXIBLE or DROPPABLE (anchors come from commitments)")
        for k in ("min_chunk", "return_buffer", "buffer_after"):
            if k in i.kv and not _int_in(i.kv[k], 0, 1440):
                e("number", f"{k} must be a whole number of minutes")
        dep = i.kv.get("after")
        if dep == i.title:
            e("after", "cannot come after itself")
        elif dep and dep not in titles:
            w("after", f"after={dep!r}: no inbox item with that title (ok if it is already in today's plan)")
    # dependency cycles
    deps = {i.title: i.kv.get("after") for i in v.inbox if not i.done and i.kv.get("after")}
    for t in deps:
        cur, hops = t, 0
        while cur in deps and hops <= len(deps):
            cur = deps[cur]
            hops += 1
            if cur == t:
                out.append(LintIssue("error", "after-cycle", f"inbox.md '{t}': `after` forms a loop"))
                break
    return out


def lint_config(fm):
    out = []
    e = lambda c, m: out.append(LintIssue("error", c, "config.md: " + m))
    n = str(fm.get("notifier", "stdout")).strip().lower()
    if n not in NOTIFIERS and not n.startswith("todo"):
        e("notifier", f"notifier {n!r} must be one of stdout, desktop, command")
    if n == "command" and not str(fm.get("notifier_command", "")).strip():
        e("notifier", "notifier: command needs notifier_command")
    for k in ("quiet_hours_start", "quiet_hours_end", "checkin_time"):
        if k in fm and not is_todo(fm[k]):
            try:
                parse_time(fm[k])
            except ValueError:
                e("time", f"{k}: {fm[k]!r} is not a time")
    for k in ("nudge_lead_minutes", "overdue_grace_minutes"):
        if k in fm and not _int_in(fm[k], 0, 720):
            e("number", f"{k}: {fm[k]!r} must be whole minutes")
    return out


def lint_vault(path):
    v = Vault(path)
    from . import learning
    return (lint_profile(v.profile.fm) + lint_inbox(v) + lint_config(v.config) +
            [LintIssue(l, c, m) for l, c, m in learning.lint_learning(v)])
