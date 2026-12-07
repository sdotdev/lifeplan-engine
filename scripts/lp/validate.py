"""Validate a daily note against the vault rules.

Checks: parseable lines, valid tier/status, start<end, no overlaps, sleep window
preserved, no blocks outside waking hours, travel buffers present and big enough,
anchors unmoved versus a previous version.
"""
from .model import ACTIVE, STATUSES, TIER_RANK, TIERS, Day, Vault, resolve_locations
from .util import fmt_time, parse_time, parse_time_ranges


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

    for k in ("wake", "sleep"):
        v = day.front.get(k)
        if v not in (None, ""):
            try:
                parse_time(v)
            except ValueError:
                err("day-field", f"frontmatter {k}: {v!r} is not a time")
    v = day.front.get("blocked")
    if v not in (None, ""):
        try:
            parse_time_ranges(v)
        except ValueError:
            err("day-field", f"frontmatter blocked: {v!r} must look like 13:00-17:00,19:00-20:00")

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
        for k in ("return_buffer", "buffer_after"):
            v = b.extra.get(k)
            if v is not None and not str(v).isdigit():
                err("field", f"'{b.title}': {k}={v!r} must be whole minutes")
        v = b.extra.get("priority")
        if v is not None and not (str(v).isdigit() and 1 <= int(v) <= 5):
            err("field", f"'{b.title}': priority={v!r} must be 1 (most important) to 5")
        v = b.extra.get("energy")
        if v is not None and v not in ("high", "low"):
            err("field", f"'{b.title}': energy={v!r} must be high or low")
        v = b.extra.get("due")
        if v is not None and b.due is None:
            err("field", f"'{b.title}': due={v!r} must be YYYY-MM-DD or YYYY-MM-DD HH:MM")
        elif b.due is not None and b.status == "planned":
            dd, dm = b.due
            if day.date > dd or (day.date == dd and dm is not None and b.end > dm):
                warn("deadline", f"'{b.title}' is planned after its hard deadline (due={v}): do it earlier or tell me it can slip")
            elif day.date == dd:
                warn("deadline-today", f"'{b.title}' has its last day today (due={v}): it cannot be moved to another day")
        v = b.extra.get("actual")
        if v is not None and b.actual is None:
            err("field", f"'{b.title}': actual={v!r} must look like 09:00-10:30")
        if b.end - b.start > 1440:
            err("time", f"'{b.title}': longer than 24 hours; use an all-day entry instead")

    act = [b for b in day.blocks if b.active and b.end > b.start and b.category != "sleep"]
    act.sort(key=lambda b: (b.eff_start, b.eff_end))

    # PROTECTED:BEGIN validator invariants (waking hours/sleep, overlap, travel incl. trip home, anchors unmoved)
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

    # blocked ranges (day-level `blocked:` / profile busy times) and `after` dependencies
    for s_, e_, l_ in getattr(profile, "extra_busy", []):
        for b in act:
            if b.eff_start < e_ and b.eff_end > s_ and (b.tier != "ANCHOR" or b.location != l_):
                err("blocked", f"'{b.title}' overlaps blocked time {fmt_time(s_)}-{fmt_time(e_)}")
    by_title = {b.title: b for b in act}
    for b in act:
        dep = b.extra.get("after")
        if dep and dep in by_title and by_title[dep].eff_end > b.eff_start:
            err("after-order", f"'{b.title}' must come after '{dep}' but starts before it ends")

    # travel: every location change needs the trip out AND, at the end of the day, the trip home.
    locs = resolve_locations(profile, act)
    prev, prev_loc, prev_end, prev_rb = None, profile.home, wake, 0
    for b in act:
        loc = locs[id(b)]
        gap = b.eff_start - prev_end
        if loc != prev_loc:
            need = max(profile.travel(prev_loc, loc, prev_end), prev_rb)
            if b.travel_buffer <= 0 and need > 0:
                err("travel-missing", f"'{b.title}' is at '{loc}' after '{prev_loc}' but has no "
                    f"travel_buffer (needs {need} min)")
            if gap < max(b.travel_buffer, need):
                err("travel-gap", f"'{b.title}': {gap} min gap before it, needs "
                    f"{max(b.travel_buffer, need)} min travel ({prev_loc} -> {loc})")
        elif prev is not None and gap < 0 and b.eff_start >= prev.eff_end:
            err("buffer-after", f"'{b.title}' starts {-gap} min inside the {prev.buffer_after} min buffer "
                f"after '{prev.title}'")
        prev, prev_loc, prev_rb = b, loc, b.return_buffer
        prev_end = max(prev_end, b.eff_end + b.buffer_after)
    if prev is not None and prev_loc != profile.home:
        need = max(profile.travel(prev_loc, profile.home, prev_end), prev_rb)
        if profile.sleep - prev_end < need:
            err("return-home", f"'{prev.title}' ends at '{prev_loc}' {fmt_time(prev_end)} but the trip home "
                f"({need} min) does not fit before bedtime {fmt_time(profile.sleep % 1440)}")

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
    # PROTECTED:END
    issues += validate_children(day)
    from .wellbeing import check_day as _wellbeing
    issues += _wellbeing(day, profile)       # warnings only; never errors
    return issues


def validate_children(day):
    """Blocks inside a block (classes and breaks inside a school day). The parent is what the rest of the engine
    plans, travels to and protects; children only have to fit inside it, not overlap each other, and not be
    stronger than the parent (an ANCHOR child inside a movable parent could be moved with it)."""
    out = []
    err = lambda c, m: out.append(Issue("error", c, m))
    for p in day.blocks:
        act = []
        for c in p.children:
            who = f"'{c.title}' inside '{p.title}'"
            if c.tier not in TIERS:
                err("tier", f"{who}: invalid tier {c.tier!r}")
            elif TIER_RANK[c.tier] > TIER_RANK.get(p.tier, 0):
                err("child-tier", f"{who}: a {c.tier} child cannot sit inside a {p.tier} block (it would move with its parent)")
            if c.status not in STATUSES:
                err("status", f"{who}: invalid status {c.status!r}")
            if c.end <= c.start:
                err("time", f"{who}: end {fmt_time(c.end)} is not after start {fmt_time(c.start)}")
            elif c.start < p.start or c.end > p.end:
                err("child-outside", f"{who} {fmt_time(c.start)}-{fmt_time(c.end)} is outside its parent "
                    f"{fmt_time(p.start)}-{fmt_time(p.end)}")
            for k in ("location", "return_buffer", "buffer_after", "actual"):
                if k in c.extra:
                    err("child-field", f"{who}: {k}= belongs on the parent (children share its place and travel)")
            if c._has_travel:
                err("child-field", f"{who}: travel_buffer= belongs on the parent (children share its place and travel)")
            if c.active and c.end > c.start:
                act.append(c)
        act.sort(key=lambda c: (c.start, c.end))
        for a, b in zip(act, act[1:]):
            if b.start < a.end:
                err("child-overlap", f"'{a.title}' ({fmt_time(a.start)}-{fmt_time(a.end)}) overlaps '{b.title}' "
                    f"({fmt_time(b.start)}-{fmt_time(b.end)}) inside '{p.title}'")
    return out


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
        out[f] = validate_day(day, v.profile_for(day.date, day), prev)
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
        for i in validate_day(day, v.profile_for(d, day)):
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
