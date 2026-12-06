"""The learning layer: the engine learns how YOU work, transparently, and only ever proposes.

Pipeline (all of it plain text inside the vault, nothing leaves it):

    daily notes  --observe-->  learning/ledger/YYYY-MM.md   (what is recorded: one readable line per block / day)
    ledger       --analyse-->  learning/insights.md         (patterns, each with its evidence and a confidence)
    you say yes  --accept---->  learning/choices.md         (the ONLY thing that changes planning; delete a line to undo)
    choices      --effects--->  padding, best-time windows, goal windows, light days (read by planner / goals)

Rules this module lives by (see skill/rules/learning.md and DECISIONS.md):
  * Consent first: `learning.md` is the one place; `learning: on|off|ask`, per-signal switches, retention. Off/ask = nothing is
    recorded and nothing learned is applied. Nothing is collected that is not visible as text in the vault.
  * Data minimisation: categories, never titles (unless `titles: on`); never notes, people, places, check-in answers.
  * Proposals only: an insight changes nothing until it is accepted. Accepting never touches anchors, sleep or the invariants;
    learning only changes the *inputs* the planner already takes (estimates, preferred windows).
  * Honest statistics: minimum samples, recent data only, medians/percentiles, a confidence label, and a data-quality warning
    when few finished blocks carry an `actual` (people log actuals when things go wrong, which biases overrun numbers).
  * No scores, streaks or grades (they invite gaming); patterns are described, never judged. At most a couple of proposals are
    surfaced per week; a dismissed insight stays dismissed.
"""
import collections
import datetime as dt
import hashlib
import json
import os
import re
import statistics

from .model import Day, Vault
from .util import fmt_time, parse_time, parse_yaml, round_up, split_frontmatter

SIGNALS = collections.OrderedDict([
    ("durations", "planned vs actual minutes per block category (overruns, estimate bias)"),
    ("timing", "time of day (morning/afternoon/evening), how late/early blocks start, gaps before a block, work done earlier that day"),
    ("outcomes", "whether a block ended done, skipped or moved, by category, weekday and time of day"),
    ("energy", "your own ratings: `energy_rating` on a day, `felt=1-5` on a block"),
    ("reasons", "the reason tag you put on a block (`why=interrupted|underestimated|started-late|tired|other`)"),
    ("rhythm", "the wake and bed times you log (`woke`, `slept` in a day's frontmatter) compared with the plan"),
    ("breaks", "whether planned breaks were taken and the longest stretch of demanding work without one"),
    ("goals", "goal / focus sessions: planned vs done, by time of day"),
    ("load", "how full each day is (planned minutes vs waking minutes), by weekday"),
])
WHY_TAGS = ("interrupted", "underestimated", "started-late", "tired", "scope-grew", "waiting", "other")
BANDS = {"morning": (360, 720), "afternoon": (720, 1020), "evening": (1020, 1320)}
DEFAULTS = {"retention_days": 180, "min_samples": 5, "proposals_per_week": 2, "window_days": 84}
LEDGER_DIR = os.path.join("learning", "ledger")
INSIGHTS = os.path.join("learning", "insights.md")
CHOICES = os.path.join("learning", "choices.md")
LEARNING_MD = "learning.md"
STATE_REL = os.path.join(".lifeplan", "learning-state.json")
BREAK_CATS = {"break", "rest", "relax", "downtime", "walk", "lunch"}
NEVER = ["block titles (unless you set `titles: on`)", "the `note=` text of a block", "who you are with (`with=`)",
         "places (`location=`)", "anything written in your profile, commitments, goals or inbox", "your check-in answers",
         "the prose of your daily notes", "anything outside this vault (no app, screen, keyboard, location or sensor tracking exists)"]

INT_FIELDS = {"planned", "actual", "start", "gap", "worked", "booked", "avail", "energy", "felt", "run", "first", "goal"}
FIELD_SIGNAL = {"planned": "durations", "actual": "durations", "at": "timing", "slot": "timing", "start": "timing",
                "gap": "timing", "worked": "timing", "first": "timing", "felt": "energy", "energy": "energy",
                "why": "reasons", "goal": "goals", "woke": "rhythm", "slept": "rhythm", "run": "breaks",
                "booked": "load", "avail": "load"}


# ------------------------------------------------------------------ settings (the consent switchboard)
class Settings:
    def __init__(self, vault_or_root):
        root = vault_or_root.root if hasattr(vault_or_root, "root") else vault_or_root
        self.root = root
        p = os.path.join(root, LEARNING_MD)
        self.exists = os.path.isfile(p)
        fm = {}
        if self.exists:
            with open(p, encoding="utf-8") as f:
                fm = split_frontmatter(f.read())[0]
        self.fm = fm
        st = str(fm.get("learning", "off" if not self.exists else "ask")).strip().lower()
        self.state = st if st in ("on", "off", "ask") else "off"
        sig = fm.get("signals") if isinstance(fm.get("signals"), dict) else {}
        self.signals = {k: str(sig.get(k, "on")).strip().lower() not in ("off", "false", "no") for k in SIGNALS}
        self.titles = str(fm.get("titles", "off")).strip().lower() in ("on", "true", "yes")
        self.retention = self._int("retention_days")
        self.min_n = max(3, self._int("min_samples"))
        self.per_week = self._int("proposals_per_week")
        self.window = self._int("window_days")
        ex = fm.get("exclude_categories")
        items = ex if isinstance(ex, list) else ([x for x in str(ex or "").split(",")] if ex else [])
        self.exclude = {str(x).strip().lower() for x in items if str(x).strip()}

    def _int(self, k):
        try:
            return max(0, int(self.fm.get(k, DEFAULTS[k])))
        except (TypeError, ValueError):
            return DEFAULTS[k]

    @property
    def active(self):
        return self.state == "on"

    def on(self, signal):
        return self.active and self.signals.get(signal, False)


def set_setting(root, key, value, signal=None, section="signals"):
    """Edit one line of learning.md's frontmatter in place (comments and prose are untouched)."""
    p = os.path.join(root, LEARNING_MD)
    if not os.path.isfile(p):
        from .migrations import ROOT
        with open(os.path.join(ROOT, "templates", "learning.md"), encoding="utf-8") as f:
            text = f.read()
    else:
        with open(p, encoding="utf-8", newline="") as f:
            text = f.read()
    lines = text.split("\n")
    end = next(i for i, l in enumerate(lines[1:], 1) if l.strip() == "---")
    if signal:
        sig_i = next((i for i in range(1, end) if lines[i].startswith(section + ":")), None)
        if sig_i is None:
            lines[end:end] = [section + ":", f"  {signal}: {value}"]
        else:
            j = sig_i + 1
            while j < end and lines[j].startswith((" ", "\t")):
                if lines[j].strip().startswith(signal + ":"):
                    lines[j] = re.sub(r":.*$", f": {value}", lines[j], count=1)
                    break
                j += 1
            else:
                lines.insert(j, f"  {signal}: {value}")
    else:
        i = next((i for i in range(1, end) if re.match(rf"^{re.escape(key)}\s*:", lines[i])), None)
        comment = re.search(r"\s+#.*$", lines[i]).group(0) if i is not None and re.search(r"\s+#.*$", lines[i]) else ""
        new = f"{key}: {value}{comment}"
        if i is None:
            lines.insert(end, new)
        else:
            lines[i] = new
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(lines))


# ------------------------------------------------------------------ ledger (what is recorded, in plain text)
def slot_of(minute):
    m = minute % 1440
    for name, (a, b) in BANDS.items():
        if a <= m < b:
            return name
    return "night"


def _num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _day_rows(vault, day, cfg, demanding):
    """[row dicts] for one daily note: one per finished/skipped/moved block, plus one for the day."""
    from . import wellbeing as W
    prof = vault.profile_for(day.date, day)
    ws = W.Settings(prof)
    d = day.date.isoformat()
    dow = day.date.strftime("%a")
    top = [b for b in day.blocks if b.category != "sleep" and b.end > b.start]
    act = sorted((b for b in top if b.active), key=lambda b: (b.eff_start, b.eff_end))
    rows, worked_so_far, prev_end = [], 0, None
    first_start = act[0].eff_start if act else None
    for b in sorted(top, key=lambda b: (b.start, b.end)):
        if b.status == "planned":
            continue
        cat = (b.category or "uncategorised").lower()
        if cat in cfg.exclude:
            continue
        r = {"date": d, "kind": "block", "dow": dow, "cat": cat, "tier": b.tier, "status": b.status}
        r["planned"] = b.duration
        if b.actual:
            r["actual"] = b.actual[1] - b.actual[0]
            r["start"] = b.actual[0] - b.start
        r["at"] = fmt_time(b.eff_start) if b.active else fmt_time(b.start)
        r["slot"] = slot_of(b.eff_start if b.active else b.start)
        if b.active:
            before = [x for x in act if x is not b and x.eff_end <= b.eff_start]
            r["gap"] = max(0, b.eff_start - max((x.eff_end for x in before), default=b.eff_start)) if before else 0
            r["worked"] = sum(x.eff_end - x.eff_start for x in before if x.category.lower() in ws.demanding)
            r["first"] = 1 if first_start is not None and b.eff_start == first_start else 0
        for k in ("felt",):
            v = _num(b.extra.get(k))
            if v is not None and 1 <= v <= 5:
                r[k] = v
        if b.extra.get("why") in WHY_TAGS:
            r["why"] = b.extra["why"]
        if b.extra.get("goal") or cat == "goal":
            r["goal"] = 1
        if cfg.titles:
            r["title"] = b.title.replace("|", "/")
        rows.append(r)
    drow = {"date": d, "kind": "day", "dow": dow}
    avail = prof.sleep - prof.wake
    drow["booked"] = sum(b.duration for b in top)          # what the day was planned to hold, whatever became of it
    drow["avail"] = avail
    e = _num(day.front.get("energy_rating"))
    if e is not None and 1 <= e <= 5:
        drow["energy"] = e
    for k in ("woke", "slept"):
        v = day.front.get(k)
        if v not in (None, ""):
            try:
                parse_time(str(v))
                drow[k] = str(v)
            except ValueError:
                pass
    chains = W.chains(day.blocks, ws)
    drow["run"] = max((b - a for a, b, _ in chains), default=0)
    rows.append(drow)
    return rows


def gate(row, cfg):
    """Drop every field whose signal is off; None if the whole row has nothing left worth keeping."""
    if row["kind"] == "block" and not cfg.on("outcomes") and row["status"] != "done":
        return None
    out = {}
    for k, v in row.items():
        sig = FIELD_SIGNAL.get(k)
        if sig and not cfg.on(sig):
            continue
        out[k] = v
    if row["kind"] == "day" and len(out) <= 3:
        return None
    return out


ORDER = ["date", "kind", "dow", "cat", "tier", "status", "at", "slot", "planned", "actual", "start", "gap", "worked", "first",
         "felt", "why", "goal", "title", "booked", "avail", "energy", "woke", "slept", "run"]


def row_line(r):
    parts = [r["date"], r["kind"]] + [f"{k}={r[k]}" for k in ORDER[2:] if k in r]
    return "- " + " | ".join(parts)


def parse_row(line):
    segs = [s.strip() for s in line[2:].split(" | ")] if line.startswith("- ") else []
    if len(segs) < 2 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", segs[0]) or segs[1] not in ("block", "day"):
        return None
    r = {"date": segs[0], "kind": segs[1]}
    for s in segs[2:]:
        if "=" in s:
            k, v = s.split("=", 1)
            r[k] = (_num(v) if k in INT_FIELDS and _num(v) is not None else v)
    return r


def read_ledger(root):
    d = os.path.join(root, LEDGER_DIR)
    out = []
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            if re.fullmatch(r"\d{4}-\d{2}\.md", fn):
                with open(os.path.join(d, fn), encoding="utf-8") as f:
                    out += [r for r in (parse_row(l.rstrip()) for l in f) if r]
    return out


def write_ledger(root, rows, today):
    d = os.path.join(root, LEDGER_DIR)
    by_month = collections.defaultdict(list)
    for r in rows:
        by_month[r["date"][:7]].append(r)
    if not by_month:
        if os.path.isdir(d):
            for fn in os.listdir(d):
                if re.fullmatch(r"\d{4}-\d{2}\.md", fn):
                    os.remove(os.path.join(d, fn))
        return
    os.makedirs(d, exist_ok=True)
    for fn in os.listdir(d):
        if re.fullmatch(r"\d{4}-\d{2}\.md", fn) and fn[:-3] not in by_month:
            os.remove(os.path.join(d, fn))
    for month, rs in by_month.items():
        rs.sort(key=lambda r: (r["date"], r["kind"] != "day", r.get("at", "")))
        head = ["---", "type: ledger", f"month: {month}", f"updated: {today.isoformat()}", "---", "",
                f"# What lifeplan has recorded: {month}", "",
                "Generated from your daily notes by `scripts/lifeplan learn`. One line per block or day, only the fields you left on in "
                "`learning.md`. This is everything the learning layer knows. Delete any line or the whole folder: it is yours.", ""]
        with open(os.path.join(d, f"{month}.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(head + [row_line(r) for r in rs]) + "\n")


def build_rows(vault, today, cfg=None):
    """Rows for every real daily note before `today`, gated by the switches. Pure: writes nothing."""
    cfg = cfg or Settings(vault)
    keep_from = today - dt.timedelta(days=cfg.retention) if cfg.retention else None
    fresh = []
    for f in vault.day_files():
        day = Day.load(f)
        if day.sample or day.date >= today or (keep_from and day.date < keep_from):
            continue
        for r in _day_rows(vault, day, cfg, None):
            g = gate(r, cfg)
            if g:
                fresh.append(g)
    return fresh


def current_rows(vault, today=None):
    """The ledger if there is one (it also remembers days whose notes were archived), else rows built in memory. [] unless learning is on."""
    cfg = Settings(vault)
    today = today or dt.date.today()
    if not cfg.active:
        return []
    led = read_ledger(vault.root)
    return led if led else build_rows(vault, today, cfg)


def observe(vault, today=None):
    """Rebuild the ledger from the daily notes (idempotent). Returns the rows. Does nothing unless learning is on."""
    cfg = Settings(vault)
    today = today or dt.date.today()
    if not cfg.active:
        return []
    keep_from = today - dt.timedelta(days=cfg.retention) if cfg.retention else None
    fresh = build_rows(vault, today, cfg)
    noted = {r["date"] for r in fresh}
    for f in vault.day_files():
        day = Day.load(f)
        if not day.sample and day.date < today:
            noted.add(day.date.isoformat())
    kept = []
    for r in read_ledger(vault.root):
        if r["date"] in noted or (keep_from and r["date"] < keep_from.isoformat()):
            continue
        g = gate(r, cfg)
        if g and not (r["kind"] == "block" and r["cat"] in cfg.exclude):
            kept.append(g)
    rows = kept + fresh
    write_ledger(vault.root, rows, today)
    return rows


# ------------------------------------------------------------------ statistics helpers
def median(xs):
    return statistics.median(xs)


def pctl(xs, p):
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def conf(n):
    return "low" if n < 8 else ("medium" if n < 15 else "high")


def _span(rows):
    ds = sorted(r["date"] for r in rows)
    return f"{ds[0]} to {ds[-1]}" if ds else ""


def _pct(x):
    return f"{round(100 * x)}%"


def _band_window(slot):
    a, b = BANDS[slot]
    return f"{fmt_time(a)}-{fmt_time(b)}"


class Insight:
    def __init__(self, key, kind, text, rows, n, signals, action=None, advice="", score=0.0, advisory=False):
        self.key, self.kind, self.text, self.n = key, kind, text, n
        self.evidence = f"{n} observations, {_span(rows)}" if rows else f"{n} observations"
        self.signals, self.action, self.advice, self.score, self.advisory = signals, action, advice, score, advisory or action is None
        self.id = hashlib.sha1(key.encode()).hexdigest()[:6]
        self.confidence = conf(n)


# ------------------------------------------------------------------ insights
def _recent(rows, cfg, today):
    lo = (today - dt.timedelta(days=cfg.window)).isoformat() if cfg.window else ""
    return [r for r in rows if r["date"] >= lo]


def _blocks(rows):
    return [r for r in rows if r["kind"] == "block"]


def _timed(rows):
    """Finished non-anchor blocks with both a plan and a recorded actual."""
    return [r for r in _blocks(rows) if r["status"] == "done" and r.get("actual") and r.get("planned") and r["tier"] != "ANCHOR"]


def ins_overrun(rows, cfg, effects):
    out = []
    by = collections.defaultdict(list)
    for r in _timed(rows):
        by[r["cat"]].append(r)
    for cat, rs in sorted(by.items()):
        if len(rs) < cfg.min_n:
            continue
        ratios = [r["actual"] / r["planned"] for r in rs]
        med, over = median(ratios), sum(1 for r in rs if r["actual"] - r["planned"] >= 5 and r["actual"] / r["planned"] >= 1.1) / len(rs)
        if cat in effects.pads:
            continue                              # already handled; the review insight watches whether it works
        if med >= 1.15 and over >= 0.6:
            pad = round(min(max(pctl(ratios, 0.7), 1.1), 2.0) * 20) / 20
            out.append(Insight(f"overrun:{cat}", "overrun",
                               f"'{cat}' blocks usually run over: typically +{round((med - 1) * 100)}% (middle value), and {_pct(over)} of them ran over.",
                               rs, len(rs), ["durations"], {"type": "pad", "category": cat, "value": pad},
                               f"Plan new '{cat}' items about x{pad:g} longer (never touches blocks you already placed or anchors).",
                               score=(med - 1) * len(rs)))
        elif med <= 0.8 and sum(1 for x in ratios if x <= 0.85) / len(rs) >= 0.6:
            out.append(Insight(f"early:{cat}", "early",
                               f"'{cat}' blocks usually finish early: about {round((1 - med) * 100)}% under the plan.",
                               rs, len(rs), ["durations"], None,
                               "You could plan them shorter and keep the time for something else. I will not shrink estimates on my own.",
                               score=(1 - med) * len(rs) / 2))
    return out


def ins_review(rows, cfg, effects, today):
    """Is an approved padding working? Re-check it against blocks after the day it was accepted."""
    out = []
    for cat, ch in effects.pad_choices.items():
        since = ch.get("on", "")
        rs = [r for r in _timed(rows) if r["cat"] == cat and r["date"] >= since]
        if len(rs) < cfg.min_n:
            continue
        ratios = [r["actual"] / r["planned"] for r in rs]
        med, pad = median(ratios), effects.pads[cat]
        new = round(min(max(pad * pctl(ratios, 0.7), 1.0), 2.0) * 20) / 20
        if med > 1.15 and new - pad >= 0.1:
            out.append(Insight(f"review:overrun:{cat}", "review",
                               f"Even with the x{pad:g} padding, '{cat}' blocks still run over (middle value +{round((med - 1) * 100)}% beyond the padded plan).",
                               rs, len(rs), ["durations"], {"type": "pad", "category": cat, "value": new, "choice_key": f"overrun:{cat}"},
                               f"Raise the padding to x{new:g}?", score=(med - 1) * len(rs)))
        elif med > 1.15:        # cannot raise it further (x2 cap): say so instead of claiming success
            out.append(Insight(f"stuck:overrun:{cat}", "review",
                               f"'{cat}' blocks still run over even with the maximum x{pad:g} padding (middle value +{round((med - 1) * 100)}% beyond the padded plan).",
                               rs, len(rs), ["durations"], None,
                               "Padding cannot fix this one. Try splitting these tasks, defining done before you start, or looking at what keeps interrupting them.",
                               score=(med - 1) * len(rs), advisory=True))
        elif med < 0.85 and pad - new >= 0.1:
            out.append(Insight(f"review:overrun:{cat}", "review",
                               f"With the x{pad:g} padding, '{cat}' blocks now finish early (middle value {round((1 - med) * 100)}% under).",
                               rs, len(rs), ["durations"], {"type": "pad", "category": cat, "value": new, "choice_key": f"overrun:{cat}"},
                               f"Lower the padding to x{new:g}?", score=(1 - med) * len(rs)))
        elif 0.85 <= med <= 1.15:
            out.append(Insight(f"working:overrun:{cat}", "working",
                               f"The x{pad:g} padding for '{cat}' is working: blocks finish within about 15% of plan (n={len(rs)}).",
                               rs, len(rs), ["durations"], None, "", advisory=True))
    return out


def _features(r):
    f = {}
    if "slot" in r:
        f["time of day"] = r["slot"]
    f["weekday"] = r["dow"]
    p = r.get("planned", 0)
    f["planned length"] = "short (30 min or less)" if p <= 30 else ("medium (35-90 min)" if p <= 90 else "long (over 90 min)")
    if "gap" in r:
        f["lead-in"] = "right after another block (under 10 min gap)" if r["gap"] < 10 else "with a gap before it"
    if "worked" in r:
        f["earlier work that day"] = "after 4h+ of demanding work" if r["worked"] >= 240 else "earlier in the work day (under 4h done)"
    if "first" in r:
        f["position"] = "first block of the day" if r["first"] else "later in the day"
    return f


def ins_drivers(rows, cfg, effects):
    """Why do I overrun? Overrun rate by context (time of day, weekday, length, back-to-back, fatigue), against my own baseline."""
    rs = _timed(rows)
    if len(rs) < cfg.min_n * 2:
        return []
    is_over = lambda r: r["actual"] - r["planned"] >= 10 and r["actual"] / r["planned"] >= 1.15
    base = sum(1 for r in rs if is_over(r)) / len(rs)
    if base == 0:
        return []
    groups = collections.defaultdict(list)
    for r in rs:
        for feat, val in _features(r).items():
            groups[(feat, val)].append(r)
    cands = []
    for (feat, val), g in groups.items():
        if len(g) < cfg.min_n or feat == "position" and val == "later in the day":
            continue
        rate = sum(1 for r in g if is_over(r)) / len(g)
        if rate >= 0.5 and rate - base >= 0.2 and rate >= 1.5 * base:
            cands.append((rate - base, feat, val, g, rate))
    cands.sort(key=lambda x: -x[0])
    out = []
    for diff, feat, val, g, rate in cands[:3]:
        advice = {"right after another block (under 10 min gap)": "Leave a 10-15 minute gap before blocks that follow another one.",
                  "after 4h+ of demanding work": "Put the long or important things before the 4-hour mark, or add a real break first.",
                  "first block of the day": "Start the day with a slack block, or plan the first item longer."}.get(
            val, "Treat this as a risky context when placing things; I will warn you in the day's heads-up.")
        out.append(Insight(f"driver:{feat}={val}", "driver",
                           f"You overrun more in this situation: {feat}, {val}. {_pct(rate)} of such blocks ran over, against {_pct(base)} overall.",
                           g, len(g), ["durations", "timing"], None, advice, score=diff * len(g)))
    return out


def ins_reasons(rows, cfg, effects):
    rs = [r for r in _timed(rows) if r.get("why") and r["actual"] - r["planned"] >= 10]
    if len(rs) < cfg.min_n:
        return []
    tally = collections.Counter(r["why"] for r in rs)
    why, k = tally.most_common(1)[0]
    if k / len(rs) < 0.5:
        return []
    advice = {"interrupted": "Padding will not fix interruptions: protect focus blocks (phone away, door closed, a quiet window) instead.",
              "underestimated": "A padding multiplier fits this one best.",
              "started-late": "The block was fine; the start slipped. A buffer before it, or an earlier start cue, helps.",
              "tired": "Look at when this block sits in your day (see the best-time insight) and how much came before it.",
              "scope-grew": "Split the task or define done before you start.",
              "waiting": "Plan something else to do while you wait, or batch the waiting."}.get(why, "")
    return [Insight(f"reason:{why}", "reason",
                    f"When you tag why a block overran, '{why}' is the most common reason ({k} of {len(rs)}).",
                    rs, len(rs), ["reasons", "durations"], None, advice, score=k)]


DEMAND = {"class", "study", "work", "meeting", "goal", "admin", "deep", "exam"}


def ins_best_time(rows, cfg, effects, vault):
    from . import wellbeing as W
    dem = W.Settings(vault.profile).demanding
    rs = [r for r in _blocks(rows) if r["cat"] in dem and r["tier"] != "ANCHOR" and r.get("slot") in BANDS
          and r["status"] in ("done", "skipped", "moved")]
    stats = {}
    for slot in BANDS:
        g = [r for r in rs if r["slot"] == slot]
        if len(g) < cfg.min_n:
            continue
        comp = sum(1 for r in g if r["status"] == "done") / len(g)
        ratios = [r["actual"] / r["planned"] for r in g if r["status"] == "done" and r.get("actual") and r.get("planned")]
        eff = 1 / min(max(median(ratios), 0.8), 1.5) if len(ratios) >= 3 else 1.0
        felt = [r["felt"] for r in g if r.get("felt")]
        fl = (sum(felt) / len(felt)) / 3 if len(felt) >= 3 else 1.0
        stats[slot] = (comp * eff * fl, comp, eff, fl, g)
    if len(stats) < 2:
        return []
    ranked = sorted(stats.items(), key=lambda kv: -kv[1][0])
    (best, b), (second, s2), worst = ranked[0], ranked[1], ranked[-1]
    if b[0] < 1.15 * s2[0] or b[0] <= 0:
        return []
    cats = sorted({r["cat"] for slot in stats.values() for r in slot[4] if r["status"] == "done"})
    have = vault.profile.energy_windows("high")
    lo, hi = BANDS[best]
    covered = bool(have) and sum(max(0, min(hi, y) - max(lo, x)) for x, y in have) >= 0.6 * (hi - lo)
    allrows = [r for st in stats.values() for r in st[4]]
    detail = "; ".join(f"{sl}: {_pct(st[1])} finished" + (f", x{1 / st[2]:.2f} of plan" if st[2] != 1.0 else "") for sl, st in
                       sorted(stats.items(), key=lambda kv: -kv[1][0]))
    action = {"type": "best_time", "window": _band_window(best), "categories": cats}
    if worst[0] != best and worst[1][0] <= 0.7 * b[0]:
        action["low"] = _band_window(worst[0])
    text = f"You get demanding work (study, work, goals...) done best in the {best} ({detail})."
    if covered:
        return [Insight(f"besttime:{best}", "best_time", text + " That matches the energy window you gave in your profile.", allrows,
                        len(allrows), ["outcomes", "timing"], None, "Nothing to change: the planner already favours that window.",
                        score=0, advisory=True)] if not effects.best else []
    return [Insight(f"besttime:{best}", "best_time", text, allrows, len(allrows), ["outcomes", "timing"], action,
                    f"Prefer {_band_window(best)} for new demanding items" + (f" and keep {action['low']} for lighter things" if action.get("low") else "") +
                    ", learned from what actually got done (instead of the default guess).", score=min(b[0] / max(s2[0], 0.05) - 1, 3.0) * len(allrows) * 3)]


def ins_skips(rows, cfg, effects):
    out = []
    bl = [r for r in _blocks(rows) if r["tier"] != "ANCHOR" and r["cat"] not in ("meal", "sleep", "break", "rest")]
    by = collections.defaultdict(list)
    for r in bl:
        by[(r["cat"], r["dow"])].append(r)
    for (cat, dow), g in by.items():
        if len(g) >= 4 and sum(1 for r in g if r["status"] in ("skipped", "moved")) / len(g) >= 0.6:
            k = sum(1 for r in g if r["status"] in ("skipped", "moved"))
            out.append(Insight(f"skip:{cat}@{dow}", "skip", f"'{cat}' on {dow}s usually does not happen ({k} of {len(g)} skipped or moved).",
                               g, len(g), ["outcomes"], None, f"Try another day or time for '{cat}', or drop it on {dow}s. Your call.", score=k))
    bycat = collections.defaultdict(list)
    for r in bl:
        bycat[r["cat"]].append(r)
    for cat, g in bycat.items():
        k = sum(1 for r in g if r["status"] in ("skipped", "moved"))
        if len(g) >= 8 and k / len(g) >= 0.5:
            out.append(Insight(f"skip:{cat}", "skip", f"More than half of your '{cat}' blocks get skipped or moved ({k} of {len(g)}).",
                               g, len(g), ["outcomes"], None, "Either it matters less than you thought (drop or shrink it) or it keeps landing at a bad time.", score=k))
    return out


def ins_breaks(rows, cfg, effects, vault):
    from . import wellbeing as W
    out, ws = [], W.Settings(vault.profile)
    br = [r for r in _blocks(rows) if r["cat"] in BREAK_CATS and r["tier"] != "ANCHOR"]
    if len(br) >= cfg.min_n:
        k = sum(1 for r in br if r["status"] != "done")
        if k / len(br) >= 0.5:
            out.append(Insight("breaks:skipped", "breaks", f"You skip about half of your planned breaks ({k} of {len(br)}).",
                               br, len(br), ["outcomes", "breaks"], None,
                               "Shorter, more frequent breaks you will really take (5 minutes) beat long ones that get skipped. "
                               "Tie them to something that already happens (coffee, a call ending).", score=k))
    days = [r for r in rows if r["kind"] == "day" and "run" in r and r["run"] > 0]
    if len(days) >= cfg.min_n:
        med = median([r["run"] for r in days])
        if med > ws.max_continuous:
            out.append(Insight("breaks:long-runs", "breaks",
                               f"Your longest stretch of demanding work without a break is typically {round(med)} minutes (your limit is {ws.max_continuous}).",
                               days, len(days), ["breaks"], None,
                               "Put a breather at the halfway point of the longest block; the wellbeing check can propose them.", score=len(days) / 2))
    return out


def ins_start_drift(rows, cfg, effects):
    out = []
    g = [r for r in _blocks(rows) if r["status"] == "done" and "start" in r and r["tier"] != "ANCHOR"]
    for label, sel in (("the first block of the day", [r for r in g if r.get("first") == 1]),
                       ("blocks in the afternoon", [r for r in g if r.get("slot") == "afternoon"]),
                       ("blocks in the evening", [r for r in g if r.get("slot") == "evening"]),
                       ("blocks in the morning", [r for r in g if r.get("slot") == "morning" and r.get("first") != 1])):
        if len(sel) >= cfg.min_n:
            med = median([r["start"] for r in sel])
            late = sum(1 for r in sel if r["start"] >= 5) / len(sel)
            if med >= 8 and late >= 0.6:
                out.append(Insight(f"startdrift:{label}", "start_drift", f"You usually start {label} about {round(med)} minutes after the plan.",
                                   sel, len(sel), ["timing"], None,
                                   f"Leave about {round_up(med, 5)} minutes of slack before them, or plan the start where you really start.",
                                   score=med * len(sel) / 10))
    return out


def ins_weekday(rows, cfg, effects):
    days = [r for r in rows if r["kind"] == "day" and "booked" in r and r.get("avail")]
    if len({r["dow"] for r in days}) < 3:
        return []
    by = collections.defaultdict(list)
    for r in days:
        by[r["dow"]].append(r)
    blocks = [r for r in _blocks(rows) if r["tier"] != "ANCHOR" and "status" in r]
    comp = lambda dow: (lambda g: sum(1 for r in g if r["status"] == "done") / len(g) if g else None)([r for r in blocks if r["dow"] == dow])
    overall = (sum(1 for r in blocks if r["status"] == "done") / len(blocks)) if blocks else None
    out, loads = [], {}
    for dow, g in by.items():
        if len(g) >= 3:
            loads[dow] = sum(r["booked"] for r in g) / sum(r["avail"] for r in g)
    for dow, load in loads.items():
        c = comp(dow)
        nb = len([r for r in blocks if r["dow"] == dow])
        if load >= 0.7 and c is not None and overall is not None and nb >= cfg.min_n and overall - c >= 0.15:
            g = by[dow]
            out.append(Insight(f"overbooked:{dow}", "weekday", f"{dow}s are chronically overbooked: about {_pct(load)} of your waking time is planned, "
                               f"and only {_pct(c)} of the flexible blocks get done (against {_pct(overall)} on other days).",
                               g, len(g), ["load", "outcomes"], {"type": "light_day", "dow": dow},
                               f"Keep goal sessions off {dow}s when another day has room, and plan less on them.", score=(overall - c) * nb * 2))
    if len(loads) >= 4:
        lightest = min(loads, key=loads.get)
        if loads[lightest] <= 0.6 * max(loads.values()):
            out.append(Insight(f"lightday:{lightest}", "weekday", f"{lightest}s are your lightest day (about {_pct(loads[lightest])} planned, against {_pct(max(loads.values()))} on the fullest).",
                               by[lightest], len(by[lightest]), ["load"], None, f"A good home for catch-up and goal sessions.", advisory=True))
    return out


def _minutes_off(actual, planned, late_cap=360):
    a = parse_time(str(actual))
    if a < late_cap:
        a += 1440
    p = parse_time(str(planned))
    if p < late_cap:
        p += 1440
    return a - p


def ins_rhythm(rows, cfg, effects, vault):
    out = []
    days = [r for r in rows if r["kind"] == "day"]
    prof = vault.profile
    wk = [r for r in days if r.get("woke")]
    if len(wk) >= cfg.min_n:
        diffs = [parse_time(r["woke"]) - prof.wake for r in wk]
        med = median(diffs)
        if abs(med) >= 30:
            out.append(Insight("rhythm:wake", "rhythm", f"You usually get up about {abs(round(med))} minutes {'later' if med > 0 else 'earlier'} than `wake` in your profile ({fmt_time(prof.wake)}).",
                               wk, len(wk), ["rhythm"], None, "Change `wake` in profile.md to match, so the morning plan is real. (Profile changes are always yours to make.)", score=abs(med) / 10))
        wd = [parse_time(r["woke"]) for r in wk if r["dow"] not in ("Sat", "Sun")]
        we = [parse_time(r["woke"]) for r in wk if r["dow"] in ("Sat", "Sun")]
        if len(wd) >= 3 and len(we) >= 2 and median(we) - median(wd) >= 75:
            out.append(Insight("rhythm:weekend", "rhythm", f"Your weekend wake time is about {round(median(we) - median(wd))} minutes later than on weekdays.",
                               wk, len(wk), ["rhythm"], None, "A big weekend shift makes Monday harder; a smaller shift (an hour or less) is easier to recover from.", advisory=True))
    sl = [r for r in days if r.get("slept")]
    if len(sl) >= cfg.min_n:
        med = median([_minutes_off(r["slept"], vault.profile._get("sleep")) for r in sl])
        if med >= 30:
            out.append(Insight("rhythm:sleep", "rhythm", f"You usually go to bed about {round(med)} minutes after the `sleep` time in your profile.",
                               sl, len(sl), ["rhythm"], None, "Either move `sleep` to your real bedtime or add a wind-down block so evening plans end earlier. Your call; sleep is never shortened for you.", score=med / 10))
    # energy: after heavy days, and by weekday
    en = {r["date"]: r for r in days if r.get("energy")}
    if len(en) >= cfg.min_n:
        by = collections.defaultdict(list)
        for r in en.values():
            by[r["dow"]].append(r["energy"])
        allv = [r["energy"] for r in en.values()]
        avg = sum(allv) / len(allv)
        for dow, vs in by.items():
            if len(vs) >= 3 and avg - sum(vs) / len(vs) >= 1.0:
                out.append(Insight(f"energy:{dow}", "energy", f"Your energy rating is lowest on {dow}s: {sum(vs) / len(vs):.1f} against {avg:.1f} on average.",
                                   [r for r in en.values() if r["dow"] == dow], len(vs), ["energy"], None,
                                   f"Keep {dow}s lighter, or check what the day before looks like.", score=avg - sum(vs) / len(vs)))
        heavy_min = 480
        try:
            heavy_min = int(vault.profile.fm.get("heavy_day_minutes", 480))
        except (TypeError, ValueError):
            pass
        hv, lt = [], []
        for d, r in en.items():
            prev = (dt.date.fromisoformat(d) - dt.timedelta(days=1)).isoformat()
            pr = next((x for x in days if x["date"] == prev and "booked" in x), None)
            if pr:
                (hv if pr["booked"] >= heavy_min else lt).append(r["energy"])
        if len(hv) >= 3 and len(lt) >= 3 and sum(lt) / len(lt) - sum(hv) / len(hv) >= 1.0:
            out.append(Insight("energy:after-heavy", "energy", f"After a heavy day (about {heavy_min // 60}h+ planned) your next-day energy averages {sum(hv) / len(hv):.1f}, against {sum(lt) / len(lt):.1f} after lighter days.",
                               list(en.values()), len(hv) + len(lt), ["energy", "load"], None,
                               "Avoid stacking two heavy days; consider lowering `heavy_day_minutes` in profile.md so the recovery check warns earlier.", score=2))
    return out


def ins_goals(rows, cfg, effects):
    g = [r for r in _blocks(rows) if r.get("goal") == 1 and r.get("slot") in BANDS]
    stats = {}
    for slot in BANDS:
        s = [r for r in g if r["slot"] == slot]
        if len(s) >= cfg.min_n:
            stats[slot] = (sum(1 for r in s if r["status"] == "done") / len(s), s)
    if len(stats) < 2:
        return []
    ranked = sorted(stats.items(), key=lambda kv: -kv[1][0])
    (best, (br, bs)), (second, (sr, _)) = ranked[0], ranked[1]
    if br - sr < 0.25 or br < 0.6 or best in (effects.goal_slot,):
        return []
    detail = ", ".join(f"{sl} {_pct(v[0])}" for sl, v in ranked)
    return [Insight(f"goalwindow:{best}", "goal_window", f"Your goal sessions get done most in the {best} ({detail}).", g, len(g), ["goals", "outcomes", "timing"],
                    {"type": "goal_window", "window": _band_window(best)},
                    f"When planning the week, try {_band_window(best)} first for goal sessions (other times are still used if it is full).", score=(br - sr) * len(g) * 2)]


def ins_coverage(rows, cfg, effects):
    done = [r for r in _blocks(rows) if r["status"] == "done" and r["tier"] != "ANCHOR" and r.get("planned") is not None]
    if len(done) < 10:
        return []
    with_a = sum(1 for r in done if r.get("actual"))
    if with_a / len(done) < 0.4:
        return [Insight("quality:actuals", "quality", f"Only {with_a} of {len(done)} finished blocks have an `actual` time, so overrun numbers may be biased.",
                        done, len(done), ["durations"], None,
                        "People tend to note actuals mostly when something went wrong. Writing actual= (or saying 'on time') more often makes every pattern here more trustworthy.", advisory=True)]
    return []


def ins_trend(rows, cfg, effects, today):
    rs = _timed(rows)
    by = collections.defaultdict(list)
    for r in rs:
        by[r["cat"]].append(r)
    out = []
    for cat, g in by.items():
        if len(g) < cfg.min_n * 2:
            continue
        g.sort(key=lambda r: r["date"])
        half = len(g) // 2
        a = median([r["actual"] / r["planned"] for r in g[:half]])
        b = median([r["actual"] / r["planned"] for r in g[half:]])
        if abs(1 - b) + 0.1 <= abs(1 - a) and abs(1 - a) >= 0.2:
            out.append(Insight(f"trend:{cat}", "trend", f"Your '{cat}' estimates are getting more accurate: typical actual/plan went from {a:.2f} to {b:.2f}.",
                               g, len(g), ["durations"], None, "", advisory=True))
    return out[:1]


def analyse(vault, rows, today=None):
    cfg = Settings(vault)
    today = today or dt.date.today()
    rows = _recent(rows, cfg, today)
    eff = load_effects(vault, cfg)
    ins = []
    if cfg.on("durations"):
        ins += ins_overrun(rows, cfg, eff) + ins_review(rows, cfg, eff, today) + ins_coverage(rows, cfg, eff) + ins_trend(rows, cfg, eff, today)
    if cfg.on("durations") and cfg.on("timing"):
        ins += ins_drivers(rows, cfg, eff)
    if cfg.on("reasons"):
        ins += ins_reasons(rows, cfg, eff)
    if cfg.on("outcomes") and cfg.on("timing"):
        ins += ins_best_time(rows, cfg, eff, vault)
    if cfg.on("outcomes"):
        ins += ins_skips(rows, cfg, eff)
    if cfg.on("breaks"):
        ins += ins_breaks(rows, cfg, eff, vault)
    if cfg.on("timing"):
        ins += ins_start_drift(rows, cfg, eff)
    if cfg.on("load") and cfg.on("outcomes"):
        ins += ins_weekday(rows, cfg, eff)
    if cfg.on("rhythm") or cfg.on("energy"):
        ins += [i for i in ins_rhythm(rows, cfg, eff, vault) if all(cfg.on(s) for s in i.signals)]
    if cfg.on("goals") and cfg.on("outcomes") and cfg.on("timing"):
        ins += ins_goals(rows, cfg, eff)
    seen, uniq = set(), []
    for i in ins:
        if i.key not in seen and all(cfg.on(s) for s in i.signals):
            seen.add(i.key)
            uniq.append(i)
    return uniq


# ------------------------------------------------------------------ choices (the only thing that changes behaviour)
CHOICE_RE = re.compile(r"^- (accept|dismiss) ([0-9a-f]{6}) \| (.*)$")


def read_choices(root):
    """[(verb, id, {k: v})] in file order."""
    p = os.path.join(root, CHOICES)
    out = []
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            for ln in f:
                m = CHOICE_RE.match(ln.rstrip())
                if m:
                    kv = dict(s.split("=", 1) for s in (x.strip() for x in m.group(3).split(" | ")) if "=" in s)
                    out.append((m.group(1), m.group(2), kv))
    return out


def _write_choices(root, items):
    p = os.path.join(root, CHOICES)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    head = ["---", "type: learning-choices", "---", "", "# What you said yes and no to", "",
            "Only `accept` lines change how I plan; each says exactly what. Delete a line to undo it. `dismiss` lines mean never ask again.", ""]
    body = [f"- {v} {i} | " + " | ".join(f"{k}={val}" for k, val in kv.items()) for v, i, kv in items]
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(head + body) + "\n")


class Effects:
    def __init__(self):
        self.pads, self.pad_choices = {}, {}
        self.best, self.categories, self.low = None, set(), None
        self.goal_window, self.goal_slot = None, None
        self.light_days = set()
        self.accepted_ids, self.dismissed_ids = set(), set()
        self.accepted_keys = set()

    def pad(self, category):
        return self.pads.get((category or "").lower())


def _win(s):
    try:
        a, b = s.split("-")
        return parse_time(a), parse_time(b)
    except (ValueError, AttributeError):
        return None


def load_effects(vault, cfg=None):
    cfg = cfg or Settings(vault)
    e = Effects()
    choices = read_choices(vault.root)
    for verb, cid, kv in choices:
        (e.accepted_ids if verb == "accept" else e.dismissed_ids).add(cid)
        if verb == "accept" and kv.get("key"):
            e.accepted_keys.add(kv["key"])
    if not cfg.active:
        return e
    for verb, cid, kv in choices:
        if verb != "accept":
            continue
        k = kv.get("kind")
        try:
            if k == "pad":
                v = min(max(float(kv["value"]), 1.0), 2.0)
                e.pads[kv["category"].lower()] = v
                e.pad_choices[kv["category"].lower()] = kv
            elif k == "best_time" and _win(kv.get("window")):
                e.best = _win(kv["window"])
                e.categories = {c for c in kv.get("categories", "").split(",") if c}
                e.low = _win(kv.get("low"))
            elif k == "goal_window" and _win(kv.get("window")):
                e.goal_window = _win(kv["window"])
                e.goal_slot = slot_of(e.goal_window[0])
            elif k == "light_day":
                e.light_days.add(kv["dow"])
        except (KeyError, ValueError):
            continue
    return e


def apply_to_profile(profile, e):
    """Hand the approved windows to the planner through the profile object (read-only overlay; profile.md is untouched)."""
    profile.learned_windows = {}
    if e.best:
        profile.learned_windows["high"] = [e.best]
    if e.low:
        profile.learned_windows["low"] = [e.low]
    profile.learned_focus = set(e.categories)
    profile.learned_goal_window = e.goal_window
    profile.learned_light_days = set(e.light_days)


def accept(vault, ids, today=None):
    today = today or dt.date.today()
    cfg = Settings(vault)
    rows = read_ledger(vault.root)
    ins = {i.id: i for i in analyse(vault, rows, today)}
    items = read_choices(vault.root)
    msgs = []
    for cid in ids:
        i = ins.get(cid)
        if i is None:
            msgs.append(f"{cid}: not found (run `learn show` for current ids)")
            continue
        ck = (i.action or {}).get("choice_key", i.key)
        cid2 = hashlib.sha1(ck.encode()).hexdigest()[:6]
        items = [x for x in items if x[1] != cid2]
        kv = {"key": ck, "on": today.isoformat()}
        a = i.action or {}
        if a.get("type") == "pad":
            kv.update(kind="pad", category=a["category"], value=f"{a['value']:g}")
            msgs.append(f"{cid}: yes. New '{a['category']}' items are now planned x{a['value']:g} longer. Undo: delete that line in learning/choices.md.")
        elif a.get("type") == "best_time":
            kv.update(kind="best_time", window=a["window"], categories=",".join(a["categories"]))
            if a.get("low"):
                kv["low"] = a["low"]
            msgs.append(f"{cid}: yes. Demanding items now prefer {a['window']}.")
        elif a.get("type") == "goal_window":
            kv.update(kind="goal_window", window=a["window"])
            msgs.append(f"{cid}: yes. Goal sessions now try {a['window']} first.")
        elif a.get("type") == "light_day":
            kv.update(kind="light_day", dow=a["dow"])
            msgs.append(f"{cid}: yes. Goal sessions avoid {a['dow']}s when another day has room.")
        else:
            kv.update(kind="note")
            msgs.append(f"{cid}: noted (this one has no effect on planning; it is just for you).")
        items.append(("accept", cid2, kv))
    _write_choices(vault.root, items)
    return msgs


def dismiss(vault, ids, today=None):
    today = today or dt.date.today()
    ins = {i.id: i for i in analyse(vault, read_ledger(vault.root), today)}
    items = read_choices(vault.root)
    msgs = []
    for cid in ids:
        i = ins.get(cid)
        if i is None:
            msgs.append(f"{cid}: not found")
            continue
        items = [x for x in items if x[1] != cid]
        items.append(("dismiss", cid, {"key": i.key, "on": today.isoformat()}))
        msgs.append(f"{cid}: dismissed. I will not bring it up again.")
    _write_choices(vault.root, items)
    return msgs


def revoke(vault, ids):
    items = read_choices(vault.root)
    n0 = len(items)
    items = [x for x in items if x[1] not in ids]
    _write_choices(vault.root, items)
    return n0 - len(items)


# ------------------------------------------------------------------ surfacing (rate-limited) and the insights note
def _state(root):
    p = os.path.join(root, STATE_REL)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(root, st):
    p = os.path.join(root, STATE_REL)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


def pending(vault, insights):
    eff = load_effects(vault)
    return [i for i in insights if i.id not in eff.accepted_ids and i.id not in eff.dismissed_ids and
            (i.key not in eff.accepted_keys or i.kind == "review")]


def surface(vault, today=None, limit=None, mark=True):
    """The few proposals worth bringing up now: undecided, actionable first, best evidence first, each at most once per 14 days,
    at most `proposals_per_week` per rolling 7 days. Returns [Insight]."""
    cfg = Settings(vault)
    today = today or dt.date.today()
    if not cfg.active:
        return []
    ins = pending(vault, analyse(vault, current_rows(vault, today), today))
    st = _state(vault.root)
    shown = st.get("shown", {})
    recent = [k for k, d in shown.items() if (today - dt.date.fromisoformat(d)).days < 7]
    room = (limit if limit is not None else cfg.per_week) - len(recent)
    cand = [i for i in ins if (i.id not in shown or (today - dt.date.fromisoformat(shown[i.id])).days >= 14)]
    cand.sort(key=lambda i: (i.advisory, -i.score))
    cand = [i for i in cand if i.kind not in ("quality",) or True][:max(0, room)]
    if mark and cand:
        for i in cand:
            shown[i.id] = today.isoformat()
        st["shown"] = shown
        _save_state(vault.root, st)
    return cand


def fmt_proposal(i):
    return f"[{i.id}] {i.text} ({i.confidence} confidence; {i.evidence}) {i.advice}".strip()


def render_insights(vault, rows, insights, today):
    cfg = Settings(vault)
    eff = load_effects(vault, cfg)
    done_b = [r for r in _blocks(rows) if r["status"] == "done"]
    lines = ["---", "type: insights", f"generated: {today.isoformat()}", "---", "", "# What I have noticed about how you work", "",
             "Generated by `scripts/lifeplan learn` from the ledger (see `learning/ledger/`). **Nothing here changes your plan until you say yes.** "
             "Patterns, not grades: there are no scores or streaks on purpose.", "",
             f"_Based on {len(rows)} ledger lines from {_span(rows) or 'no days yet'}; patterns need at least {cfg.min_n} observations and use the last {cfg.window} days._", ""]
    wait = [i for i in insights if i in pending(vault, insights) and not i.advisory]
    fyi = [i for i in insights if i in pending(vault, insights) and i.advisory]
    active = [i for i in insights if i.id in eff.accepted_ids]
    lines += ["## Waiting for your yes", ""]
    lines += [f"- **{i.id}** {i.text} _{i.confidence} confidence; {i.evidence}_  \n  Proposal: {i.advice}  \n  `scripts/lifeplan learn accept {i.id}` or `dismiss {i.id}`"
              for i in sorted(wait, key=lambda i: -i.score)] or ["- nothing right now"]
    lines += ["", "## Just so you know", ""]
    lines += [f"- {i.text} _{i.confidence} confidence; {i.evidence}_" + (f"  \n  {i.advice}" if i.advice else "") for i in sorted(fyi, key=lambda i: -i.score)] or ["- nothing right now"]
    lines += ["", "## Changes you approved (active now)", ""]
    ch = []
    for cat, v in sorted(eff.pads.items()):
        ch.append(f"- New '{cat}' items are planned x{v:g} longer.")
    if eff.best:
        ch.append(f"- Demanding items prefer {fmt_time(eff.best[0])}-{fmt_time(eff.best[1])}" + (f" (categories: {', '.join(sorted(eff.categories))})" if eff.categories else "") + ".")
    if eff.goal_window:
        ch.append(f"- Goal sessions try {fmt_time(eff.goal_window[0])}-{fmt_time(eff.goal_window[1])} first.")
    for d in sorted(eff.light_days):
        ch.append(f"- Goal sessions avoid {d}s when another day has room.")
    lines += ch or ["- none (the engine plans exactly as it did before learning existed)"]
    lines += ["", "## Data quality", ""]
    na = [r for r in done_b if r["tier"] != "ANCHOR" and r.get("planned") is not None]
    lines.append(f"- {sum(1 for r in na if r.get('actual'))} of {len(na)} finished flexible blocks carry an `actual` time." if na else "- no finished blocks yet")
    lines += ["", "## You said no", ""]
    gone = [(i, kv) for v, i, kv in read_choices(vault.root) if v == "dismiss"]
    lines += [f"- {kv.get('key', i)} (dismissed {kv.get('on', '')}); delete the line in `learning/choices.md` to see it again" for i, kv in gone] or ["- nothing dismissed"]
    return "\n".join(lines) + "\n"


def refresh(vault, today=None):
    """Observe + analyse + write learning/insights.md. Returns (rows, insights). A no-op unless learning is on."""
    cfg = Settings(vault)
    today = today or dt.date.today()
    if not cfg.active:
        return [], []
    rows = observe(vault, today)
    ins = analyse(vault, rows, today)
    p = os.path.join(vault.root, INSIGHTS)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(render_insights(vault, _recent(rows, cfg, today), ins, today))
    return rows, ins


# ------------------------------------------------------------------ forecast (warnings only, never edits)
def forecast(vault, date, now=0, today=None):
    """Warnings for blocks still ahead today that history says will run over into whatever follows. Proposal-free: it only tells."""
    cfg = Settings(vault)
    if not (cfg.on("durations")):
        return []
    rows = _recent(current_rows(vault, today or date), cfg, today or date)
    eff = load_effects(vault, cfg)
    by = collections.defaultdict(list)
    for r in _timed(rows):
        by[r["cat"]].append(r["actual"] / r["planned"])
    day = vault.load_day(date)
    act = sorted((b for b in day.blocks if b.active and b.category != "sleep" and b.end > b.start), key=lambda b: (b.start, b.end))
    out = []
    for i, b in enumerate(act):
        cat = (b.category or "uncategorised").lower()
        if b.status != "planned" or b.tier == "ANCHOR" or b.end <= now or cat in eff.pads or len(by.get(cat, [])) < cfg.min_n:
            continue
        ratios = by[cat]
        if median(ratios) < 1.15:
            continue
        extra = round_up(max(0, round(b.duration * (pctl(ratios, 0.7) - 1))), 5)
        nxt = next((x for x in act[i + 1:] if x.start >= b.end), None)
        if not extra or nxt is None:
            continue
        room = nxt.start - nxt.travel_buffer - b.end
        if extra > room:
            out.append(f"'{b.title}' ({fmt_time(b.start)}-{fmt_time(b.end)}) usually runs about {extra} min over, but only {max(0, room)} min are free before "
                       f"'{nxt.title}'" + (" (a fixed commitment)" if nxt.tier == "ANCHOR" else "") +
                       ". Shorten it, leave a gap, or expect to cut something. (From your own history; nothing was changed.)")
    return out[:2]


# ------------------------------------------------------------------ logging helpers (the 'tag' step: always the user's own words)
def tag_block(vault, date, title, why=None, felt=None, actual=None, status=None):
    day = vault.load_day(date) if vault.has_day(date) else None
    if day is None:
        raise ValueError(f"no daily note for {date}")
    b = next((x for x in day.blocks if x.title.lower() == title.lower()), None)
    if b is None:
        raise ValueError(f"no block called '{title}' on {date}")
    if why:
        if why not in WHY_TAGS:
            raise ValueError(f"why must be one of: {', '.join(WHY_TAGS)}")
        b.extra["why"] = why
    if felt is not None:
        if not 1 <= int(felt) <= 5:
            raise ValueError("felt must be 1-5")
        b.extra["felt"] = int(felt)
    if actual:
        if not re.fullmatch(r"\d{1,2}:\d{2}-\d{1,2}:\d{2}", actual):
            raise ValueError("actual must look like 09:00-10:20")
        b.extra["actual"] = actual
    if status:
        b.status = status
    day.set_blocks(day.blocks)
    day.save(vault.day_path(date))


def tag_day(vault, date, energy=None, woke=None, slept=None):
    from .migrations import set_frontmatter_line
    path = vault.day_path(date)
    if not os.path.isfile(path):
        raise ValueError(f"no daily note for {date}")
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    for key, val in (("energy_rating", energy), ("woke", woke), ("slept", slept)):
        if val is None:
            continue
        if key == "energy_rating" and not 1 <= int(val) <= 5:
            raise ValueError("energy must be 1-5")
        if key != "energy_rating":
            parse_time(str(val))
        v = f'"{val}"' if key != "energy_rating" else str(int(val))
        if re.search(rf"^{key}\s*:", text, re.M):
            text = re.sub(rf"^{key}\s*:.*$", f"{key}: {v}", text, count=1, flags=re.M)
        else:
            text = set_frontmatter_line(text, key, f"{key}: {v}")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


# ------------------------------------------------------------------ forget / explain / status
def forget(vault, signal=None, before=None, everything=False, yes=False):
    """Delete recorded data. Without yes only says what it would delete. Returns list of strings."""
    root = vault.root
    led = read_ledger(root)
    if everything:
        what = f"the whole learning/ folder ({len(led)} ledger lines, insights, your choices)"
        if yes:
            import shutil
            shutil.rmtree(os.path.join(root, "learning"), ignore_errors=True)
            st = os.path.join(root, STATE_REL)
            if os.path.exists(st):
                os.remove(st)
        return [("Deleted " if yes else "Would delete ") + what]
    if signal:
        if signal not in SIGNALS:
            raise ValueError(f"unknown signal '{signal}' (one of: {', '.join(SIGNALS)})")
        fields = [k for k, s in FIELD_SIGNAL.items() if s == signal]
        n = sum(1 for r in led if any(f in r for f in fields))
        if yes:
            new = []
            for r in led:
                r = {k: v for k, v in r.items() if k not in fields}
                if r["kind"] == "day" and len(r) <= 3:
                    continue
                new.append(r)
            write_ledger(root, new, dt.date.today())
            set_setting(root, "signals", "off", signal=signal)
        return [("Removed " if yes else "Would remove ") + f"'{signal}' fields ({', '.join(fields)}) from {n} ledger line(s)" + (" and switched that signal off." if yes else ".")]
    if before:
        n = sum(1 for r in led if r["date"] < before)
        if yes:
            write_ledger(root, [r for r in led if r["date"] >= before], dt.date.today())
        return [("Deleted " if yes else "Would delete ") + f"{n} ledger line(s) before {before}."]
    raise ValueError("say what to forget: --signal NAME, --before YYYY-MM-DD or --all")


def explain(vault):
    cfg = Settings(vault)
    lines = ["How lifeplan learns about you (everything below is plain text in your vault; you can read, edit or delete it).", "",
             f"Learning is: {cfg.state.upper()}" + {"on": "", "off": " (nothing is recorded; nothing learned is applied)",
                                                    "ask": " (waiting for your yes: nothing is recorded yet. Turn on with `scripts/lifeplan learn on`)"}[cfg.state], "",
             "What it records, per signal (switch any off in learning.md or `learn signal NAME off`):"]
    for k, d in SIGNALS.items():
        lines.append(f"  [{'x' if cfg.signals[k] else ' '}] {k}: {d}")
    lines += ["", "Where: learning/ledger/YYYY-MM.md (one line per block/day), learning/insights.md (patterns), learning/choices.md (your yes/no).",
              f"Block titles are {'RECORDED (titles: on)' if cfg.titles else 'not recorded: only the category'}. Categories you excluded: {', '.join(sorted(cfg.exclude)) or 'none'}.",
              f"Kept for {cfg.retention} days (0 = forever); patterns use the last {cfg.window} days and need {cfg.min_n}+ observations.", "",
              "Never recorded: " + "; ".join(NEVER) + ".", "",
              "Why: to plan around how you really work (estimates that match reality, hard things when you are at your best, warnings before a likely overrun).",
              "What it can change: only after you approve a specific proposal, and only estimates and preferred time windows. It never moves anchors, meals or sleep, "
              "never cuts or defers anything, and never decides for you.",
              "Leaves the vault: never. The public engine contains no personal data (the leak-check enforces it).",
              "Delete: `learn forget --signal NAME|--before DATE|--all --yes`, or just delete the files. Pause: `learn off`."]
    return "\n".join(lines)


def status(vault, today=None):
    cfg = Settings(vault)
    today = today or dt.date.today()
    eff = load_effects(vault, cfg)
    led = read_ledger(vault.root)
    lines = [f"Learning: {cfg.state.upper()}  ·  ledger lines: {len(led)}  ·  signals on: {', '.join(k for k, v in cfg.signals.items() if v) or 'none'}"]
    if cfg.active:
        ins = analyse(vault, led, today)
        lines.append(f"Insights: {len(ins)} ({len(pending(vault, ins))} undecided)  ·  approved changes active: "
                     f"{len(eff.pads) + bool(eff.best) + bool(eff.goal_window) + len(eff.light_days)}")
    return "\n".join(lines)


def lint_learning(vault):
    """[(level, code, msg)] for learning.md and the per-block / per-day fields it reads."""
    out = []
    cfg = Settings(vault)
    if cfg.exists:
        st = str(cfg.fm.get("learning", "")).strip().lower()
        if st not in ("on", "off", "ask"):
            out.append(("error", "learning-state", f"learning.md: learning must be on, off or ask (got {cfg.fm.get('learning')!r})"))
        sig = cfg.fm.get("signals")
        if isinstance(sig, dict):
            for k in sig:
                if k not in SIGNALS:
                    out.append(("warn", "learning-signal", f"learning.md: unknown signal '{k}' (known: {', '.join(SIGNALS)})"))
    for f in vault.day_files():
        day = Day.load(f)
        for b in day.blocks:
            if "felt" in b.extra and _num(b.extra["felt"]) not in (1, 2, 3, 4, 5):
                out.append(("warn", "felt", f"{day.date} '{b.title}': felt must be 1-5"))
            if "why" in b.extra and b.extra["why"] not in WHY_TAGS:
                out.append(("warn", "why", f"{day.date} '{b.title}': why should be one of {', '.join(WHY_TAGS)}"))
        for k in ("woke", "slept"):
            v = day.front.get(k)
            if v not in (None, ""):
                try:
                    parse_time(str(v))
                except ValueError:
                    out.append(("warn", k, f"{day.date}: {k} {v!r} is not a time"))
    return out
