"""Vault model: profile, commitments, inbox, daily notes (blocks), config, stats."""
import copy
import datetime as dt
import os
import re

from .recurrence import (Commitment, WEEKDAYS, applies_on, find_cycles,
                         parse_commitments, parse_days)
from .util import (DAY, fmt_time, is_todo, parse_time, parse_yaml,
                   split_frontmatter)

TIERS = ("ANCHOR", "FLEXIBLE", "DROPPABLE")
STATUSES = ("planned", "done", "skipped", "moved")
ACTIVE = ("planned", "done")  # statuses that occupy time
FIELD_ORDER = ("tier", "travel_buffer", "status", "location", "category",
               "with", "actual", "note")
BLOCK_RE = re.compile(r"^- (\d{1,2}:\d{2})-(\d{1,2}:\d{2}) \| (.*)$")


class Block:
    def __init__(self, start, end, title, tier="FLEXIBLE", travel_buffer=0,
                 status="planned", **extra):
        self.start, self.end, self.title = start, end, title
        self.tier, self.travel_buffer, self.status = tier, travel_buffer, status
        self.extra = {k: v for k, v in extra.items() if v not in (None, "")}

    # --- accessors -------------------------------------------------------
    location = property(lambda s: s.extra.get("location", ""))
    category = property(lambda s: s.extra.get("category", ""))
    with_ = property(lambda s: s.extra.get("with", ""))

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
        for i, ln in enumerate(self.lines):
            if ln.startswith("- ") and BLOCK_RE.match(ln.strip()):
                try:
                    self.blocks.append(Block.from_line(ln))
                except ValueError as e:
                    self.parse_errors.append((i + 1, str(e)))
            elif re.match(r"^- \d{1,2}:\d{2}-", ln):
                self.parse_errors.append((i + 1, f"unparseable block line: {ln}"))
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
            if ln.startswith("- ") and BLOCK_RE.match(ln.strip()):
                if not placed:
                    out.extend(b.to_line() for b in blocks)
                    placed = True
                continue
            out.append(ln)
        if not placed:
            if not any(l.strip() == "## Blocks" for l in out):
                out += ["", "## Blocks", ""]
            idx = max(i for i, l in enumerate(out) if l.strip() == "## Blocks") + 1
            while idx < len(out) and not out[idx].strip():
                idx += 1
            out[idx:idx] = [b.to_line() for b in blocks]
        self.lines = out
        self._parse()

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

    def _get(self, key):
        v = self.fm.get(key)
        if v in (None, "") or is_todo(v):
            if key in ("wake", "sleep"):
                self.warnings.append(f"profile '{key}' is TODO; using default {self.DEFAULTS[key]}")
            return self.DEFAULTS[key]
        return v

    @property
    def wake(self):
        try:
            return parse_time(self._get("wake"))
        except ValueError:
            return parse_time(self.DEFAULTS["wake"])

    @property
    def sleep(self):
        """Bedtime in minutes after midnight of the *waking* day (<= 1440)."""
        try:
            s = parse_time(self._get("sleep"))
        except ValueError:
            s = parse_time(self.DEFAULTS["sleep"])
        if s <= self.wake:  # e.g. 00:30 -> treat as past midnight, cap at day end
            s = DAY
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

    def travel(self, a, b):
        if not a or not b or a == b:
            return 0
        t = self.fm.get("travel_minutes")
        if isinstance(t, dict):
            for k in (f"{a}~{b}", f"{b}~{a}"):
                if k in t and isinstance(t[k], int):
                    return t[k]
        d = self.fm.get("default_travel_minutes")
        return d if isinstance(d, int) else self.DEFAULTS["default_travel_minutes"]


class InboxItem:
    def __init__(self, title, kv, done=False, line=""):
        self.title, self.kv, self.done, self.line = title, kv, done, line

    @property
    def duration(self):
        try:
            return int(self.kv.get("duration", 30))
        except ValueError:
            return 30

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

    def open_inbox(self):
        return [i for i in self.inbox if not i.done]

    # --- stats ------------------------------------------------------------
    def multiplier(self, category):
        m = self.stats_fm.get("estimate_multiplier")
        if isinstance(m, dict) and category in m:
            try:
                return float(m[category])
            except (TypeError, ValueError):
                return 1.0
        return 1.0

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
        habits ('any' windows) are then placed in free time."""
        from .planner import find_slot, occupancy, fix_travel_buffers  # local import: planner imports model
        d = Day(date)
        blocks, habits = [], []
        for c in self.commitments_on(date):
            kv = dict(c.kv)
            for k in ("unless", "nth", "weeks", "every", "anchor", "monthday", "on", "from", "until", "except",
                      "window", "duration", "travel"):
                kv.pop(k, None)
            tier = kv.pop("tier", "ANCHOR")
            explicit = "travel_buffer" in kv
            tb = int(kv.pop("travel_buffer", 0) or 0)
            if c.kind == "habit":
                habits.append((c, tier if "tier" in c.kv else "FLEXIBLE", kv))
                continue
            for s_, e_ in c.windows:
                b = Block(s_, e_, c.title, tier, tb, "planned", **kv)
                b._explicit_buffer = explicit
                blocks.append(b)
        # anchors without an explicit buffer get the travel time from the previous located block
        prev = self.profile.home
        for b in sorted(blocks, key=lambda b: b.start):
            if b.location:
                if b.location != prev and not getattr(b, "_explicit_buffer", False):
                    b.travel_buffer = self.profile.travel(prev, b.location)
                prev = b.location
        for c, tier, kv in habits:
            lo, hi = c.windows[0]
            dur = int(c.kv["duration"])
            kv = {k: v for k, v in kv.items() if k != "tier"}
            kv.pop("travel_buffer", None)
            t = find_slot(self.profile, occupancy(self.profile, blocks), dur, lo, min(hi, self.profile.sleep),
                          kv.get("location", ""))
            if t is not None:
                blocks.append(Block(t, t + dur, c.title, tier, 0, "planned", **kv))
        fix_travel_buffers(self.profile, blocks, 0)
        d.set_blocks(blocks)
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
