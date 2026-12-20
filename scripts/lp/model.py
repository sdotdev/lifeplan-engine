"""Vault model: profile, commitments, inbox, daily notes (blocks), config, stats."""
import copy
import datetime as dt
import os
import re

from .recurrence import (Commitment, WEEKDAYS, applies_on, find_cycles,
                         parse_commitments, parse_days)
from .util import (DAY, fmt_time, is_todo, parse_duration, parse_time, parse_time_ranges,
                   parse_yaml, split_frontmatter)

TIERS = ("ANCHOR", "FLEXIBLE", "DROPPABLE")
STATUSES = ("planned", "done", "skipped", "moved")
ACTIVE = ("planned", "done")  # statuses that occupy time
FIELD_ORDER = ("tier", "travel_buffer", "status", "location", "category",
               "with", "actual", "note")
BLOCK_KEYS = set(FIELD_ORDER) | {"priority", "energy", "after", "prep", "buffer_after", "return_buffer", "min_chunk", "part", "due", "min", "must"}
BLOCK_RE = re.compile(r"^- (\d{1,2}:\d{2})-(\d{1,2}:\d{2}) \| (.*)$")
# a child block: the same line, indented under its parent ("a block inside a block", e.g. classes inside school)
CHILD_RE = re.compile(r"^([ \t]+)- (\d{1,2}:\d{2})-(\d{1,2}:\d{2}) \| (.*)$")
TIER_RANK = {"ANCHOR": 3, "FLEXIBLE": 2, "DROPPABLE": 1}
BREAK_CATEGORIES = {"break", "rest", "relax", "lunch", "meal", "downtime", "walk"}


class Block:
    def __init__(self, start, end, title, tier="FLEXIBLE", travel_buffer=0,
                 status="planned", **extra):
        self.start, self.end, self.title = start, end, title
        self.tier, self.travel_buffer, self.status = tier, travel_buffer, status
        self.extra = {k: v for k, v in extra.items() if v not in (None, "")}
        self.children = []              # child blocks (times are absolute; they travel with the parent)
        self._orig_start = start        # where the parent was when loaded: children shift by (start - this)
        self._tier_set = True           # children: was tier= written on the line (else it inherits)
        self._has_travel = False

    # --- accessors -------------------------------------------------------
    location = property(lambda s: s.extra.get("location", ""))
    category = property(lambda s: s.extra.get("category", ""))
    with_ = property(lambda s: s.extra.get("with", ""))

    @property
    def priority(self):
        try:
            return int(self.extra.get("priority", 3))
        except (TypeError, ValueError):
            return 3

    @property
    def due(self):
        """Hard deadline `due=YYYY-MM-DD[ HH:MM]` as (date, minutes|None), or None. The block's own day is the soft plan."""
        from .util import parse_due
        return parse_due(self.extra.get("due"))

    @property
    def return_buffer(self):
        try:
            return int(self.extra.get("return_buffer", 0))
        except (TypeError, ValueError):
            return 0

    @property
    def buffer_after(self):
        try:
            return int(self.extra.get("buffer_after", 0))
        except (TypeError, ValueError):
            return 0

    @property
    def actual(self):
        a = self.extra.get("actual")
        if a and re.fullmatch(r"\d{1,2}:\d{2}-\d{1,2}:\d{2}", a):
            s, e = a.split("-")
            return parse_time(s), parse_time(e)
        return None

    @property
    def eff_start(self):
        return self.actual[0] if self.actual else self.start

    @property
    def eff_end(self):
        return self.actual[1] if self.actual else self.end

    @property
    def duration(self):
        return self.end - self.start

    @property
    def active(self):
        return self.status in ACTIVE

    def copy(self):
        return copy.deepcopy(self)

    def leaves(self):
        """The work/rest segments a container is made of, for the recovery checks: its active children
        (with their own category, else the parent's) plus any part of the parent not covered by a child.
        A skipped child leaves its span empty. A block without children is its own single leaf."""
        if not self.children:
            return [self]
        out, covered = [], []
        for c in self.children:
            covered.append((c.start, c.end))
            if c.active:
                lf = Block(c.start, c.end, c.title, self.tier, 0, c.status, **{
                    **{k: v for k, v in self.extra.items() if k in ("location", "with")}, **c.extra,
                    "category": c.category or self.category})
                out.append(lf)
        t = self.start
        for a, b in sorted(covered) + [(self.end, self.end)]:
            if a > t:
                out.append(Block(t, a, self.title, self.tier, 0, self.status, **{k: v for k, v in self.extra.items()}))
            t = max(t, b)
        out.sort(key=lambda x: (x.start, x.end))
        if out:
            out[0].travel_buffer = self.travel_buffer
            out[-1].extra["buffer_after"] = self.buffer_after
        return out

    def child_line(self, delta=0, indent="  "):
        parts = [self.title]
        if self._tier_set:
            parts.append(f"tier={self.tier}")
        parts.append(f"status={self.status}")
        for k in FIELD_ORDER[3:]:
            if k in self.extra:
                parts.append(f"{k}={self.extra[k]}")
        for k, v in self.extra.items():
            if k not in FIELD_ORDER:
                parts.append(f"{k}={v}")
        return f"{indent}- {fmt_time(self.start + delta)}-{fmt_time(self.end + delta)} | " + " | ".join(parts)

    def key(self):
        return (self.title, self.start)

    # --- (de)serialisation ----------------------------------------------
    def to_line(self):
        parts = [self.title, f"tier={self.tier}",
                 f"travel_buffer={self.travel_buffer}", f"status={self.status}"]
        for k in FIELD_ORDER[3:]:
            if k in self.extra:
                parts.append(f"{k}={self.extra[k]}")
        for k, v in self.extra.items():
            if k not in FIELD_ORDER:
                parts.append(f"{k}={v}")
        return f"- {fmt_time(self.start)}-{fmt_time(self.end)} | " + " | ".join(parts)

    @classmethod
    def from_line(cls, line):
        m = BLOCK_RE.match(line.strip())
        if not m:
            raise ValueError(f"not a block line: {line!r}")
        start, end = parse_time(m.group(1)), parse_time(m.group(2))
        segs = [s.strip() for s in m.group(3).split(" | ")]
        title, kv = segs[0], {}
        for s in segs[1:]:
            if "=" in s:
                k, v = s.split("=", 1)
                kv[k.strip()] = v.strip()
        tier = kv.pop("tier", "FLEXIBLE")
        tb = kv.pop("travel_buffer", "0")
        status = kv.pop("status", "planned")
        try:
            tb = int(tb)
        except ValueError:
            tb = -1
        return cls(start, end, title, tier, tb, status, **kv)

    def __repr__(self):
        return f"<{self.to_line()}>"


class Day:
    """A daily note. Keeps original text so prose survives rewrites."""

    def __init__(self, date, lines=None, path=None):
        self.date = date  # datetime.date
        self.path = path
        self.lines = lines if lines is not None else [
            "---", f"date: {date.isoformat()}", "type: daily", "---", "",
            f"# {date.isoformat()}", "", "## Blocks", ""]
        self.blocks = []
        self.parse_errors = []
        self._parse()

    def _parse(self):
        self.blocks = []
        parent, child_indent = None, None
        for i, ln in enumerate(self.lines):
            if ln.startswith("- ") and BLOCK_RE.match(ln.strip()):
                try:
                    parent = Block.from_line(ln)
                    self.blocks.append(parent)
                except ValueError as e:
                    parent = None
                    self.parse_errors.append((i + 1, str(e)))
                child_indent = None
            elif re.match(r"^- \d{1,2}:\d{2}-", ln):
                parent = None
                self.parse_errors.append((i + 1, f"unparseable block line: {ln}"))
            elif CHILD_RE.match(ln):
                m = CHILD_RE.match(ln)
                if parent is None:
                    self.parse_errors.append((i + 1, f"indented block line with no parent block above it: {ln.strip()}"))
                    continue
                if child_indent is None:
                    child_indent = m.group(1)
                if m.group(1) != child_indent:
                    self.parse_errors.append((i + 1, "blocks nest one level only (children of children are not supported): "
                                              + ln.strip()))
                    continue
                try:
                    ch = Block.from_line(ln.strip())
                except ValueError as e:
                    self.parse_errors.append((i + 1, str(e)))
                    continue
                ch._tier_set = "| tier=" in ln
                ch._has_travel = "| travel_buffer=" in ln
                if not ch._tier_set:
                    ch.tier = parent.tier
                parent.children.append(ch)
            elif ln.strip():
                parent = None
        self.front, _ = split_frontmatter("\n".join(self.lines))

    @classmethod
    def load(cls, path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        d = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(path))
        date = dt.date.fromisoformat(d.group(1)) if d else dt.date.today()
        return cls(date, text.split("\n"), path)

    @classmethod
    def from_text(cls, text, date=None):
        fm, _ = split_frontmatter(text)
        if date is None:
            date = dt.date.fromisoformat(str(fm.get("date", dt.date.today())))
        return cls(date, text.split("\n"))

    def copy(self):
        d = Day(self.date, list(self.lines), self.path)
        return d

    @property
    def sample(self):
        return bool(self.front.get("sample"))

    def active_blocks(self):
        return sorted((b for b in self.blocks if b.active), key=lambda b: (b.eff_start, b.eff_end))

    def set_blocks(self, blocks):
        """Replace all block lines with `blocks` (sorted), preserving prose."""
        blocks = sorted(blocks, key=lambda b: (b.start, b.end, b.title))
        out, placed, i = [], False, 0
        for ln in self.lines:
            if (ln.startswith("- ") and BLOCK_RE.match(ln.strip())) or CHILD_RE.match(ln):
                if not placed:
                    out.extend(self._block_lines(blocks))
                    placed = True
                continue
            out.append(ln)
        if not placed:
            if not any(l.strip() == "## Blocks" for l in out):
                out += ["", "## Blocks", ""]
            idx = max(i for i, l in enumerate(out) if l.strip() == "## Blocks") + 1
            while idx < len(out) and not out[idx].strip():
                idx += 1
            out[idx:idx] = self._block_lines(blocks)
        self.lines = out
        self._parse()

    @staticmethod
    def _block_lines(blocks):
        """Each block line followed by its (indented) children, which move with a parent that was moved."""
        out = []
        for b in blocks:
            out.append(b.to_line())
            delta = b.start - b._orig_start
            out.extend(c.child_line(delta) for c in sorted(b.children, key=lambda c: (c.start, c.end)))
        return out

    def add_changes(self, entries):
        if not entries:
            return
        if not any(l.strip() == "## Changes" for l in self.lines):
            while self.lines and not self.lines[-1].strip():
                self.lines.pop()
            self.lines += ["", "## Changes", ""]
        idx = max(i for i, l in enumerate(self.lines) if l.strip() == "## Changes") + 1
        # insert after the last existing entry of the section
        j = idx
        while j < len(self.lines) and not self.lines[j].startswith("## "):
            j += 1
        while j > idx and not self.lines[j - 1].strip():
            j -= 1
        self.lines[j:j] = [f"- {e}" for e in entries]

    def section(self, name):
        """Lines of a '## name' section."""
        out, on = [], False
        for ln in self.lines:
            if ln.startswith("## "):
                on = ln[3:].strip().lower() == name.lower()
                continue
            if on:
                out.append(ln)
        return out

    def all_day(self):
        """[(title, {key: value})] from the '## All day' section (multi-day events, travel days, holidays)."""
        out = []
        for ln in self.section("All day"):
            m = re.match(r"^- (.*)$", ln.strip())
            if m:
                segs = [x.strip() for x in m.group(1).split(" | ")]
                out.append((segs[0], dict(x.split("=", 1) for x in segs[1:] if "=" in x)))
        return out

    def set_all_day(self, entries):
        if not entries:
            return
        while self.lines and not self.lines[-1].strip():
            self.lines.pop()
        self.lines += ["", "## All day", ""] + ["- " + " | ".join([t] + [f"{k}={v}" for k, v in kv.items()]) for t, kv in entries]

    def checkin(self):
        """Return (question, answer) from the '## Check-in' section."""
        q = a = None
        for ln in self.section("Check-in"):
            m = re.match(r"^- Q:\s*(.*)$", ln.strip())
            if m:
                q = m.group(1)
            m = re.match(r"^- A:\s*(.*)$", ln.strip())
            if m:
                a = m.group(1)
        return q, a

    def set_checkin(self, question):
        if not any(l.strip() == "## Check-in" for l in self.lines):
            while self.lines and not self.lines[-1].strip():
                self.lines.pop()
            self.lines += ["", "## Check-in", ""]
        idx = max(i for i, l in enumerate(self.lines) if l.strip() == "## Check-in") + 1
        self.lines.insert(idx, f"- Q: {question}")
        self.lines.insert(idx + 1, "- A: ")

    def text(self):
        return "\n".join(self.lines).rstrip("\n") + "\n"

    def save(self, path=None):
        path = path or self.path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.text())
        self.path = path


class Profile:
    DEFAULTS = {"wake": "07:00", "sleep": "23:00", "min_sleep_hours": 7,
                "home_location": "home", "default_travel_minutes": 20}

    def __init__(self, fm=None):
        self.fm = fm or {}
        self.todo = sorted(k for k, v in self.fm.items() if is_todo(v))
        self.warnings = []
        self._over = {}        # per-day overrides: wake, sleep (minutes)
        self.extra_busy = []   # (start, end, location) the day cannot use: blocked ranges, overnight carry-in

    def derive(self, wake=None, sleep=None, busy=()):
        """A copy for one specific day (partial days, late nights, blocked ranges, overnight carry-in)."""
        p = Profile(self.fm)
        p.warnings, p.todo = self.warnings, self.todo
        p._over = dict(self._over)
        if wake is not None:
            p._over["wake"] = wake
        if sleep is not None:
            p._over["sleep_raw"] = sleep
        p.extra_busy = list(self.extra_busy) + list(busy)
        for k in ("learned_windows", "learned_focus", "learned_goal_window", "learned_light_days"):
            if hasattr(self, k):
                setattr(p, k, getattr(self, k))
        return p

    def _get(self, key):
        v = self.fm.get(key)
        if v in (None, "") or is_todo(v):
            if key in ("wake", "sleep"):
                self.warnings.append(f"profile '{key}' is TODO; using default {self.DEFAULTS[key]}")
            return self.DEFAULTS[key]
        return v

    @property
    def wake(self):
        if "wake" in self._over:
            return self._over["wake"]
        try:
            return parse_time(self._get("wake"))
        except ValueError:
            return parse_time(self.DEFAULTS["wake"])

    @property
    def sleep(self):
        """Bedtime in minutes after midnight of the waking day. A bedtime earlier than the wake time
        means after midnight, so it is > 1440 (e.g. "01:00" -> 1500)."""
        if "sleep_raw" in self._over:
            s = self._over["sleep_raw"]
        else:
            try:
                s = parse_time(self._get("sleep"))
            except ValueError:
                s = parse_time(self.DEFAULTS["sleep"])
        if s <= self.wake:
            s += DAY
        return s

    @property
    def min_sleep(self):
        v = self._get("min_sleep_hours")
        try:
            return int(float(v) * 60)
        except (TypeError, ValueError):
            return 7 * 60

    @property
    def morning_buffer(self):
        v = self.fm.get("morning_buffer_minutes")
        return v if isinstance(v, int) else 60

    @property
    def home(self):
        return str(self._get("home_location"))

    def peak_ranges(self):
        v = self.fm.get("peak_hours")
        if not v or is_todo(v):
            return []
        try:
            return parse_time_ranges(v)
        except ValueError:
            return []

    def travel(self, a, b, at=None):
        """Minutes to get from place a to place b. A matrix entry is `25` or `25/40` (off-peak/peak,
        peak = profile `peak_hours`). `at` is the departure time; without it the slower value is used."""
        if not a or not b or a == b:
            return 0
        t = self.fm.get("travel_minutes")
        val = None
        if isinstance(t, dict):
            for k in (f"{a}~{b}", f"{b}~{a}"):
                if k in t:
                    val = t[k]
                    break
        if val is None:
            d = self.fm.get("default_travel_minutes")
            return d if isinstance(d, int) else self.DEFAULTS["default_travel_minutes"]
        return self.pick_travel(val, at)

    def pick_travel(self, val, at=None):
        if isinstance(val, int):
            return val
        m = re.fullmatch(r"\s*(\d+)\s*/\s*(\d+)\s*", str(val))
        if not m:
            return self.DEFAULTS["default_travel_minutes"]
        off, peak = int(m.group(1)), int(m.group(2))
        if at is None:
            return max(off, peak)
        at = at % DAY
        return peak if any(s_ <= at < e_ for s_, e_ in self.peak_ranges()) else off

    def energy_windows(self, level):
        """[(start, end)] where energy is `high` or `low`: from energy_high / energy_low, else derived from energy_peak."""
        learned = getattr(self, "learned_windows", {}).get(level)
        if learned:                  # a window the person approved from the learning layer (learning/choices.md) wins
            return list(learned)
        v = self.fm.get(f"energy_{level}")
        if v and not is_todo(v):
            try:
                return parse_time_ranges(v)
            except ValueError:
                return []
        if level == "high":
            peak = self.fm.get("energy_peak")
            names = peak if isinstance(peak, list) else ([peak] if isinstance(peak, str) else [])
            table = {"morning": (360, 720), "afternoon": (720, 1020), "evening": (1020, 1320)}
            return [table[str(n).lower()] for n in names if str(n).lower() in table]
        return []


def resolve_locations(profile, blocks):
    """Effective location of each block (in order of eff_start). No location = home;
    `location=any` = portable task, happens wherever you already are."""
    out, last = {}, profile.home
    for b in sorted((x for x in blocks if x.end > x.start), key=lambda x: (x.eff_start, x.eff_end)):
        loc = b.location
        if loc.lower() in ("any", "*"):
            loc = last
        elif not loc:
            loc = profile.home
        out[id(b)] = loc
        if b.active:
            last = loc
    return out


class InboxItem:
    def __init__(self, title, kv, done=False, line=""):
        self.title, self.kv, self.done, self.line = title, kv, done, line

    @property
    def duration(self):
        try:
            return parse_duration(self.kv.get("duration", 30))[1]
        except ValueError:
            return 30

    @property
    def min_duration(self):
        try:
            return parse_duration(self.kv.get("duration", 30))[0]
        except ValueError:
            return 30

    @property
    def priority(self):
        try:
            return int(self.kv.get("priority", 3))
        except ValueError:
            return 3

    @property
    def category(self):
        return self.kv.get("category", "")

    @property
    def due(self):
        return self.kv.get("due", "")

    def to_line(self):
        parts = [self.title] + [f"{k}={v}" for k, v in self.kv.items()]
        return f"- [{'x' if self.done else ' '}] " + " | ".join(parts)


class Vault:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.profile = Profile(self._fm("profile.md"))
        self.config = self._fm("config.md")
        self.stats_fm = self._fm("stats.md")
        self.commitments = self._load_commitments()
        self.inbox = self._load_inbox()
        self.goals, self.goal_errors = self._load_goals()
        from . import learning  # local import: learning imports model
        self.learned = learning.load_effects(self)
        learning.apply_to_profile(self.profile, self.learned)

    def p(self, *parts):
        return os.path.join(self.root, *parts)

    def _fm(self, name):
        path = self.p(name)
        if not os.path.exists(path):
            return {}
        with open(path, encoding="utf-8") as f:
            return split_frontmatter(f.read())[0]

    # --- commitments / inbox --------------------------------------------
    def _load_commitments(self):
        path = self.p("commitments.md")
        self.offs, self.commitment_errors = [], []
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            out, self.offs, self.commitment_errors = parse_commitments(f.read())
        for cyc in find_cycles(out):
            self.commitment_errors.append((0, "unless= forms a loop: " + " -> ".join(cyc)))
        # `travel=10` on a commitment means 10 minutes each way between home and its location
        tm = self.profile.fm.get("travel_minutes")
        if not isinstance(tm, dict):
            tm = {}
            self.profile.fm["travel_minutes"] = tm
        for c in out:
            loc, tv = c.kv.get("location", ""), c.kv.get("travel", "")
            if loc and tv.isdigit() and loc != self.profile.home:
                tm.setdefault(f"{self.profile.home}~{loc}", int(tv))
        return out

    def commitments_on(self, date):
        return [c for c in self.commitments if applies_on(c, date, self.commitments, self.offs)]

    def _load_inbox(self):
        path, out = self.p("inbox.md"), []
        if not os.path.exists(path):
            return out
        with open(path, encoding="utf-8") as f:
            self.inbox_lines = f.read().split("\n")
        for ln in self.inbox_lines:
            m = re.match(r"^- \[( |x)\] (.*)$", ln.strip())
            if not m:
                continue
            segs = [s.strip() for s in m.group(2).split(" | ")]
            kv = dict(s.split("=", 1) for s in segs[1:] if "=" in s)
            out.append(InboxItem(segs[0], kv, m.group(1) == "x", ln))
        return out

    def _load_goals(self):
        from .goals import parse_goals  # local import: goals imports model
        path = self.p("goals.md")
        if not os.path.exists(path):
            return [], []
        with open(path, encoding="utf-8") as f:
            return parse_goals(f.read())

    def open_inbox(self):
        return [i for i in self.inbox if not i.done]

    # --- stats ------------------------------------------------------------
    def multiplier(self, category):
        pad = self.learned.pad(category)          # a padding the person approved (learning layer) wins over the raw average
        if pad is not None:
            return pad
        m = self.stats_fm.get("estimate_multiplier")
        if isinstance(m, dict) and category in m:
            try:
                return float(m[category])
            except (TypeError, ValueError):
                return 1.0
        return 1.0

    # --- per-day profile (partial days, late nights, blocked ranges, overnight carry-in) -------
    def profile_for(self, date, day=None):
        """The profile as it applies to one date. A daily note may override `wake`, `sleep` and list
        `blocked: 13:00-17:00,19:00-20:00` (unavailable time). Blocks that run past midnight on the
        previous day occupy the start of this one."""
        if isinstance(date, Day):
            day, date = date, date.date
        if isinstance(date, str):
            date = dt.date.fromisoformat(date)
        if day is None:
            day = self.load_day_if_exists(date)
        fm = day.front if day is not None else {}
        wake = sleep = None
        busy = []
        try:
            if fm.get("wake") not in (None, ""):
                wake = parse_time(fm["wake"])
            if fm.get("sleep") not in (None, ""):
                sleep = parse_time(fm["sleep"])
            if fm.get("blocked") not in (None, ""):
                busy += [(a, b, "") for a, b in parse_time_ranges(fm["blocked"])]
        except ValueError:
            pass  # reported by the validator
        prev = date - dt.timedelta(days=1)
        if self.has_day(prev):
            for b in Day.load(self.day_path(prev)).blocks:
                if b.active and b.eff_end > DAY:
                    busy.append((0, b.eff_end - DAY, b.location))
        else:   # no note yet: an overnight commitment from the day before still occupies the small hours
            for c in self.commitments_on(prev):
                for s_, e_ in c.windows:
                    if c.kind == "fixed" and e_ > DAY:
                        busy.append((0, e_ - DAY, c.kv.get("location", "")))
        if wake is None and sleep is None and not busy:
            return self.profile
        return self.profile.derive(wake, sleep, busy)

    def load_day_if_exists(self, date):
        return Day.load(self.day_path(date)) if self.has_day(date) else None

    # --- days -------------------------------------------------------------
    def day_path(self, date):
        return self.p("daily", f"{date.isoformat()}.md")

    def has_day(self, date):
        return os.path.exists(self.day_path(date))

    def load_day(self, date):
        if self.has_day(date):
            return Day.load(self.day_path(date))
        return self.generate_day(date)

    def generate_day(self, date):
        """A fresh day built from recurring commitments (ANCHOR unless tier says otherwise);
        all-day entries go in `## All day`; habits ('any' windows) are placed in free time
        (not on `mode=away` days); `prep=N` adds a prep block before a commitment."""
        from .planner import find_slot, fix_travel_buffers, occupancy  # local import: planner imports model
        d = Day(date)
        prof = self.profile_for(date, d)
        blocks, habits, allday = [], [], []
        drop = ("unless", "nth", "weeks", "every", "anchor", "monthday", "on", "from", "until", "except",
                "window", "duration", "travel", "prep", "mode", "min_chunk")
        for c in self.commitments_on(date):
            kv = {k: v for k, v in c.kv.items() if k not in drop}
            if c.kind == "allday":
                allday.append((c.title, {"mode": c.kv.get("mode", "info"), **{k: v for k, v in kv.items() if k == "note"}}))
                continue
            tier = kv.pop("tier", "ANCHOR")
            explicit = "travel_buffer" in kv
            tb = int(kv.pop("travel_buffer", 0) or 0)
            if c.kind == "habit":
                habits.append((c, tier if "tier" in c.kv else "FLEXIBLE", kv))
                continue
            for s_, e_ in c.windows:
                b = Block(s_, e_, c.title, tier, tb, "planned", **kv)
                b._explicit_buffer = explicit
                for cs, ce, ct, ckv in c.children:
                    if s_ <= cs and ce <= e_:
                        ch = Block(cs, ce, ct, ckv.get("tier", tier), 0, ckv.get("status", "planned"),
                                   **{k: v for k, v in ckv.items() if k not in ("tier", "status")})
                        ch._tier_set = "tier" in ckv
                        b.children.append(ch)
                blocks.append(b)
                prep = int(c.kv.get("prep", 0) or 0)
                if prep > 0 and s_ - prep >= prof.wake:
                    pk = {k: v for k, v in kv.items() if k in ("location", "with")}
                    blocks.append(Block(s_ - prep, s_, f"Prep: {c.title}", "FLEXIBLE", 0, "planned", category="prep", **pk))
        away = any(kv.get("mode") == "away" for _, kv in allday)
        locs = resolve_locations(prof, blocks)
        prev, prev_end = prof.home, prof.wake
        for b in sorted(blocks, key=lambda b: b.start):
            loc = locs[id(b)]
            if loc != prev and not getattr(b, "_explicit_buffer", False) and b.tier == "ANCHOR":
                b.travel_buffer = prof.travel(prev, loc, prev_end)
            prev, prev_end = loc, b.end
        for c, tier, kv in ([] if away else habits):
            lo, hi = c.windows[0]
            dur = int(c.kv["duration"])
            kv = {k: v for k, v in kv.items() if k != "travel_buffer"}
            hloc = kv.get("location", "any")      # one value for searching AND for the block ('' = home, absent = any)
            t = find_slot(prof, occupancy(prof, blocks), dur, lo, min(hi, prof.sleep), hloc,
                          rb=int(kv.get("return_buffer", 0) or 0), ba=int(kv.get("buffer_after", 0) or 0))
            if t is not None:
                blocks.append(Block(t, t + dur, c.title, tier, 0, "planned", **{**kv, "location": hloc}))
        fix_travel_buffers(prof, blocks, 0)
        d.set_blocks(blocks)
        d.set_all_day(allday)
        d.path = self.day_path(date)
        return d

    def day_files(self):
        dd = self.p("daily")
        if not os.path.isdir(dd):
            return []
        return sorted(os.path.join(dd, f) for f in os.listdir(dd)
                      if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", f))

    # --- history (previous versions, for the anchors-unmoved check) -------
    def history_dir(self):
        return self.p(".lifeplan", "history")

    def latest_history(self, date):
        hd = self.history_dir()
        if not os.path.isdir(hd):
            return None
        files = sorted(f for f in os.listdir(hd) if f.startswith(date.isoformat() + "."))
        return os.path.join(hd, files[-1]) if files else None

    def snapshot(self, day):
        """Save the on-disk version of a day before overwriting it."""
        if not day.path or not os.path.exists(day.path):
            return None
        hd = self.history_dir()
        os.makedirs(hd, exist_ok=True)
        n = len([f for f in os.listdir(hd) if f.startswith(day.date.isoformat() + ".")]) + 1
        dest = os.path.join(hd, f"{day.date.isoformat()}.{n:03d}.md")
        with open(day.path, encoding="utf-8") as f, open(dest, "w", encoding="utf-8") as g:
            g.write(f.read())
        return dest
