"""Goals and week planning.

A goal is a first-class thing with a *weekly time target* (e.g. 10h/week on a business). The week planner
reserves that time as FLEXIBLE blocks (`category=goal`, `goal=<Title>`) around the fixed commitments, tracks
what was actually done, and rolls a shortfall forward (capped). Milestones with due dates and hour estimates
give the long-term view: are you on track for the date? See skill/rules/goals.md.
"""
import datetime as dt
import re

from .model import Block, Day
from .planner import Result, Work, find_slot, fix_travel_buffers, occupancy
from .recurrence import WEEKDAYS, parse_days
from .util import fmt_time, parse_time, parse_time_ranges, round_up
from .wellbeing import Settings as WellbeingSettings, demanding_minutes

GOAL_KEYS = {"weekly", "min_session", "max_session", "per_day", "days", "window", "energy", "priority",
             "from", "until", "catchup", "location", "outcome", "status", "why"}
GOAL_RE = re.compile(r"^- (?P<title>[^|\[][^|]*?)\s+\|\s+(?P<rest>.*)$")
MS_RE = re.compile(r"^(?: {1,3}|\t)- \[(?P<done>[ xX])\]\s+(?P<title>[^|]+?)(?:\s+\|\s+(?P<rest>.*))?$")
DUR_RE = re.compile(r"^\s*(?:(\d+(?:\.\d+)?)\s*h)?\s*(?:(\d+)\s*m)?\s*$")


class GoalError(ValueError):
    pass


def parse_hm(v):
    """'10h' -> 600, '90m' -> 90, '1h30m' -> 90, '2.5h' -> 150. A bare number is refused (hours or minutes?)."""
    s = str(v).strip()
    m = DUR_RE.match(s)
    if not s or not m or not (m.group(1) or m.group(2)):
        raise GoalError(f"{v!r} needs a unit: 10h, 90m or 1h30m")
    return int(round(float(m.group(1) or 0) * 60)) + int(m.group(2) or 0)


class Milestone:
    def __init__(self, title, done, kv, line_no):
        self.title, self.done, self.kv, self.line_no = title, done, kv, line_no

    @property
    def due(self):
        return dt.date.fromisoformat(self.kv["due"]) if self.kv.get("due") else None

    @property
    def est(self):
        return parse_hm(self.kv["est"]) if self.kv.get("est") else 0


class Goal:
    def __init__(self, title, kv, line_no):
        self.title, self.kv, self.line_no, self.milestones = title, kv, line_no, []
        self.weekly = parse_hm(kv["weekly"])
        self.min_session = parse_hm(kv.get("min_session", "45m"))
        self.max_session = parse_hm(kv.get("max_session", "3h"))
        self.per_day = parse_hm(kv["per_day"]) if kv.get("per_day") else self.max_session
        self.days = parse_days(kv["days"]) if kv.get("days") else set(WEEKDAYS[:5])
        self.window = parse_time_ranges(kv["window"]) if kv.get("window") else []
        self.energy = kv.get("energy", "")
        self.priority = int(kv.get("priority", 2))
        self.start = dt.date.fromisoformat(kv["from"]) if kv.get("from") else None
        self.until = dt.date.fromisoformat(kv["until"]) if kv.get("until") else None
        self.catchup = parse_hm(kv["catchup"]) if kv.get("catchup") else self.weekly // 2
        self.location = kv.get("location", "any")
        self.active = kv.get("status", "active") == "active"

    def in_period(self, d):
        return self.active and (not self.start or d >= self.start) and (not self.until or d <= self.until)


def parse_goals(text):
    """-> (goals, errors[(line_no, msg)])."""
    goals, errors, cur, fence = [], [], None, False
    for i, raw in enumerate(text.split("\n"), 1):
        if raw.strip().startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        m = MS_RE.match(raw)
        if m:
            if cur is None:
                errors.append((i, "milestone has no goal above it"))
                continue
            kv = _kv(m.group("rest"))
            bad = [k for k in kv if k not in ("due", "est")]
            try:
                for k in bad:
                    raise GoalError(f"unknown milestone field {k!r} (known: due, est)")
                if kv.get("due"):
                    try:
                        dt.date.fromisoformat(kv["due"])
                    except ValueError:
                        raise GoalError(f"due={kv['due']!r} is not a real date (use YYYY-MM-DD)")
                if kv.get("est"):
                    parse_hm(kv["est"])
            except (GoalError, ValueError) as e:
                errors.append((i, f"milestone '{m.group('title')}': {e}"))
                continue
            cur.milestones.append(Milestone(m.group("title").strip(), m.group("done").lower() == "x", kv, i))
            continue
        if not raw.startswith("- "):
            continue
        m = GOAL_RE.match(raw)
        if not m or "weekly=" not in m.group("rest"):
            if raw.startswith("- ") and "|" in raw:
                errors.append((i, f"goal line needs a title and weekly=<time>, e.g. `- Business | weekly=10h`: {raw[:60]!r}"))
            continue
        title = m.group("title").strip()
        if title.upper().startswith("TODO"):
            continue
        kv = _kv(m.group("rest"))
        try:
            unknown = sorted(set(kv) - GOAL_KEYS)
            if unknown:
                raise GoalError(f"unknown field(s) {', '.join(unknown)} (known: {', '.join(sorted(GOAL_KEYS))})")
            if kv.get("energy") and kv["energy"] not in ("high", "low"):
                raise GoalError("energy must be high or low")
            if kv.get("priority") and not (kv["priority"].isdigit() and 1 <= int(kv["priority"]) <= 5):
                raise GoalError("priority must be 1 (most important) to 5")
            if kv.get("status", "active") not in ("active", "paused", "done"):
                raise GoalError("status must be active, paused or done")
            g = Goal(title, kv, i)
            if g.weekly <= 0 or g.min_session <= 0 or g.max_session < g.min_session or g.per_day < g.min_session:
                raise GoalError("weekly, min_session, max_session and per_day must be positive with min_session <= max_session <= per_day")
            if g.start and g.until and g.until < g.start:
                raise GoalError("until is before from")
            if any(x.title == title for x in goals):
                raise GoalError("two goals with the same title")
        except (GoalError, ValueError, KeyError) as e:
            errors.append((i, f"goal '{title}': {e}"))
            cur = None
            continue
        goals.append(g)
        cur = g
    return goals, errors


def _kv(rest):
    out = {}
    for seg in (rest or "").split(" | "):
        if "=" in seg:
            k, v = seg.split("=", 1)
            out[k.strip()] = v.strip()
    return out


# ------------------------------------------------------------------ progress
def monday_of(d):
    return d - dt.timedelta(days=d.weekday())


def week_days(monday):
    return [monday + dt.timedelta(days=n) for n in range(7)]


def goal_minutes(vault, goal, monday, status="done"):
    """Minutes on `goal` in the week starting `monday` for blocks with that status (actual time when logged)."""
    total, seen_note = 0, False
    for d in week_days(monday):
        if not vault.has_day(d):
            continue
        seen_note = True
        for b in vault.load_day(d).blocks:
            if b.extra.get("goal") == goal.title and b.status == status:
                total += (b.actual[1] - b.actual[0]) if (b.actual and status == "done") else b.duration
    return total, seen_note


def away_days(vault, monday):
    out = set()
    for d in week_days(monday):
        if any(kv.get("mode") == "away" for _, kv in vault.load_day(d).all_day()):
            out.add(d)
    return out


def week_target(vault, goal, monday):
    """Weekly target scaled by the share of the goal's days that are available (not away, inside from/until)."""
    avail = [d for d in week_days(monday) if WEEKDAYS[d.weekday()] in goal.days and goal.in_period(d)]
    if not avail:
        return 0
    away = away_days(vault, monday)
    usable = [d for d in avail if d not in away]
    nominal = len([d for d in week_days(monday) if WEEKDAYS[d.weekday()] in goal.days])
    return int(round(goal.weekly * len(usable) / max(1, nominal)))


def carry_in(vault, goal, monday, depth=8):
    """Minutes of shortfall carried into this week: last week's (target + its carry - done), capped by `catchup`.
    A previous week with no daily notes at all carries nothing (no data is not a failure)."""
    if depth == 0:
        return 0
    prev = monday - dt.timedelta(days=7)
    if goal.start and prev + dt.timedelta(days=6) < goal.start:
        return 0
    done, seen = goal_minutes(vault, goal, prev)
    if not seen:
        return 0
    short = week_target(vault, goal, prev) + carry_in(vault, goal, prev, depth - 1) - done
    return max(0, min(goal.catchup, short))


def progress(vault, goal, monday):
    done, _ = goal_minutes(vault, goal, monday)
    planned, _ = goal_minutes(vault, goal, monday, "planned")
    target, carry = week_target(vault, goal, monday), carry_in(vault, goal, monday)
    return {"target": target, "carry": carry, "done": done, "planned": planned,
            "remaining": max(0, target + carry - done - planned)}


# ------------------------------------------------------------------ planning
def _windows(profile, goal, day_prof):
    base = goal.window or [(day_prof.wake + day_prof.morning_buffer, day_prof.sleep)]
    lw = getattr(profile, "learned_goal_window", None)
    if lw and not goal.energy:         # an approved learning insight: try the time of day goals really get done first
        pref = [(max(a, lw[0]), min(b, lw[1])) for a, b in base if min(b, lw[1]) > max(a, lw[0])]
        return pref + base
    if goal.energy in ("high", "low"):
        wins = day_prof.energy_windows(goal.energy)
        pref = [(max(a, c), min(b, d)) for a, b in base for c, d in wins if min(b, d) > max(a, c)]
        return pref + base
    return base


def plan_week(vault, monday, now=0, today=None):
    """Reserve goal time for the week. Always a proposal (it adds blocks on several days); re-running only tops up
    what is still missing. Returns a Result."""
    today = today or monday
    res, work = Result(), Work(vault)
    goals = sorted((g for g in vault.goals if g.active), key=lambda g: (g.priority, -g.weekly))
    if not goals:
        res.kind, res.auto_apply = "nochange", True
        res.summary = "No active goals in goals.md, so there is nothing to plan for the week."
        return res
    lines, minutes_added = [], 0
    for g in goals:
        pr = progress(vault, g, monday)
        remaining = pr["remaining"]
        allowed = [d for d in week_days(monday) if WEEKDAYS[d.weekday()] in g.days and g.in_period(d)
                   and d >= today and d not in away_days(vault, monday)]
        per_day = {d: sum(b.duration for b in work.day(d).blocks if b.extra.get("goal") == g.title and b.status == "planned")
                   for d in allowed}
        placed = []
        exhausted = set()
        floor = min(g.min_session, 30)
        while remaining >= floor:
            lowest = g.min_session if remaining >= g.min_session else floor   # the last session may be shorter
            cands = [d for d in allowed if d not in exhausted and per_day[d] + lowest <= g.per_day]
            if not cands:
                break
            light = getattr(vault.profile, "learned_light_days", ())
            d = min(cands, key=lambda x: (WEEKDAYS[x.weekday()] in light, per_day[x], x))   # approved: avoid a chronically overbooked weekday
            day = work.day(d)
            prof_d = vault.profile_for(d, day)
            ws = WellbeingSettings(prof_d)
            crunch = str(day.front.get("crunch", "")).lower() in ("true", "yes", "1")
            ba = ws.break_minutes if (ws.on and not crunch) else 0       # leave a breather after each session
            if ws.on and not crunch and demanding_minutes(day.blocks, ws) + lowest > ws.heavy_day:
                exhausted.add(d)         # do not stack goal time onto an already heavy day
                continue
            size = min(g.max_session, remaining, g.per_day - per_day[d])
            t = None
            while size >= lowest:
                for lo, hi in _windows(vault.profile, g, prof_d):
                    lo = max(lo, now) if d == today else lo
                    t = find_slot(prof_d, occupancy(prof_d, day.blocks), size, lo, hi, g.location, ba=ba)
                    if t is not None:
                        break
                if t is not None:
                    break
                size = round_up(size - 15, 15) if size % 15 else size - 15
            if t is None:
                exhausted.add(d)
                continue
            day.blocks.append(Block(t, t + size, g.title, "FLEXIBLE", 0, "planned", category="goal",
                                    location=g.location, priority=g.priority, goal=g.title,
                                    buffer_after=ba if ba else None))
            fix_travel_buffers(prof_d, day.blocks, 0)
            per_day[d] += size
            remaining -= size
            minutes_added += size
            placed.append((d, t, size))
        for d, t, size in placed:
            res.changes.append(f"Reserved {size} min for goal '{g.title}' on {d.isoformat()} {fmt_time(t)}-{fmt_time(t + size)}.")
        got = sum(s for _, _, s in placed)
        head = (f"{g.title}: target {_h(pr['target'])}" + (f" + {_h(pr['carry'])} carried over" if pr["carry"] else "") +
                f", done {_h(pr['done'])}, already planned {_h(pr['planned'])}, newly reserved {_h(got)}")
        lines.append(head)
        if remaining >= 15:
            res.attention.append(f"{g.title}: {_h(remaining)} short. Not enough free time in its days/windows this week. "
                                 "Lower the target, widen the window or days, or free some time.")
    if not minutes_added:
        res.kind, res.auto_apply = "nochange", True
        res.summary = "Goal time for this week is already reserved. " + " ".join(lines) + (" " + " ".join(res.attention) if res.attention else "")
        return res
    res.reasons = ["planning the week adds goal blocks on several days"]
    res.days = {d: dy for d, dy in work.touched.items() if [b.to_line() for b in dy.blocks] != [b.to_line() for b in work.original(d).blocks]}
    res.before = {d: work.original(d) for d in res.days}
    res.auto_apply = False
    res.summary = ("Week plan: " + "; ".join(lines) + ". " + (" ".join(res.attention) + " " if res.attention else "") +
                   "Needs your OK. Reply 'ok' to apply.")
    return res


def _h(m):
    return f"{m // 60}h{m % 60:02d}" if m % 60 else f"{m // 60}h"


# ------------------------------------------------------------------ long-term view
def capacity(vault, goal, monday, now_day=None):
    """Free minutes inside the goal's windows on its days in that week (travel ignored): an upper bound on what can be reserved."""
    total = 0
    away = away_days(vault, monday)
    for d in week_days(monday):
        if WEEKDAYS[d.weekday()] not in goal.days or not goal.in_period(d) or d in away or (now_day and d < now_day):
            continue
        day = vault.load_day(d)
        prof_d = vault.profile_for(d, day)
        occ = occupancy(prof_d, day.blocks)
        got = 0
        for lo, hi in _windows(vault.profile, goal, prof_d)[-1:]:
            free = [True] * (hi - lo)
            for s, e, *_ in occ:
                for m in range(max(s, lo), min(e, hi)):
                    free[m - lo] = False
            got = sum(free)
        total += min(got, goal.per_day)
    return total


def report(vault, today, weeks=4):
    """Text report: progress this week, next weeks' capacity vs target, milestones and whether the date is realistic."""
    monday = monday_of(today)
    out = []
    if not vault.goals:
        return "No goals yet. Add some to goals.md (see templates/goals.md)."
    for g in vault.goals:
        if not g.active:
            out.append(f"{g.title} ({g.kv.get('status')})")
            continue
        pr = progress(vault, g, monday)
        out.append(f"{g.title}: this week {_h(pr['done'])} done of {_h(pr['target'])}" +
                   (f" (+{_h(pr['carry'])} carried)" if pr["carry"] else "") + f", {_h(pr['planned'])} still planned")
        for w in range(weeks):
            m = monday + dt.timedelta(days=7 * w)
            cap = capacity(vault, g, m, today if w == 0 else None)
            tgt = week_target(vault, g, m)
            flag = "  <- not enough free time" if w > 0 and cap < tgt else ""
            out.append(f"   week of {m.isoformat()}: target {_h(tgt)}, free time in its windows {_h(cap)}{flag}")
        for ms in g.milestones:
            if ms.done:
                continue
            bits = [f"milestone '{ms.title}'"]
            if ms.due:
                weeks_left = max(0.0, (ms.due - today).days / 7)
                bits.append(f"due {ms.due.isoformat()} ({weeks_left:.1f} weeks)")
                if ms.est:
                    need = ms.est / weeks_left if weeks_left else float("inf")
                    bits.append(f"needs ~{_h(int(need)) if need != float('inf') else 'all of it now'} per week at the current plan vs target {_h(g.weekly)}")
                    if need > g.weekly:
                        bits.append("AT RISK: raise the weekly target or move the date")
            out.append("   " + ", ".join(bits))
    return "\n".join(out)


def lint_goals(vault):
    """[(level, code, msg)] for goals.md beyond syntax: milestone dates in the past, estimates that cannot fit."""
    issues = [("error", "goal-syntax", f"goals.md line {ln}: {msg}") for ln, msg in vault.goal_errors]
    today = dt.date.today()
    for g in vault.goals:
        if g.until and g.until < today and g.active:
            issues.append(("warn", "goal-expired", f"goal '{g.title}' ended {g.until}; set status=done"))
        for ms in g.milestones:
            if ms.due and not ms.done and ms.due < today:
                issues.append(("warn", "milestone-overdue", f"milestone '{ms.title}' of '{g.title}' was due {ms.due}"))
            if ms.due and ms.est and not ms.done and ms.due >= today:
                weeks = max(1 / 7, (ms.due - today).days / 7)
                if ms.est > g.weekly * weeks * 1.0:
                    issues.append(("warn", "milestone-unrealistic",
                                   f"milestone '{ms.title}' needs {_h(ms.est)} by {ms.due} but {g.title} gets {_h(int(g.weekly * weeks))} until then"))
    return issues
