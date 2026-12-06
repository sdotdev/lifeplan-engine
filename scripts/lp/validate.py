"""Validate a daily note against the vault rules.

Checks: parseable lines, valid tier/status, start<end, no overlaps, sleep window
preserved, no blocks outside waking hours, travel buffers present and big enough,
anchors unmoved versus a previous version.
"""
from .model import ACTIVE, STATUSES, TIERS, Day, Vault
from .util import fmt_time


class Issue:
    def __init__(self, level, code, msg):
        self.level, self.code, self.msg = level, code, msg

    def __repr__(self):
        return f"{self.level.upper():5} {self.code}: {self.msg}"


def _anchor_key(b):
    return (b.title, b.start)


def validate_day(day, profile, previous=None):
    """Return a list of Issue. `previous` is a Day (older version) or None."""
    issues = []
    err = lambda c, m: issues.append(Issue("error", c, m))
    warn = lambda c, m: issues.append(Issue("warn", c, m))

    for ln, msg in day.parse_errors:
        err("parse", f"line {ln}: {msg}")
    for w in profile.warnings:
        warn("profile-todo", w)
    if profile.todo:
        warn("profile-todo", "profile has TODO fields: " + ", ".join(profile.todo))

    wake, sleep = profile.wake, profile.sleep
    if (wake + 1440 - sleep) < profile.min_sleep:
        err("sleep-window", f"sleep window {fmt_time(sleep % 1440)}-{fmt_time(wake)} is shorter "
            f"than min_sleep_hours ({profile.min_sleep // 60}h)")

    for b in day.blocks:
        if b.tier not in TIERS:
            err("tier", f"'{b.title}': invalid tier {b.tier!r}")
        if b.status not in STATUSES:
            err("status", f"'{b.title}': invalid status {b.status!r}")
        if b.end <= b.start:
            err("time", f"'{b.title}': end {fmt_time(b.end)} is not after start {fmt_time(b.start)}")
        if b.travel_buffer < 0:
            err("travel", f"'{b.title}': travel_buffer must be a non-negative integer")

    act = [b for b in day.blocks if b.active and b.end > b.start and b.category != "sleep"]
    act.sort(key=lambda b: (b.eff_start, b.eff_end))

    # waking hours / sleep preserved
    for b in act:
        if b.eff_start < wake or b.eff_end > sleep:
            err("outside-waking", f"'{b.title}' {fmt_time(b.eff_start)}-{fmt_time(b.eff_end)} is outside "
                f"waking hours {fmt_time(wake)}-{fmt_time(sleep % 1440 if sleep < 1440 else 1440)} "
                "(sleep must be preserved)")

    # overlaps (use effective times so overruns count)
    for i in range(len(act) - 1):
        a, b = act[i], act[i + 1]
        if b.eff_start < a.eff_end:
            err("overlap", f"'{a.title}' ({fmt_time(a.eff_start)}-{fmt_time(a.eff_end)}) overlaps "
                f"'{b.title}' ({fmt_time(b.eff_start)}-{fmt_time(b.eff_end)})")

    # travel buffers
    prev_loc, prev_end = profile.home, wake
    for b in act:
        loc = b.location
        if loc and loc != prev_loc:
            need = profile.travel(prev_loc, loc)
            gap = b.eff_start - prev_end
            if b.travel_buffer <= 0 and need > 0:
                err("travel-missing", f"'{b.title}' is at '{loc}' after '{prev_loc}' but has no travel_buffer")
            if gap < max(b.travel_buffer, need):
                err("travel-gap", f"'{b.title}': {gap} min gap before it, needs "
                    f"{max(b.travel_buffer, need)} min travel ({prev_loc} -> {loc})")
        if loc:
            prev_loc = loc
        prev_end = max(prev_end, b.eff_end)

    # anchors unmoved vs previous version
    if previous is not None:
        cur = {_anchor_key(b): b for b in day.blocks}
        for pb in previous.blocks:
            if pb.tier != "ANCHOR":
                continue
            cb = cur.get(_anchor_key(pb))
            if cb is None:
                err("anchor-moved", f"anchor '{pb.title}' {fmt_time(pb.start)}-{fmt_time(pb.end)} "
                    "was moved, changed or removed")
                continue
            if (cb.end, cb.tier, cb.location) != (pb.end, pb.tier, pb.location):
                err("anchor-moved", f"anchor '{pb.title}' changed (end/tier/location)")
    return issues


def validate_vault(vault_path, dates=None, previous_path=None):
    """Validate day files in a vault. Returns {path: [Issue]}."""
    v = Vault(vault_path)
    out = {}
    files = v.day_files()
    if dates:
        files = [f for f in files if any(d in f for d in dates)]
    for f in files:
        day = Day.load(f)
        prev = None
        if previous_path:
            prev = Day.load(previous_path)
        else:
            h = v.latest_history(day.date)
            if h:
                prev = Day.load(h)
        out[f] = validate_day(day, v.profile, prev)
    return out


def has_errors(issues):
    return any(i.level == "error" for i in issues)


def validate_commitments(vault_path, start=None, horizon=400):
    """Lint commitments.md: syntax, unless= targets/loops, and what it generates over the next
    `horizon` days (overlaps, travel gaps, hours outside waking time). Returns [Issue]."""
    import datetime as dt
    v = Vault(vault_path)
    issues = [Issue("error", "commitment-syntax", f"commitments.md line {ln}: {msg}" if ln else f"commitments.md: {msg}")
              for ln, msg in v.commitment_errors]
    start = start or dt.date.today()
    seen, applies = {}, {c.title: 0 for c in v.commitments}
    for n in range(horizon):
        d = start + dt.timedelta(days=n)
        for c in v.commitments_on(d):
            applies[c.title] = applies.get(c.title, 0) + 1
        day = v.generate_day(d)
        for i in validate_day(day, v.profile):
            if i.level == "error":
                seen.setdefault((i.code, i.msg), []).append(d)
        for c in v.commitments_on(d):
            if c.kind == "habit" and not any(b.title == c.title for b in day.blocks):
                seen.setdefault(("habit-unplaced", f"habit '{c.title}' found no free slot"), []).append(d)
    for (code, msg), dates in seen.items():
        lvl = "warn" if code == "habit-unplaced" else "error"
        hint = " Add unless=<Title> to one of them if one should replace the other." if code == "overlap" else ""
        shown = ", ".join(x.isoformat() for x in dates[:3]) + (f" (+{len(dates) - 3} more)" if len(dates) > 3 else "")
        issues.append(Issue(lvl, f"commitments-{code}", f"{msg} on {len(dates)} day(s): {shown}.{hint}"))
    for title, n in applies.items():
        if n == 0:
            issues.append(Issue("warn", "commitment-never", f"'{title}' never applies in the next {horizon} days (check nth/weeks/from/until/except)"))
    return issues
