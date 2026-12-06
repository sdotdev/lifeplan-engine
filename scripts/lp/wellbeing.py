"""Rest and recovery: breaks between demanding work, a daily downtime floor, an evening hard stop, heavy-day
and week-level load checks, and a proposal that adds breathers and downtime. Everything here WARNS or PROPOSES;
it never forces a change and never touches anchors (see skill/rules/wellbeing.md)."""
import datetime as dt

from .model import Block
from .planner import Result, Work, find_slot, fix_travel_buffers, occupancy, solve_day
from .recurrence import WEEKDAYS
from .util import fmt_time, is_todo, parse_time, round_up

DEFAULTS = {"wellbeing": "on", "max_continuous_minutes": 120, "break_minutes": 10, "min_downtime_minutes": 90,
            "heavy_day_minutes": 480, "max_week_minutes": 3000, "max_booked_percent": 85}
DEMANDING = {"class", "study", "work", "meeting", "goal", "admin", "deep", "exam"}
RESTFUL = {"rest", "relax", "break", "leisure", "social", "walk", "downtime", "hobby"}


class Settings:
    def __init__(self, profile):
        fm = profile.fm
        g = lambda k: fm.get(k) if (fm.get(k) is not None and not is_todo(fm.get(k))) else DEFAULTS.get(k)
        self.on = str(g("wellbeing")).lower() not in ("off", "false", "no")
        self.max_continuous = self._int(g("max_continuous_minutes"), "max_continuous_minutes")
        self.break_minutes = self._int(g("break_minutes"), "break_minutes")
        self.min_downtime = self._int(g("min_downtime_minutes"), "min_downtime_minutes")
        self.heavy_day = self._int(g("heavy_day_minutes"), "heavy_day_minutes")
        self.max_week = self._int(g("max_week_minutes"), "max_week_minutes")
        self.max_booked = self._int(g("max_booked_percent"), "max_booked_percent")
        hs = fm.get("evening_hard_stop")
        try:
            self.hard_stop = parse_time(hs) if hs and not is_todo(hs) else None
        except ValueError:
            self.hard_stop = None
        self.profile = profile
        self.demanding = DEMANDING | self._cats(fm.get("demanding_categories"))
        self.restful = RESTFUL | self._cats(fm.get("rest_categories"))

    @staticmethod
    def _int(v, key):
        try:
            return int(v)
        except (TypeError, ValueError):
            return DEFAULTS[key]

    @staticmethod
    def _cats(v):
        if not v or is_todo(v):
            return set()
        items = v if isinstance(v, list) else str(v).split(",")
        return {str(x).strip().lower() for x in items if str(x).strip()}

    def stop(self, profile=None):
        p = profile or self.profile
        return self.hard_stop if self.hard_stop is not None else max(p.wake, p.sleep - 120)


def _flat(blocks):
    """Active blocks with containers expanded into their children (a break inside school is a real break)."""
    out = []
    for b in blocks:
        if b.active and b.category != "sleep" and b.end > b.start:
            out.extend(b.leaves())
    return out


def _active(day):
    return sorted(_flat(day.blocks), key=lambda b: (b.eff_start, b.eff_end))


def is_demanding(b, s):
    return b.category.lower() in s.demanding


def demanding_minutes(blocks, s):
    return sum(b.eff_end - b.eff_start for b in _flat(blocks) if is_demanding(b, s))


def chains(blocks, s):
    """Runs of demanding blocks with no real break between them: [(start, end, [blocks])]."""
    act = _active_blocks(blocks)
    runs, cur, last = [], [], None
    for b in act:
        if not is_demanding(b, s):
            continue
        if last is None:
            cur = [b]
        else:
            gap = b.eff_start - last.eff_end - b.travel_buffer
            between = [c for c in act if c is not last and c is not b and c.eff_start >= last.eff_end
                       and c.eff_end <= b.eff_start and not is_demanding(c, s)]
            rest_block = any(c.eff_end - c.eff_start >= s.break_minutes for c in between)
            if gap >= s.break_minutes or rest_block:
                runs.append(cur)
                cur = [b]
            else:
                cur.append(b)
        last = b
    if cur:
        runs.append(cur)
    return [(r[0].eff_start, r[-1].eff_end, r) for r in runs if r]


def _active_blocks(blocks):
    return sorted(_flat(blocks), key=lambda b: (b.eff_start, b.eff_end))


def downtime_minutes(day, profile, s):
    """Rest-type blocks plus unscheduled gaps of 15+ minutes (travel before the next block is not free)."""
    act = _active(day)
    total, t = 0, profile.wake
    for b in act:
        if b.category.lower() in s.restful:
            total += b.eff_end - b.eff_start
        start = b.eff_start - b.travel_buffer
        if start - t >= 15:
            total += start - t
        t = max(t, b.eff_end + b.buffer_after)
    if profile.sleep - t >= 15:
        total += profile.sleep - t
    return total


class Warn:
    def __init__(self, code, msg):
        self.level, self.code, self.msg = "warn", code, msg

    def __repr__(self):
        return f"WARN  {self.code}: {self.msg}"


def check_day(day, profile):
    """Warnings (never errors) about too little recovery on one day. `crunch: true` in the note's frontmatter
    switches them off for a day the person chose to make busy."""
    s = Settings(profile)
    if not s.on or str(day.front.get("crunch", "")).lower() in ("true", "yes", "1"):
        return []
    out, act = [], _active(day)
    for a, b, run in chains(day.blocks, s):
        if b - a > s.max_continuous:
            out.append(Warn("no-break", f"{b - a} min of demanding work {fmt_time(a)}-{fmt_time(b)} "
                            f"({run[0].title}{' ... ' + run[-1].title if len(run) > 1 else ''}) with no {s.break_minutes} min break "
                            f"(limit {s.max_continuous}). `wellbeing --apply` can propose breathers."))
    stop = s.stop(profile)
    for b in act:
        if is_demanding(b, s) and b.eff_end > stop:
            out.append(Warn("late-work", f"'{b.title}' ends {fmt_time(b.eff_end)}, after the evening stop ({fmt_time(stop)})"))
    load = demanding_minutes(day.blocks, s)
    if load > s.heavy_day:
        out.append(Warn("heavy-day", f"{load // 60}h{load % 60:02d} of demanding work (heavy-day limit {s.heavy_day // 60}h): "
                        "plan something lighter tomorrow or mark the day `crunch: true` if it is deliberate"))
    awake = profile.sleep - profile.wake
    booked = sum(b.eff_end - b.eff_start + b.travel_buffer + b.buffer_after for b in act)
    if awake > 0 and 100 * booked / awake > s.max_booked:
        out.append(Warn("overbooked", f"{round(100 * booked / awake)}% of the waking day is booked (limit {s.max_booked}%): "
                        "no slack for things running over"))
    down = downtime_minutes(day, profile, s)
    if down < s.min_downtime and act:
        out.append(Warn("low-downtime", f"only {down} min of downtime (rest blocks + free gaps); wanted {s.min_downtime}"))
    return out


def check_week(vault, monday):
    """Week-level warnings: no lighter day, a run of heavy days, too many hours, many crunch days, a low-energy run."""
    first = vault.profile
    s = Settings(first)
    if not s.on:
        return []
    out, loads, crunch, ratings = [], [], 0, []
    days = [monday + dt.timedelta(days=n) for n in range(7)]
    for d in days:
        day = vault.load_day(d)
        loads.append(demanding_minutes(day.blocks, s))
        crunch += str(day.front.get("crunch", "")).lower() in ("true", "yes", "1")
        r = day.front.get("energy_rating")
        ratings.append(int(r) if str(r).isdigit() else None)
    total = sum(loads)
    if total > s.max_week:
        out.append(Warn("heavy-week", f"{total // 60}h of demanding work this week (limit {s.max_week // 60}h)"))
    busy = [m for m in loads if m > 0]
    if len(busy) >= 5 and min(loads) > s.heavy_day // 2:
        out.append(Warn("no-light-day", f"no lighter day this week (the lightest still has {min(loads) // 60}h{min(loads) % 60:02d} of demanding work): "
                        "keep one day at half load or less"))
    run = best = 0
    for m in loads:
        run = run + 1 if m > s.heavy_day else 0
        best = max(best, run)
    if best >= 3:
        out.append(Warn("heavy-run", f"{best} heavy days in a row; put a lighter day after two"))
    if crunch > 2:
        out.append(Warn("crunch-days", f"{crunch} crunch days in one week: that is the pattern that leads to burnout"))
    low = [r for r in ratings if r is not None]
    if len(low) >= 3 and sum(1 for r in low if r <= 2) >= 3:
        out.append(Warn("low-energy", "energy rated 2 or lower on 3+ days: consider a lighter week and a proper rest day"))
    return out


def _violations(day, s):
    return sum(1 for a, b, _ in chains(day.blocks, s) if b - a > s.max_continuous)


def _chain_violation(day, profile, s):
    for a, b, run in chains(day.blocks, s):
        if b - a > s.max_continuous:
            return a, b, run
    return None


def propose_day(vault, date, now=0):
    """Add breathers inside over-long demanding runs and a downtime block if the day has too little. A proposal."""
    res, work = Result(), Work(vault)
    day = work.day(date)
    prof = vault.profile_for(date, day)
    s = Settings(prof)
    if not s.on or str(day.front.get("crunch", "")).lower() in ("true", "yes", "1"):
        res.kind, res.auto_apply = "nochange", True
        res.summary = "Wellbeing checks are off for this day (or switched off in the profile): nothing to add."
        return res
    added = []
    for _ in range(8):
        v = _chain_violation(day, prof, s)
        if not v:
            break
        a, b, run = v
        placed = None
        latest = a + s.max_continuous
        occ = occupancy(prof, day.blocks)
        # 1. a free gap inside the run, as late as the limit allows
        for t in range(round_up(latest, 5), a, -5):
            if t < now:
                break
            slot = find_slot(prof, occ, s.break_minutes, t, t + s.break_minutes + 1, "any")
            if slot is not None and a < slot < b:
                placed = slot
                break
        item = {"title": "Breather", "duration": s.break_minutes, "tier": "FLEXIBLE", "category": "rest", "location": "any",
                "priority": 2, "start": latest if latest >= now else now}
        if placed is not None:
            day.blocks.append(Block(placed, placed + s.break_minutes, "Breather", "FLEXIBLE", 0, "planned", category="rest",
                                    location="any", priority=2))
            added.append(("Breather", placed, s.break_minutes))
            continue
        sol = solve_day(prof, day.blocks, now, [item], allow_cut=False)
        if sol.failed or not sol.placed_new:
            res.attention.append(f"No room for a breather in {fmt_time(a)}-{fmt_time(b)}: those blocks are back to back with "
                                 "anchors. Ask to shorten or move one, or accept a long stretch.")
            break
        before_blocks, before_n = day.blocks, _violations(day, s)
        day.blocks = sol.blocks
        if _violations(day, s) >= before_n:
            day.blocks = before_blocks
            res.attention.append(f"A breather would not split {fmt_time(a)}-{fmt_time(b)}: it is anchored back to back. "
                                 "Ask to shorten or move one, or accept a long stretch.")
            break
        nb = sol.placed_new[0]
        added.append(("Breather", nb.start, s.break_minutes))
    fix_travel_buffers(prof, day.blocks, now)
    down = downtime_minutes(day, prof, s)
    if down < s.min_downtime and _active(day):
        need = min(90, max(30, round_up(s.min_downtime - down, 15)))
        stop = s.stop(prof)
        slot = None
        for lo, hi in ((max(now, prof.sleep - 240), prof.sleep), (max(now, prof.wake), prof.sleep)):
            slot = find_slot(prof, occupancy(prof, day.blocks), need, lo, hi, "any")
            if slot is not None:
                break
        if slot is None:
            res.attention.append(f"Only {down} min of downtime and no room for {need} min more: the day is full. "
                                 "Consider moving something to another day.")
        else:
            day.blocks.append(Block(slot, slot + need, "Downtime", "FLEXIBLE", 0, "planned", category="rest",
                                    location="any", priority=2))
            added.append(("Downtime", slot, need))
        fix_travel_buffers(prof, day.blocks, now)
    if not added:
        res.kind, res.auto_apply = "nochange", True
        res.summary = "Enough breaks and downtime already." + ((" " + " ".join(res.attention)) if res.attention else "")
        return res
    for t, st, n in added:
        res.changes.append(f"Added '{t}' {fmt_time(st)}-{fmt_time(st + n)} (recovery).")
    res.days, res.before = {date: day}, {date: work.original(date)}
    res.reasons = ["adds break/downtime blocks"]
    res.auto_apply = False
    res.summary = ("Recovery proposal: " + ", ".join(f"{t} {fmt_time(st)}-{fmt_time(st + n)}" for t, st, n in added) + ". " +
                   (" ".join(res.attention) + " " if res.attention else "") + "Needs your OK. Reply 'ok' to apply.")
    return res
