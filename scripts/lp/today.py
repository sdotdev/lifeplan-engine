"""The calm overview: one short note for the day (Today.md). Now/next, what matters, the shape of the day, heads-up.

The calendar is for detail; this is for orientation. It is rewritten whenever a plan changes (and by `scripts/lifeplan today --write`),
so the 'now' line is as of the last refresh: it says so. Everything is derived from the notes, goals and inbox; nothing is stored.
"""
import datetime as dt

from .calendar_view import icon_of, lane_of
from .model import Day, Vault
from .util import fmt_time

LANE_NAMES = {"fixed": "fixed", "flexible": "flexible", "focus": "focus", "rest": "rest", "quiet": "other"}


def _dur(m):
    m = int(m)
    return f"{m // 60}h{m % 60:02d}" if m >= 60 and m % 60 else (f"{m // 60}h" if m >= 60 else f"{m}m")


def _label(b, parent=None):
    ic = icon_of(b, parent)
    return f"{ic + ' ' if ic else ''}{b.title}"


def _leaves(day):
    """[(block, parent_or_None)] active timed things, children expanded in place of containers."""
    out = []
    for b in sorted(day.blocks, key=lambda b: (b.start, b.end)):
        if not b.active or b.end <= b.start or b.category == "sleep":
            continue
        if b.children:
            delta = b.start - b._orig_start
            for c in sorted(b.children, key=lambda c: (c.start, c.end)):
                if c.active and c.end > c.start:
                    out.append((c, b))
        else:
            out.append((b, None))
    return out


def free_windows(day, profile, now=0, minimum=20):
    """Gaps between things (travel counts as busy), from `now` to bedtime."""
    busy = sorted((b.eff_start - b.travel_buffer, b.eff_end + b.buffer_after) for b in day.blocks
                  if b.active and b.end > b.start and b.category != "sleep")
    t, out = max(now, profile.wake), []
    for s, e in busy:
        if s - t >= minimum:
            out.append((t, s))
        t = max(t, e)
    if profile.sleep - t >= minimum:
        out.append((t, profile.sleep))
    return out


def budget(day, profile, now=0):
    """Minutes by lane for the whole day plus free time (not counting what is already behind us for 'free')."""
    mins = {l: 0 for l in LANE_NAMES}
    for b, parent in _leaves(day):
        mins[lane_of(b, parent)] += b.eff_end - b.eff_start
    travel = sum(b.travel_buffer for b in day.blocks if b.active)
    mins["quiet"] += travel
    free = sum(e - s for s, e in free_windows(day, profile, 0))
    return mins, free


def _important(vault, day, date, now):
    """Up to three things worth knowing first."""
    out = []
    first = next(((b, p) for b, p in _leaves(day) if b.tier == "ANCHOR" or (p is not None and p.tier == "ANCHOR")), None)
    if first is not None:
        b, p = first
        top = p or b
        leave = top.start - top.travel_buffer
        out.append(f"First fixed thing: **{_label(top)}** at {fmt_time(top.start)}" + (f" (leave {fmt_time(leave)})" if top.travel_buffer else ""))
    goals = [b for b, p in _leaves(day) if b.extra.get("goal") or b.category == "goal"]
    for b in goals[:2]:
        out.append(f"Protected focus time: **{b.title}** {fmt_time(b.start)}-{fmt_time(b.end)}" + (f" ({b.extra['goal']})" if b.extra.get("goal") and b.extra["goal"] != b.title else ""))
    due = []
    for it in vault.open_inbox():
        try:
            dd = dt.date.fromisoformat(it.due) if it.due else None
        except ValueError:
            dd = None
        if dd is not None and dd <= date + dt.timedelta(days=3):
            due.append((dd, it.priority, it.title))
    for dd, _, title in sorted(due)[:2]:
        out.append((f"Overdue: **{title}**" if dd < date else f"Due {'today' if dd == date else dd.strftime('%a %d %b')}: **{title}**"))
    return out[:3]


def _heads_up(vault, day, date):
    from .validate import validate_day
    out = []
    for i in validate_day(day, vault.profile_for(date, day)):
        if i.level == "error":
            out.append(f"⚠️ {i.msg}")
        elif i.code in ("no-break", "heavy-day", "overbooked", "low-downtime", "late-work"):
            out.append(f"🌿 {i.msg}".split(" `wellbeing")[0])
        elif i.code in ("deadline", "deadline-today"):
            out.insert(0, f"⏰ {i.msg}")
    return out[:3]


def _status(b, now, date, today):
    if date != today:
        return "later"
    if b.eff_end <= now:
        return "past"
    if b.eff_start <= now < b.eff_end:
        return "now"
    return "later"


def render(vault, date, now_minutes, today=None):
    today = today or date
    day = vault.load_day(date)
    prof = vault.profile_for(date, day)
    leaves = _leaves(day)
    live = date == today
    heading = date.strftime("%A") + " " + str(date.day) + " " + date.strftime("%B")      # portable: no glibc-only strftime flags
    lines = ["# " + heading + (f" · as of {fmt_time(now_minutes)}" if live else ""), ""]

    # now / next
    if not leaves:
        lines += ["> A clear day. Nothing is booked; use it on purpose.", ""]
    elif live:
        cur = [(b, p) for b, p in leaves if _status(b, now_minutes, date, today) == "now"]
        if not cur:        # inside a container but between its children
            cur = [(p, None) for b, p in leaves if p is not None and _status(p, now_minutes, date, today) == "now"][:1]
        nxt = [(b, p) for b, p in leaves if b.eff_start > now_minutes]
        parts = []
        if cur:
            b, p = cur[0]
            parts.append(f"**Now:** {_label(b, p)} until {fmt_time(b.eff_end)}")
        if nxt:
            b, p = nxt[0]
            top = p or b
            lead = f" (leave {fmt_time(top.start - top.travel_buffer)})" if (not cur or cur[0][1] is not top) and top.travel_buffer and top.start - top.travel_buffer > now_minutes else ""
            parts.append(f"**Next:** {_label(b, p)} at {fmt_time(b.eff_start)}{lead}")
        if not parts:
            parts.append("Everything planned for today is done. Rest is part of the plan.")
        lines += ["> " + "  ·  ".join(parts), ""]

    # what matters
    imp = _important(vault, day, date, now_minutes)
    if imp:
        lines += ["## What matters", ""] + [f"- {x}" for x in imp] + [""]

    # shape
    mins, free = budget(day, prof)
    shape = [f"{icon} {_dur(mins[l])} {LANE_NAMES[l]}" for l, icon in (("fixed", "🔒"), ("flexible", "🧩"), ("focus", "🎯"), ("rest", "🌿")) if mins[l]]
    if mins["quiet"]:
        shape.append(f"🚌 {_dur(mins['quiet'])} travel/other")
    lines += ["## The shape of the day", "", "  ·  ".join(shape) + (f"  ·  ⏳ {_dur(free)} free" if free else ""), ""]
    wins = free_windows(day, prof, now_minutes if live else 0)
    if wins:
        lines += ["Free: " + ", ".join(f"{fmt_time(s)}-{fmt_time(e)} ({_dur(e - s)})" for s, e in wins[:4]), ""]

    # timeline in three parts
    lines += ["## Timeline", ""]
    for title, a, z in (("Morning", 0, 720), ("Afternoon", 720, 1080), ("Evening", 1080, 1800)):
        sec = []
        for b in sorted(day.blocks, key=lambda b: (b.start, b.end)):
            if not b.active or b.category == "sleep" or not (a <= b.start < z):
                continue
            st = _status(b, now_minutes, date, today)
            mark = "▶" if st == "now" else ("✓" if (st == "past" or b.status == "done") else "·")
            ctx = " · ".join(x for x in (b.location if b.location and b.location.lower() not in ("any", "*", b.title.lower()) else "",
                                          f"with {b.with_}" if b.with_ else "") if x)
            row = f"- {mark} {fmt_time(b.start)}-{fmt_time(b.end)} {_label(b)}" + (f" · {ctx}" if ctx else "")
            row = f"**{row[2:]}**" if st == "now" else row[2:]
            sec.append("- " + row)
            for c in sorted(b.children, key=lambda c: (c.start, c.end)):
                if c.status == "skipped":
                    sec.append(f"    - ~~{fmt_time(c.start)} {c.title}~~")
                else:
                    sec.append(f"    - {'✓ ' if c.status == 'done' else ''}{fmt_time(c.start)}-{fmt_time(c.end)} {_label(c, b)}")
        if sec:
            lines += [f"**{title}**", ""] + sec + [""]
    if not leaves:
        lines += ["_Nothing planned._", ""]

    hu = _heads_up(vault, day, date)
    from . import coach as C, learning as Lr
    try:
        hu = (hu + Lr.forecast(vault, date, now_minutes if live else 0, today))[:3]
    except Exception:
        pass
    lines += ["## Heads-up", ""] + ([f"- {x}" for x in hu] if hu else ["- Nothing to worry about. One thing at a time."]) + [""]
    if live:
        lines += [f"- {x}" for x in C.overview_lines(vault, date)] + ([""] if C.overview_lines(vault, date) else [])
    lines += ["_Generated by lifeplan; edit your daily note, not this page._", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ the next few days
def _day_summary(vault, date, today):
    """One compact block of lines for a day in the look-ahead. Same ingredients as Today.md, none of the now/next."""
    planned = vault.has_day(date)
    day = vault.load_day(date)
    prof = vault.profile_for(date, day)
    leaves = _leaves(day)
    heading = date.strftime("%A") + " " + str(date.day) + " " + date.strftime("%B")
    tag = " · tomorrow" if date == today + dt.timedelta(days=1) else ""
    lines = [f"## {heading}{tag}", ""]
    if not planned:
        lines += ["_Not planned yet: this is what your routine and commitments give. Ask for a plan when the day gets closer._", ""]
    allday = [t for t, kv in day.all_day()]
    if allday:
        lines += ["All day: " + ", ".join(allday), ""]
    if not leaves:
        lines += ["A clear day.", ""]
        return lines
    mins, free = budget(day, prof)
    shape = [f"{icon} {_dur(mins[l])} {LANE_NAMES[l]}" for l, icon in (("fixed", "🔒"), ("flexible", "🧩"), ("focus", "🎯"), ("rest", "🌿")) if mins[l]]
    if mins["quiet"]:
        shape.append(f"🚌 {_dur(mins['quiet'])} travel/other")
    lines += ["  ·  ".join(shape) + (f"  ·  ⏳ {_dur(free)} free" if free else ""), ""]
    seen = set()
    for b, p in leaves:                                   # the fixed things and goal time, in order: the skeleton of the day
        top = p or b
        key = (top.start, top.title)
        if key in seen or not (top.tier == "ANCHOR" or b.extra.get("goal") or b.category == "goal"):
            continue
        seen.add(key)
        lines.append(f"- {fmt_time(top.start)}-{fmt_time(top.end)} {_label(top)}")
    hu = _heads_up(vault, day, date)[:2] if planned else []
    lines += [f"- {x}" for x in hu] + [""]
    return lines


def render_upcoming(vault, today, days=7):
    """Upcoming.md: the next `days` days after today, one short block each. Derived; nothing is stored."""
    days = max(1, min(int(days), 31))
    lines = [f"# The next {days} day{'s' if days != 1 else ''}", "",
             f"_From {today.strftime('%A')} {today.day} {today.strftime('%B')}. Days with no note yet show what your routine gives._", ""]
    tot = 0
    for n in range(1, days + 1):
        lines += _day_summary(vault, today + dt.timedelta(days=n), today)
        tot += 1
    due = []
    end = today + dt.timedelta(days=days)
    for it in vault.open_inbox():
        try:
            dd = dt.date.fromisoformat(it.due) if it.due else None
        except ValueError:
            dd = None
        if dd is not None and dd <= end:
            due.append((dd, it.title))
    if due:
        lines += ["## Due in this window", ""] + [("- Overdue: " if dd < today else f"- {dd.strftime('%a')} {dd.day} {dd.strftime('%b')}: ") + f"**{t}**" for dd, t in sorted(due)[:6]] + [""]
    from . import coach as C
    coach = C.overview_lines(vault, today)
    if coach:
        lines += ["## Worth a thought", ""] + [f"- {x}" for x in coach] + [""]
    lines += ["_Generated by lifeplan; edit your daily notes and commitments, not this page._", ""]
    return "\n".join(lines)
