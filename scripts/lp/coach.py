"""The coaching layer: notice patterns that work against you and say so, kindly, once in a while. Never act.

Where `learning.py` learns *how you work* so planning fits you, this module looks for *recurring unhelpful patterns* so life
improves, not just the calendar:

    deferred      the same task keeps slipping to another day                (procrastination, the headline case)
    avoid_hard    the important things slip more often than the easy ones    (doing easy things first)
    goal_drift    a goal fell well short of its weekly target, repeatedly
    goal_idle     a goal has had no session for a while and none is planned
    milestone     a milestone is overdue or cannot be met at the current weekly target
    rest          breaks / downtime / evening stop missed on most recent days, or no light day for two weeks
    overplanning  you finish well under half of what you plan, week after week
    inbox_due     something due soon is not on any day yet
    (+ the rate-limited learning proposals from learning.py: chronic overrun, best time, ...)
and the opposite, `wins`: something finally done after slipping, a goal on target, estimates getting better.

How it avoids being a nag (research notes in DECISIONS.md):
  * Observation + options, never an instruction and never a silent change. Every nudge ends with things you *could* do.
  * An escalation ladder, then silence: a nudge is shown at most 3 times, at least 7 days apart (gentle, concrete, then a clear
    decision: do it, schedule it, or drop it), and then it stops until you say otherwise.
  * Hard caps (`coach_per_week`, default 3 across everything), `dismiss` (forever), `snooze` (N days), per-pattern switches,
    and a global `coaching: off` in learning.md.
  * Balanced with wins; no scores, streaks or grades; patterns are about the plan, never about you as a person.
  * Needs enough evidence (3+ slips on different days, 2 weeks in a row, 4 of 7 days), so one bad day never triggers anything.
Nothing is stored beyond a tiny count of how many times each nudge was shown (`.lifeplan/learning-state.json`).
"""
import datetime as dt
import hashlib
import re

from . import goals as G
from . import learning as L
from . import wellbeing as W
from .model import Day
from .recurrence import WEEKDAYS
from .util import fmt_time

PATTERNS = {
    "deferred": "a task keeps getting pushed to another day",
    "avoid_hard": "the important things slip more than the easy ones",
    "goal_drift": "a goal falls well short of its weekly target week after week",
    "goal_idle": "a goal has had no session for a while and none is planned",
    "milestone": "a milestone is overdue or unreachable at the current pace",
    "rest": "breaks, downtime or the evening stop keep getting skipped",
    "overplanning": "you plan much more than you finish",
    "inbox_due": "something due soon is not on any day yet",
}
MAX_SHOWN, GAP_DAYS, DEFAULT_CAP = 3, 7, 3
LOOKBACK = 21
SKIP_CATS = {"meal", "sleep", "break", "rest", "relax", "downtime", "lunch", "walk"}


class Nudge:
    def __init__(self, key, pattern, text, options, severity=2, evidence=""):
        self.key, self.pattern, self.text, self.options, self.severity, self.evidence = key, pattern, text, options, severity, evidence
        self.id = hashlib.sha1(key.encode()).hexdigest()[:6]

    def render(self, with_options=True):
        out = f"[{self.id}] {self.text}" + (f" ({self.evidence})" if self.evidence else "")
        if with_options and self.options:
            out += "\n    You could: " + "  /  ".join(f"({chr(97 + i)}) {o}" for i, o in enumerate(self.options))
        return out


# ------------------------------------------------------------------ settings
class CoachSettings:
    def __init__(self, vault):
        cfg = L.Settings(vault)
        st = str(cfg.fm.get("coaching", "off" if not cfg.exists else "ask")).strip().lower()
        self.state = st if st in ("on", "off", "ask") else "off"
        pats = cfg.fm.get("coach") if isinstance(cfg.fm.get("coach"), dict) else {}
        self.patterns = {k: str(pats.get(k, "on")).strip().lower() not in ("off", "false", "no") for k in PATTERNS}
        try:
            self.cap = max(0, int(cfg.fm.get("coach_per_week", DEFAULT_CAP)))
        except (TypeError, ValueError):
            self.cap = DEFAULT_CAP

    @property
    def active(self):
        return self.state == "on"

    def on(self, pattern):
        return self.active and self.patterns.get(pattern, False)


# ------------------------------------------------------------------ helpers
def _norm(t):
    return re.sub(r"\s+", " ", t.lower().strip())


def _thash(t):
    return hashlib.sha1(_norm(t).encode()).hexdigest()[:8]


def _days(vault, lo, hi):
    """[(date, Day)] real notes with lo <= date <= hi."""
    out = []
    for f in vault.day_files():
        d = Day.load(f)
        if not d.sample and lo <= d.date <= hi:
            out.append((d.date, d))
    return out


def _ago(today, d):
    n = (today - d).days
    return "today" if n == 0 else ("yesterday" if n == 1 else f"{n} days ago")


def _best_window(vault):
    w = vault.profile.energy_windows("high")
    return f"{fmt_time(w[0][0])}-{fmt_time(w[0][1])}" if w else "your best time of day"


# ------------------------------------------------------------------ detectors
def _slips(vault, today):
    """{normalised title: {"title", "slipped": set(dates), "done": set(dates), "first": date}} over the lookback window."""
    by = {}
    for d, day in _days(vault, today - dt.timedelta(days=LOOKBACK), today):
        for b in day.blocks:
            if b.tier == "ANCHOR" or b.category.lower() in SKIP_CATS or b.extra.get("goal") or b.category == "goal":
                continue
            e = by.setdefault(_norm(b.title), {"title": b.title, "slipped": set(), "done": set(), "due": None})
            if b.due:
                e["due"] = b.due[0]
            if b.status in ("moved", "skipped") or (b.status == "planned" and d < today):
                e["slipped"].add(d)
            elif b.status == "done":
                e["done"].add(d)
    return by


def det_deferred(vault, today, ladder):
    out = []
    for key, e in _slips(vault, today).items():
        sl = sorted(e["slipped"])
        due = e.get("due")
        close = due is not None and due <= today + dt.timedelta(days=3)   # a hard deadline lowers the bar: 2 slips are enough
        if len(sl) < (2 if close else 3) or any(d >= sl[0] for d in e["done"]):
            continue
        n = ladder.get(f"deferred:{_thash(e['title'])}", {}).get("n", 0)
        first, days = sl[0], (today - sl[0]).days
        text = f"'{e['title']}' has slipped on {len(sl)} different days and has not been done since it first slipped {_ago(today, first)}."
        if due is not None:
            left = (due - today).days
            text += (f" It has a hard deadline of {due.strftime('%a %d %b')} and that has passed." if left < 0 else
                     f" It has a hard deadline of {due.strftime('%a %d %b')} ({'today' if left == 0 else 'in ' + str(left) + ' day' + ('s' if left != 1 else '')}): after that it cannot slip again.")
        if n == 0:
            opts = ["name the very first 10-minute step and I will plan only that step",
                    "pick a fixed time and I will protect it",
                    "tell me what makes it hard (boring, unclear, big, waiting on someone) and I will adjust the plan"]
        elif n == 1:
            opts = ["split it: the smallest piece (10-15 min) becomes the task",
                    f"put it first thing in your best window ({_best_window(vault)}) before anything else can bump it",
                    "decide now: drop it or hand it off"]
        else:
            text += " I will stop bringing it up after this."
            opts = ["schedule it at a time you choose, as a fixed slot", "take it off the list for good (no guilt: a task that never gets done is a decision too)",
                    "leave it, you know best"]
        out.append(Nudge(f"deferred:{_thash(e['title'])}", "deferred", text, opts, 3, f"slipped {', '.join(d.strftime('%a %d') for d in sl[-4:])}"))
    return out


def det_avoid_hard(vault, today, ladder):
    hi, lo = [], []
    for d, day in _days(vault, today - dt.timedelta(days=28), today - dt.timedelta(days=1)):
        for b in day.blocks:
            if b.tier == "ANCHOR" or b.category.lower() in SKIP_CATS or b.status == "planned":
                continue
            (hi if b.priority <= 2 else lo if b.priority >= 4 else []).append(b.status in ("moved", "skipped"))
    if len(hi) < 5 or len(lo) < 5:
        return []
    rh, rl = sum(hi) / len(hi), sum(lo) / len(lo)
    if rh - rl < 0.25 or rh < 0.4:
        return []
    return [Nudge("avoid_hard", "avoid_hard",
                  f"Your important things (priority 1-2) slip {round(100 * rh)}% of the time, the low-priority ones only {round(100 * rl)}%. That is a very common pattern: easy things get done first.",
                  [f"make the one most important thing the first block of the day, in {_best_window(vault)}",
                   "plan fewer small things until the important one is done", "tell me which important item is the real blocker"],
                  2, f"{len(hi)} high and {len(lo)} low priority blocks, last 4 weeks")]


def _last_weeks(today, n):
    m = G.monday_of(today)
    return [m - dt.timedelta(days=7 * k) for k in range(n, 0, -1)]


def det_goal_drift(vault, today, ladder):
    out = []
    for g in vault.goals:
        if not g.active:
            continue
        ws = [m for m in _last_weeks(today, 2) if g.in_period(m) and g.in_period(m + dt.timedelta(days=4))]
        if len(ws) < 2:
            continue
        pr = [G.progress(vault, g, m) for m in ws]
        if all(p["target"] and p["done"] < 0.5 * p["target"] for p in pr):
            out.append(Nudge(f"goal_drift:{_thash(g.title)}", "goal_drift",
                             f"Goal '{g.title}' got under half of its weekly target two weeks in a row ({G._h(pr[0]['done'])} then {G._h(pr[1]['done'])} of {G._h(pr[1]['target'])}).",
                             ["lower the target to what is realistic (an honest target beats a missed one)", "shrink the sessions (30 min counts) and keep them daily",
                              f"fix one slot per week in {_best_window(vault)} that nothing else can take", "pause the goal for now, on purpose"],
                             3, "last two full weeks"))
    return out


def det_goal_idle(vault, today, ladder):
    out = []
    for g in vault.goals:
        if not g.active or not g.in_period(today):
            continue
        lo = today - dt.timedelta(days=10)
        last = None
        planned_ahead = False
        for d, day in _days(vault, lo, today + dt.timedelta(days=7)):
            for b in day.blocks:
                if b.extra.get("goal") == g.title:
                    if b.status == "done" and d <= today:
                        last = max(last or d, d)
                    if b.status == "planned" and d >= today:
                        planned_ahead = True
        if last is None and not planned_ahead and g.start and (today - g.start).days >= 10:
            out.append(Nudge(f"goal_idle:{_thash(g.title)}", "goal_idle",
                             f"Goal '{g.title}' has had no session in the last 10 days and none is planned this week.",
                             ["let me reserve this week's sessions (`week` proposal; you approve)", "make the goal smaller or pause it", "tell me if it is no longer a goal"],
                             2, ""))
    return out


def det_milestone(vault, today, ladder):
    out = []
    for g in vault.goals:
        if not g.active:
            continue
        for ms in g.milestones:
            if ms.done or not ms.due:
                continue
            if ms.due < today:
                out.append(Nudge(f"milestone:{_thash(g.title + ms.title)}", "milestone", f"Milestone '{ms.title}' of '{g.title}' was due {ms.due.isoformat()} and is not marked done.",
                                 ["mark it done if it is", "set a new realistic date", "drop or shrink the milestone"], 3, ""))
            elif ms.est:
                weeks = max(1 / 7, (ms.due - today).days / 7)
                if ms.est > g.weekly * weeks:
                    out.append(Nudge(f"milestone:{_thash(g.title + ms.title)}", "milestone",
                                     f"Milestone '{ms.title}' ({ms.due.isoformat()}) needs {G._h(ms.est)} but '{g.title}' only gets {G._h(int(g.weekly * weeks))} until then at the current weekly target.",
                                     ["raise the weekly target for a few weeks", "move the date", "cut the scope of the milestone"], 3, ""))
    return out


def det_rest(vault, today, ladder):
    out = []
    ws = W.Settings(vault.profile)
    if not ws.on:
        return out
    counts, n = {}, 0
    for d, day in _days(vault, today - dt.timedelta(days=7), today - dt.timedelta(days=1)):
        if not day.blocks:
            continue
        n += 1
        for code in {w.code for w in W.check_day(day, vault.profile_for(d, day))}:
            counts[code] = counts.get(code, 0) + 1
    msgs = {"low-downtime": ("downtime", "Real downtime was below your floor on {k} of the last {n} days.",
                             ["protect one downtime block each evening (I will put it in the plan)", "lower the floor if it is unrealistic right now"]),
            "no-break": ("breaks", "Long stretches of demanding work had no break on {k} of the last {n} days.",
                         ["accept the breathers I propose (`wellbeing --apply`)", "try 5-minute breaks tied to something that already happens"]),
            "late-work": ("evening", "Demanding work ran past your evening stop on {k} of the last {n} days.",
                          ["move the heaviest block earlier", "take the evening stop as a hard edge for a week and see how the next morning feels"]),
            "heavy-day": ("heavy", "{k} of the last {n} days were heavier than your heavy-day limit.",
                          ["move one demanding block to the lightest day", "mark a day `crunch: true` only when it is a deliberate sprint"])}
    for code, k in counts.items():
        if code in msgs and n >= 4 and k >= max(3, round(0.55 * n)):
            slug, text, opts = msgs[code]
            out.append(Nudge(f"rest:{slug}", "rest", text.format(k=k, n=n), opts, 2, "last 7 days"))
    lights = [W.check_week(vault, m) for m in _last_weeks(today, 2)]
    if len(lights) == 2 and all(any(w.code == "no-light-day" for w in wl) for wl in lights):
        out.append(Nudge("rest:no-light-day", "rest", "Neither of the last two weeks had a lighter day.",
                         ["pick one day next week to keep at half load, and I will plan around it", "tell me if every day is genuinely needed"], 2, "last 2 weeks"))
    return out


def det_overplanning(vault, today, ladder):
    k = d_ = 0
    days = _days(vault, today - dt.timedelta(days=7), today - dt.timedelta(days=1))
    for d, day in days:
        fl = [b for b in day.blocks if b.tier != "ANCHOR" and b.category.lower() not in SKIP_CATS]
        k += sum(1 for b in fl if b.status == "done")
        d_ += len(fl)
    if d_ >= 12 and k / d_ < 0.5:
        return [Nudge("overplanning", "overplanning",
                      f"Over the last week you finished or logged as done {k} of {d_} flexible blocks ({round(100 * k / d_)}%): either plans are bigger than the days, or finished things are not being logged.",
                      ["plan about a third less and pick three must-dos a day", "keep the plan, but tell me when things get done so the picture is true", "look at which kind of block never happens (see the weekly review)"],
                      2, "last 7 days")]
    return []


def det_inbox_due(vault, today, ladder):
    out = []
    planned = set()
    for d, day in _days(vault, today, today + dt.timedelta(days=14)):
        planned |= {_norm(b.title) for b in day.blocks if b.status == "planned"}
    for it in vault.open_inbox():
        try:
            due = dt.date.fromisoformat(it.due[:10]) if it.due else None
        except ValueError:
            due = None
        if due and due <= today + dt.timedelta(days=3) and _norm(it.title) not in planned and not any(_norm(it.title) in p for p in planned):
            when = "is overdue" if due < today else ("is due today" if due == today else f"is due {due.strftime('%a %d %b')}")
            out.append(Nudge(f"inbox_due:{_thash(it.title)}", "inbox_due", f"'{it.title}' {when} and is not on any day yet.",
                             ["let me schedule it now (`schedule`: I propose, you approve)", "tell me if it is no longer needed"], 3, ""))
    return out


DETECTORS = {"deferred": det_deferred, "avoid_hard": det_avoid_hard, "goal_drift": det_goal_drift, "goal_idle": det_goal_idle,
             "milestone": det_milestone, "rest": det_rest, "overplanning": det_overplanning, "inbox_due": det_inbox_due}


# ------------------------------------------------------------------ state: ladder, snooze, dismissed
def _ladder(vault):
    return L._state(vault.root).get("coach", {})


def _dismissed_ids(vault):
    return {cid for verb, cid, _ in L.read_choices(vault.root) if verb == "dismiss"}


def detect(vault, today=None):
    """All current nudges that the switches allow (before rate limits), most important first."""
    cs = CoachSettings(vault)
    today = today or dt.date.today()
    if not cs.active:
        return []
    lad = _ladder(vault)
    out = []
    for name, fn in DETECTORS.items():
        if cs.on(name):
            out += fn(vault, today, lad)
    gone = _dismissed_ids(vault)
    out = [n for n in out if n.id not in gone]
    out.sort(key=lambda n: (-n.severity, n.key))
    return out


def _eligible(n, lad, today, honour_gap=True):
    e = lad.get(n.key, {})
    if e.get("n", 0) >= MAX_SHOWN:
        return False
    if e.get("snooze_until") and dt.date.fromisoformat(e["snooze_until"]) >= today:
        return False
    if honour_gap and e.get("last") and (today - dt.date.fromisoformat(e["last"])).days < GAP_DAYS:
        return False
    return True


def digest(vault, today=None, mark=True, limit=None):
    """What to bring up now: nudges plus rate-limited learning proposals, capped by `coach_per_week` over a rolling week.
    mark=True records that they were shown (advances the ladder); mark=False is a peek (for the always-visible overview)."""
    cs = CoachSettings(vault)
    today = today or dt.date.today()
    if not (cs.active or L.Settings(vault).active):
        return []
    st = L._state(vault.root)
    lad = st.get("coach", {})
    recent = sum(1 for e in lad.values() if e.get("last") and (today - dt.date.fromisoformat(e["last"])).days < 7)
    cap = (limit if limit is not None else cs.cap) - (recent if mark else 0)
    items = [n for n in detect(vault, today) if _eligible(n, lad, today, honour_gap=mark)][:max(0, cap)]
    if mark and items:
        for n in items:
            e = lad.setdefault(n.key, {"n": 0})
            e["n"], e["last"] = e.get("n", 0) + 1, today.isoformat()
        st["coach"] = lad
        L._save_state(vault.root, st)
    return items


def snooze(vault, nid, days=14, today=None):
    today = today or dt.date.today()
    n = next((x for x in detect(vault, today) if x.id == nid), None)
    key = n.key if n else None
    st = L._state(vault.root)
    lad = st.setdefault("coach", {})
    if key is None:
        key = next((k for k in lad if hashlib.sha1(k.encode()).hexdigest()[:6] == nid), None)
    if key is None:
        return f"{nid}: not found"
    lad.setdefault(key, {"n": 0})["snooze_until"] = (today + dt.timedelta(days=days)).isoformat()
    L._save_state(vault.root, st)
    return f"{nid}: snoozed for {days} days."


def dismiss(vault, nid, today=None):
    today = today or dt.date.today()
    n = next((x for x in detect(vault, today) if x.id == nid), None)
    if n is None:
        return f"{nid}: not found"
    items = [x for x in L.read_choices(vault.root) if x[1] != nid]
    items.append(("dismiss", nid, {"key": n.key, "on": today.isoformat()}))
    L._write_choices(vault.root, items)
    return f"{nid}: dismissed. I will not raise it again."


# ------------------------------------------------------------------ wins
def wins(vault, today=None):
    cs = CoachSettings(vault)
    today = today or dt.date.today()
    if not cs.active:
        return []
    out = []
    week_ago = today - dt.timedelta(days=7)
    for key, e in _slips(vault, today).items():
        sl, dn = sorted(e["slipped"]), sorted(e["done"])
        if len(sl) >= 3 and dn and dn[-1] > sl[0] and dn[-1] >= week_ago and not any(d > dn[-1] for d in sl):
            out.append(f"You finally did '{e['title']}' after it slipped {len(sl)} times. That one was sitting on you.")
    for g in vault.goals:
        if not g.active:
            continue
        ws = _last_weeks(today, 3)
        pr = [G.progress(vault, g, m) for m in ws if g.in_period(m)]
        if len(pr) == 3 and all(p["target"] and p["done"] >= p["target"] for p in pr):
            out.append(f"Goal '{g.title}' reached its target in each of the last three weeks.")
        elif pr and pr[-1]["target"] and pr[-1]["done"] >= pr[-1]["target"]:
            out.append(f"Goal '{g.title}' hit its target last week ({G._h(pr[-1]['done'])}).")
    if L.Settings(vault).on("durations"):
        eff = L.load_effects(vault)
        for i in L.analyse(vault, L.current_rows(vault, today), today):
            if i.kind in ("trend", "working"):
                out.append(i.text)
    return out[:3]


# ------------------------------------------------------------------ surfaces
def weekly_section(vault, today=None, mark=True):
    """Markdown lines for the weekly review: what I am noticing (with options), what is going well. [] when everything is off."""
    today = today or dt.date.today()
    cs = CoachSettings(vault)
    if not cs.active and not L.Settings(vault).active:
        return []
    lines = []
    if mark and L.Settings(vault).active:
        L.refresh(vault, today)
    items = digest(vault, today, mark=mark)
    props = L.surface(vault, today, mark=mark) if L.Settings(vault).active else []
    if items or props:
        lines += ["", "## What I'm noticing (you decide; nothing changes unless you say so)", ""]
        for n in items:
            lines.append(f"- {n.text}" + (f" _({n.evidence})_" if n.evidence else ""))
            lines += [f"  - ({chr(97 + i)}) {o}" for i, o in enumerate(n.options)]
            lines.append(f"  - `scripts/lifeplan coach snooze {n.id}` · `coach dismiss {n.id}`")
        for i in props:
            lines.append(f"- {i.text} _({i.confidence} confidence; {i.evidence})_")
            if i.advice:
                lines.append(f"  - {i.advice}")
            lines.append(f"  - `scripts/lifeplan learn accept {i.id}` · `learn dismiss {i.id}`")
    w = wins(vault, today)
    if w:
        lines += ["", "## Going well", ""] + [f"- {x}" for x in w]
    return lines


def overview_lines(vault, today=None):
    """At most one calm line for Today.md (a peek: it does not advance the ladder)."""
    today = today or dt.date.today()
    try:
        items = digest(vault, today, mark=False, limit=1)
    except Exception:
        return []
    return [f"💭 {n.text} Options are in your weekly review (`scripts/lifeplan coach`)." for n in items]


def _record(vault, nudges, today):
    st = L._state(vault.root)
    lad = st.setdefault("coach", {})
    for n in nudges:
        e = lad.setdefault(n.key, {"n": 0})
        e["n"], e["last"] = e.get("n", 0) + 1, today.isoformat()
    L._save_state(vault.root, st)


def checkin_question(vault, date, mark=False):
    """A single check-in question about the strongest slipping task, or None. It obeys the same limits as every other
    surface (7 days apart, 3 mentions, weekly cap, snooze/dismiss); with mark=True the mention is recorded."""
    cs = CoachSettings(vault)
    lad = _ladder(vault)
    recent = sum(1 for e in lad.values() if e.get("last") and 0 <= (date - dt.date.fromisoformat(e["last"])).days < 7)
    if recent >= cs.cap:
        return None
    for n in detect(vault, date):
        if n.pattern == "deferred" and _eligible(n, lad, date, honour_gap=True):
            m = re.match(r"'(.*?)' has slipped", n.text)
            if m:
                if mark:
                    _record(vault, [n], date)
                return f"'{m.group(1)}' keeps slipping. What is the smallest first step, or should it come off the list?"
    return None


def status(vault, today=None):
    cs = CoachSettings(vault)
    today = today or dt.date.today()
    if not cs.active:
        return f"Coaching: {cs.state.upper()} (nothing is analysed; turn on with `scripts/lifeplan coach on`)"
    return (f"Coaching: ON  ·  patterns on: {', '.join(k for k, v in cs.patterns.items() if v) or 'none'}  ·  at most {cs.cap} things per week, "
            f"each at most {MAX_SHOWN} times\n" + "Right now I notice: " + (str(len(detect(vault, today))) + " thing(s)" if detect(vault, today) else "nothing worth raising"))
