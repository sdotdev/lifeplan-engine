"""Print the nudges due right now, for any scheduler or always-on agent to call.

Nudge kinds: start-soon, overdue, checkin. Quiet hours (config.md) suppress everything.
"""
import datetime as dt

from .model import Vault
from .util import fmt_time, parse_time

DEFAULTS = {"quiet_hours_start": "22:30", "quiet_hours_end": "07:30",
            "nudge_lead_minutes": 10, "overdue_grace_minutes": 10,
            "checkin_time": "20:00"}


def _cfg(v, key):
    val = v.config.get(key)
    return DEFAULTS[key] if val in (None, "") or (isinstance(val, str) and val.upper().startswith("TODO")) else val


def in_quiet_hours(now, start, end):
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end


def due_nudges(vault_path, date, now, include_now=False):
    """Return list of (kind, message). `now` is minutes since midnight.

    include_now adds a 'now' nudge for the block in progress ("you should be doing X"); the
    watcher uses it so a restart mid-block still tells you what you should be doing."""
    v = Vault(vault_path)
    if isinstance(now, str):
        now = parse_time(now)
    qs, qe = parse_time(_cfg(v, "quiet_hours_start")), parse_time(_cfg(v, "quiet_hours_end"))
    if in_quiet_hours(now, qs, qe):
        return []
    if not v.has_day(date):
        return []
    day = v.load_day(date)
    lead, grace = int(_cfg(v, "nudge_lead_minutes")), int(_cfg(v, "overdue_grace_minutes"))
    out = []
    for b in sorted(day.blocks, key=lambda b: b.start):
        if b.status != "planned":
            continue
        go = b.start - b.travel_buffer
        if include_now and b.eff_start <= now < b.eff_end:
            out.append(("now", f"Now: '{b.title}' until {fmt_time(b.eff_end)}" + (f" ({b.location})" if b.location else "") + "."))
        elif go - lead <= now < b.start and b.travel_buffer > 0:
            out.append(("start-soon", f"Leave by {fmt_time(go)} for '{b.title}' at {fmt_time(b.start)}"
                        + (f" ({b.location})" if b.location else "") + "."))
        elif b.start - lead <= now < b.start:
            out.append(("start-soon", f"'{b.title}' starts at {fmt_time(b.start)}."))
        elif b.eff_end + grace <= now:
            out.append(("overdue", f"'{b.title}' ({fmt_time(b.start)}-{fmt_time(b.end)}) is still marked planned. "
                        "Done, skipped, or moved?"))
    q, a = day.checkin()
    if q and not (a or "").strip() and now >= parse_time(_cfg(v, "checkin_time")):
        out.append(("checkin", f"Check-in (skippable): {q}"))
    return out
