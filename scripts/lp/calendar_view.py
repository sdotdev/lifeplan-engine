"""A calmer calendar for Obsidian's Full Calendar: one .ics per *lane* so each kind of time gets its own colour.

Full Calendar colours a whole feed, not single events, so `calendar_ics: calendar/lifeplan.ics` also writes
`calendar/lifeplan-<lane>.ics` for five lanes. Add each as its own source and give it a colour (see the vault README):

  fixed     things you cannot move: classes, appointments, meetings          (calm slate)
  flexible  homework, errands, chores, ordinary tasks                        (soft blue)
  focus     goal / deep-work time you chose to protect                       (a standout colour)
  rest      breaks, meals, downtime, walks                                   (soft green)
  quiet     travel and optional (DROPPABLE) things                           (faint grey)

Less noise than a single feed: a container (`School` holding classes and breaks) shows its children as the real events and
itself as one all-day line; travel is quiet; titles carry one icon; finished things are ticked. `lifeplan.ics` itself (for
phones) is unchanged. Everything is derived from the notes; nothing here is stored.
"""
import hashlib
import os

from .ics import PRODID, _dt, _esc, _fold
from .model import BREAK_CATEGORIES, Day, Vault
from .util import fmt_time

LANES = ("fixed", "flexible", "focus", "rest", "quiet")
LANE_COLOURS = {"fixed": "#6B7A90", "flexible": "#6FA8DC", "focus": "#8B5CF6", "rest": "#7BC8A4", "quiet": "#B0B5BC"}
LANE_LABELS = {"fixed": "Fixed (classes, appointments)", "flexible": "Flexible (tasks, homework)", "focus": "Focus (goals, deep work)",
               "rest": "Rest (breaks, meals, downtime)", "quiet": "Quiet (travel, optional)"}
REST = BREAK_CATEGORIES | {"relax", "leisure", "social", "hobby", "meal", "rest"}
FOCUS = {"goal", "deep"}
ICONS = {"class": "📚", "study": "📖", "work": "💼", "meeting": "👥", "goal": "🎯", "deep": "🎯", "exam": "📝", "prep": "📝",
         "fitness": "🏋️", "gym": "🏋️", "exercise": "🏋️", "training": "🏋️", "meal": "🍽️", "lunch": "🍽️", "break": "☕", "rest": "🌿",
         "relax": "🌿", "downtime": "🌿", "walk": "🚶", "social": "💬", "errand": "🛒", "chore": "🧹", "admin": "🗂️", "health": "🩺",
         "travel": "🚌", "commute": "🚌"}


def category_of(b, parent=None):
    return (b.category or (parent.category if parent is not None else "") or "").lower()


def is_travel(b, parent=None):
    return category_of(b, parent) in ("travel", "commute") or b.title.lower().startswith("travel")


def lane_of(b, parent=None):
    cat = category_of(b, parent)
    if is_travel(b, parent):
        return "quiet"
    if cat in REST:
        return "rest"
    if cat in FOCUS or b.extra.get("goal"):
        return "focus"
    if b.tier == "ANCHOR":
        return "fixed"
    if b.tier == "DROPPABLE":
        return "quiet"
    return "flexible"


def icon_of(b, parent=None):
    return ICONS.get(category_of(b, parent), "")


def title_of(b, parent=None, icons=True):
    t = b.title
    if t.lower().startswith("travel to "):
        t = "→ " + t[10:]
    ic = icon_of(b, parent) if icons else ""
    return ("✓ " if b.status == "done" else "") + (ic + " " if ic else "") + t


def _event(uid, day_date, start, end, summary, desc="", location="", transparent=False):
    stamp = _dt(day_date, 0) + "Z"
    lines = ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}", f"DTSTART:{_dt(day_date, start)}", f"DTEND:{_dt(day_date, end)}",
             f"SUMMARY:{_esc(summary)}"]
    if desc:
        lines.append(f"DESCRIPTION:{_esc(desc)}")
    if location:
        lines.append(f"LOCATION:{_esc(location)}")
    if transparent:
        lines.append("TRANSP:TRANSPARENT")
    return lines + ["END:VEVENT"]


def _allday(uid, date, summary, desc=""):
    import datetime as dt
    lines = ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{_dt(date, 0)}Z", f"DTSTART;VALUE=DATE:{date.strftime('%Y%m%d')}",
             f"DTEND;VALUE=DATE:{(date + dt.timedelta(days=1)).strftime('%Y%m%d')}", f"SUMMARY:{_esc(summary)}", "TRANSP:TRANSPARENT"]
    if desc:
        lines.append(f"DESCRIPTION:{_esc(desc)}")
    return lines + ["END:VEVENT"]


def _uid(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16] + "@lifeplan"


def lane_events(day, icons=True):
    """{lane: [vevent lines]} for one day."""
    out = {l: [] for l in LANES}
    d = day.date
    for title, kv in day.all_day():
        out["fixed"] += _allday(_uid(d, "allday", title), d, title)
    for b in sorted(day.blocks, key=lambda b: (b.start, b.end)):
        if b.status not in ("planned", "done") or b.end <= b.start:
            continue
        loc = b.location if b.location and b.location.lower() not in ("any", "*") else ""
        if b.travel_buffer > 0:
            to = loc or b.title
            out["quiet"] += _event(_uid(d, b.title, b.start, "travel"), d, max(0, b.eff_start - b.travel_buffer), b.eff_start,
                                   f"🚌 → {to} ({b.travel_buffer}m)", transparent=True)
        if b.children:
            delta = b.start - b._orig_start
            out["fixed"] += _allday(_uid(d, b.title, b.start, "band"), d, f"{icon_of(b) + ' ' if icon_of(b) else ''}{b.title} "
                                    f"{fmt_time(b.start)}-{fmt_time(b.end)}" + (f" · {loc}" if loc and loc.lower() != b.title.lower() else ""))
            for c in sorted(b.children, key=lambda c: (c.start, c.end)):
                if c.status not in ("planned", "done") or c.end <= c.start:
                    continue
                out[lane_of(c, b)] += _event(_uid(d, b.title, c.title, c.start), d, c.start + delta, c.end + delta,
                                             title_of(c, b, icons), f"inside {b.title}", loc)
            continue
        out[lane_of(b)] += _event(_uid(d, b.title, b.start), d, b.eff_start, b.eff_end, title_of(b, None, icons),
                                  "; ".join(x for x in (f"with {b.with_}" if b.with_ else "", f"goal: {b.extra['goal']}" if b.extra.get("goal") else "") if x),
                                  loc)
    return out


def build_lanes(days, icons=True):
    """{lane: ics text}"""
    ev = {l: [] for l in LANES}
    for day in days:
        for l, lines in lane_events(day, icons).items():
            ev[l] += lines
    return {l: "\r\n".join(_fold(x) for x in ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN",
                                              f"X-WR-CALNAME:lifeplan {l}"] + ev[l] + ["END:VCALENDAR"]) + "\r\n" for l in LANES}


def lane_path(base_path, lane):
    stem, ext = os.path.splitext(base_path)
    return f"{stem}-{lane}{ext or '.ics'}"


def export_lanes(vault_root, base_path):
    """Write calendar/lifeplan-<lane>.ics next to `base_path`. Returns the written paths."""
    v = Vault(vault_root)
    icons = str(v.config.get("calendar_icons", "on")).lower() not in ("off", "false", "no")
    days = [Day.load(f) for f in v.day_files()]
    paths = []
    for lane, text in build_lanes(days, icons).items():
        p = lane_path(base_path, lane)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        paths.append(p)
    return paths
