"""Recurring commitments: the schedule rules behind commitments.md (stdlib only).

One line per commitment:

    - <days> <windows> | <Title> | key=value | key=value ...

  days     Mon,Wed | Mon-Fri | Weekdays | Weekends | Daily | (omit when using on= / every= / monthday=)
  windows  08:15-09:45  or several:  08:15-09:45,18:00-19:00   or  any  (a flexible habit, see below)

Schedule keys (all must hold: they are ANDed):
  nth=1,3        which occurrence of the weekday in the month (1..5, -1 = last)
  weeks=even|odd ISO week parity
  every=2w|3d    every N weeks / days, counted from anchor=YYYY-MM-DD (required)
  monthday=1,15,last
  on=DATE[,DATE|A..B]     specific dates or date ranges
  from=DATE until=DATE    active period (inclusive)
  except=DATE[,A..B]      skip these dates
  unless=Title[;Title]    does not apply on days when that commitment applies (so one replaces the other)

Other keys: tier, location, travel (minutes each way, learned as Home~location), travel_buffer, category, with, note.
All-day / multi-day: `- allday | Conference | on=2026-03-14..2026-03-16 | mode=away` (mode=away also suppresses habits).
Habits: `- Mon,Wed,Fri any | Gym | duration=60 | window=16:00-20:00 | tier=FLEXIBLE` are placed in free time on the day.
Closed periods: `- off 2026-12-20..2027-01-05 | Winter break | applies=Lecture;Seminar`  (omit applies= for everything).
Nesting: indented lines directly under a fixed commitment are blocks INSIDE it (classes and breaks inside a school day):
    - Mon-Fri 08:30-15:30 | School | location=School | category=class
      - 08:30-09:30 | Maths | category=class
      - 10:30-10:50 | Break | category=break
  Children give absolute times inside the parent's window, share its place and travel, and may set category/tier/note.
Lines inside ``` fences, headings and prose are ignored. A title starting with TODO is an unfilled placeholder.
"""
import datetime as dt
import re

from .util import fmt_time, parse_time

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SCHEDULE_KEYS = {"nth", "weeks", "every", "anchor", "monthday", "on", "from", "until", "except", "unless"}
KNOWN_KEYS = SCHEDULE_KEYS | {"tier", "location", "travel", "travel_buffer", "category", "with", "note",
                              "duration", "window", "status", "priority", "energy", "prep", "buffer_after",
                              "mode", "after", "min_chunk", "return_buffer"}
WINDOW = r"\d{1,2}:\d{2}-\d{1,2}:\d{2}"
LINE_RE = re.compile(rf"^- (?:(?P<days>[A-Za-z,\-]+)\s+)?(?P<wins>{WINDOW}(?:,{WINDOW})*|any|allday)\s+\|\s+(?P<rest>.*)$")
CHILD_LINE_RE = re.compile(rf"^[ \t]+- (?P<a>\d{{1,2}}:\d{{2}})-(?P<b>\d{{1,2}}:\d{{2}}) \|\s*(?P<rest>.*)$")
OFF_RE = re.compile(r"^- off\s+(?P<dates>[\d\-.,]+)\s+\|\s+(?P<rest>.*)$")


class RecurrenceError(ValueError):
    pass


def parse_days(spec):
    spec = spec.strip()
    low = spec.lower()
    if low == "daily":
        return set(WEEKDAYS)
    if low == "weekdays":
        return set(WEEKDAYS[:5])
    if low == "weekends":
        return set(WEEKDAYS[5:])
    out = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = (x.strip()[:3].title() for x in part.split("-", 1))
            if a not in WEEKDAYS or b not in WEEKDAYS:
                raise RecurrenceError(f"bad day range {part!r}")
            i, j = WEEKDAYS.index(a), WEEKDAYS.index(b)
            out |= {WEEKDAYS[(i + k) % 7] for k in range(((j - i) % 7) + 1)}
        else:
            d = part[:3].title()
            if d not in WEEKDAYS:
                raise RecurrenceError(f"unknown day {part!r}")
            out.add(d)
    return out


def parse_date(s):
    try:
        return dt.date.fromisoformat(s.strip())
    except ValueError:
        raise RecurrenceError(f"bad date {s!r} (use YYYY-MM-DD)")


def parse_ranges(spec):
    """'2026-03-14,2026-04-01..2026-04-05' -> [(date, date), ...]"""
    out = []
    for part in str(spec).split(","):
        part = part.strip()
        if not part:
            continue
        if ".." in part:
            a, b = part.split("..", 1)
            a, b = parse_date(a), parse_date(b)
            if b < a:
                raise RecurrenceError(f"range ends before it starts: {part!r}")
            out.append((a, b))
        else:
            d = parse_date(part)
            out.append((d, d))
    return out


def in_ranges(date, ranges):
    return any(a <= date <= b for a, b in ranges)


def nth_of_month(date):
    """(n from start, n from end as negative) of this weekday in its month."""
    n = (date.day - 1) // 7 + 1
    last = (date + dt.timedelta(days=7)).month != date.month
    return n, (-1 if last else None)


class Rule:
    def __init__(self, days=None):
        self.days = days            # set of weekday names or None
        self.nth = None             # set of ints
        self.parity = None          # 0 even / 1 odd
        self.every = None           # (n, 'd'|'w')
        self.anchor = None
        self.monthday = None        # set of ints / 'last'
        self.on = None              # ranges
        self.from_ = self.until = None
        self.except_ = []

    @property
    def has_selector(self):
        return any(x is not None for x in (self.days, self.nth, self.parity, self.every, self.monthday, self.on))

    def matches(self, date):
        if self.from_ and date < self.from_:
            return False
        if self.until and date > self.until:
            return False
        if in_ranges(date, self.except_):
            return False
        if self.on is not None and not in_ranges(date, self.on):
            return False
        if self.days is not None and WEEKDAYS[date.weekday()] not in self.days:
            return False
        if self.nth is not None:
            n, last = nth_of_month(date)
            if n not in self.nth and not (last is not None and -1 in self.nth):
                return False
        if self.parity is not None and date.isocalendar()[1] % 2 != self.parity:
            return False
        if self.every is not None:
            n, unit = self.every
            if unit == "d":
                if (date - self.anchor).days % n:
                    return False
            else:
                monday = self.anchor - dt.timedelta(days=self.anchor.weekday())
                if ((date - monday).days // 7) % n:
                    return False
        if self.monthday is not None:
            last = (date + dt.timedelta(days=1)).month != date.month
            if date.day not in self.monthday and not ("last" in self.monthday and last):
                return False
        return True


class Commitment:
    def __init__(self, title, windows, rule, kv, line_no=0, kind="fixed"):
        self.title, self.windows, self.rule, self.kv = title, windows, rule, kv
        self.line_no, self.kind = line_no, kind
        self.children = []          # [(start, end, title, kv)] blocks inside this commitment
        self.unless = [t.strip() for t in kv.get("unless", "").split(";") if t.strip()]

    @property
    def start(self):  # first window, for simple callers
        return self.windows[0][0] if self.windows else None

    @property
    def end(self):
        return self.windows[0][1] if self.windows else None


class Off:
    def __init__(self, ranges, label, applies=None, line_no=0):
        self.ranges, self.label, self.applies, self.line_no = ranges, label, applies, line_no

    def covers(self, date, title):
        return in_ranges(date, self.ranges) and (self.applies is None or title in self.applies)


def _build_rule(days_spec, kv):
    r = Rule(parse_days(days_spec) if days_spec else None)
    if "nth" in kv:
        try:
            r.nth = {int(x) for x in kv["nth"].split(",") if x.strip()}
        except ValueError:
            raise RecurrenceError(f"bad nth={kv['nth']!r}")
        if not r.nth or any(n == 0 or n < -1 or n > 5 for n in r.nth):
            raise RecurrenceError("nth must be 1..5 or -1 (last)")
        if r.days is None:
            raise RecurrenceError("nth needs days, e.g. 'Sun ... nth=1,3'")
    if "weeks" in kv:
        w = kv["weeks"].strip().lower()
        if w not in ("even", "odd"):
            raise RecurrenceError("weeks must be even or odd (ISO week number)")
        r.parity = 0 if w == "even" else 1
    if "every" in kv:
        m = re.fullmatch(r"(\d+)([dw])", kv["every"].strip().lower())
        if not m or int(m.group(1)) < 1:
            raise RecurrenceError("every must look like 2w or 3d")
        r.every = (int(m.group(1)), m.group(2))
        if "anchor" not in kv:
            raise RecurrenceError("every= needs anchor=YYYY-MM-DD (the first occurrence)")
        r.anchor = parse_date(kv["anchor"])
    if "monthday" in kv:
        vals = set()
        for x in kv["monthday"].split(","):
            x = x.strip().lower()
            if x == "last":
                vals.add("last")
            elif x.isdigit() and 1 <= int(x) <= 31:
                vals.add(int(x))
            else:
                raise RecurrenceError(f"bad monthday {x!r}")
        r.monthday = vals
    if "on" in kv:
        r.on = parse_ranges(kv["on"])
    if "from" in kv:
        r.from_ = parse_date(kv["from"])
    if "until" in kv:
        r.until = parse_date(kv["until"])
    if r.from_ and r.until and r.until < r.from_:
        raise RecurrenceError("until is before from")
    if "except" in kv:
        r.except_ = parse_ranges(kv["except"])
    if not r.has_selector:
        raise RecurrenceError("no schedule: give days (Mon,Wed / Daily) or on= / every= / monthday=")
    return r


def parse_commitments(text):
    """Return (commitments, offs, errors). errors = [(line_no, message)]."""
    commitments, offs, errors = [], [], []
    fenced = False
    last = None
    for i, raw in enumerate(text.split("\n"), 1):
        line = raw.strip()
        if line.startswith("```"):
            fenced = not fenced
            continue
        mc = None if fenced else CHILD_LINE_RE.match(raw)
        if mc:
            try:
                if last is None or last.kind != "fixed":
                    raise RecurrenceError("an indented child block needs a fixed commitment (with times) directly above it")
                segs = [x.strip() for x in mc.group("rest").split(" | ")]
                kv = dict(x.split("=", 1) for x in segs[1:] if "=" in x)
                kv = {k.strip(): v.strip() for k, v in kv.items()}
                bad = sorted(set(kv) - {"tier", "category", "note", "with", "priority", "energy", "status"})
                if bad:
                    raise RecurrenceError(f"child blocks can only set tier, category, note, with, priority, energy (not {', '.join(bad)}); "
                                          "place, travel and schedule come from the parent")
                s_, e_ = parse_time(mc.group("a")), parse_time(mc.group("b"))
                if e_ <= s_:
                    raise RecurrenceError("child ends before it starts")
                if not any(w0 <= s_ and e_ <= w1 for w0, w1 in last.windows):
                    raise RecurrenceError(f"child {mc.group('a')}-{mc.group('b')} is outside '{last.title}' {', '.join(f'{a}-{b}' for a, b in [(fmt_time(w0), fmt_time(w1)) for w0, w1 in last.windows])}")
                for (s2, e2, t2, _) in last.children:
                    if s_ < e2 and s2 < e_:
                        raise RecurrenceError(f"child '{segs[0]}' overlaps '{t2}' inside '{last.title}'")
                last.children.append((s_, e_, segs[0], kv))
            except (RecurrenceError, ValueError) as e:
                errors.append((i, f"{e}: {line[:80]}"))
            continue
        if line and not line.startswith("- "):
            last = None if not line.startswith("#") else last
        if fenced or not line.startswith("- "):
            continue
        m_off = OFF_RE.match(line)
        m = LINE_RE.match(line)
        if line.startswith("- "):
            last = None
        if not (m_off or m):
            if re.match(r"^- \[[ x]\]", line):
                continue
            errors.append((i, f"cannot read commitment line: {line[:80]}"))
            continue
        try:
            if m_off:
                segs = [s.strip() for s in m_off.group("rest").split(" | ")]
                kv = dict(s.split("=", 1) for s in segs[1:] if "=" in s)
                if segs[0].upper().startswith("TODO"):
                    continue
                applies = {t.strip() for t in kv.get("applies", "").split(";") if t.strip()} or None
                offs.append(Off(parse_ranges(m_off.group("dates")), segs[0], applies, i))
                continue
            segs = [s.strip() for s in m.group("rest").split(" | ")]
            title = segs[0]
            if title.upper().startswith("TODO"):
                continue
            kv = {}
            for s in segs[1:]:
                if "=" in s:
                    k, v = s.split("=", 1)
                    kv[k.strip()] = v.strip()
            if "tz" in kv or "timezone" in kv:
                raise RecurrenceError("timezones are not supported: write the time as it is on your wall clock where you "
                                      "will be that day (put the trip in an `allday | ... | mode=away` entry)")
            unknown = sorted(set(kv) - KNOWN_KEYS)
            if unknown:
                raise RecurrenceError(f"unknown key(s) {', '.join(unknown)} (typo? known: {', '.join(sorted(KNOWN_KEYS))})")
            wins = m.group("wins")
            if wins == "allday":
                if kv.get("mode", "info") not in ("info", "away"):
                    raise RecurrenceError("mode must be info or away")
                commitments.append(Commitment(title, [], _build_rule(m.group("days"), kv), kv, i, "allday"))
                continue
            if wins == "any":
                if "duration" not in kv or "window" not in kv:
                    raise RecurrenceError("a flexible habit ('any') needs duration=MIN and window=HH:MM-HH:MM")
                a, b = kv["window"].split("-")
                windows = [(parse_time(a), parse_time(b))]
                kind = "habit"
                int(kv["duration"])
            else:
                windows = []
                for w in wins.split(","):
                    a, b = w.split("-")
                    s_, e_ = parse_time(a), parse_time(b)
                    if e_ <= s_:
                        raise RecurrenceError(f"window {w} ends before it starts")
                    windows.append((s_, e_))
                kind = "fixed"
            commitments.append(Commitment(title, windows, _build_rule(m.group("days"), kv), kv, i, kind))
            last = commitments[-1]
        except (RecurrenceError, ValueError) as e:
            errors.append((i, f"{e}: {line[:80]}"))
    # unless targets must exist
    titles = {c.title for c in commitments}
    for c in commitments:
        for u in c.unless:
            if u not in titles:
                errors.append((c.line_no, f"'{c.title}' says unless={u}, but no commitment has that title"))
    return commitments, offs, errors


def applies_on(c, date, commitments, offs, _stack=()):
    """Does commitment c happen on `date`? Honours off periods and unless= (replacement)."""
    if not c.rule.matches(date):
        return False
    if any(o.covers(date, c.title) for o in offs):
        return False
    for u in c.unless:
        if u in _stack or u == c.title:
            continue  # cycle: reported by the lint, ignored here
        for t in commitments:
            if t.title == u and applies_on(t, date, commitments, offs, _stack + (c.title,)):
                return False
    return True


def find_cycles(commitments):
    graph = {}
    for c in commitments:
        graph.setdefault(c.title, set()).update(c.unless)
    cycles, state = [], {}

    def dfs(n, path):
        state[n] = 1
        for m in graph.get(n, ()):
            if state.get(m) == 1:
                cycles.append(path[path.index(m):] + [m] if m in path else [n, m])
            elif state.get(m) is None:
                dfs(m, path + [m])
        state[n] = 2
    for n in list(graph):
        if state.get(n) is None:
            dfs(n, [n])
    return cycles
