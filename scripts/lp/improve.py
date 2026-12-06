"""Proposals: things an older vault does by hand that the current engine can do properly.

`scripts/lifeplan update` (and `update --improve`) scans the vault with the DETECTORS below and PROPOSES each
improvement with a before/after. Nothing is written until the person approves ids (`--improve --apply ID[,ID]|all`);
approved changes go through the same backup as an upgrade (`--rollback` undoes them) and are checked afterwards (an
approved change that makes the vault validate worse is rolled back automatically). Dismissed ids are remembered in
`.lifeplan/dismissed.json`.

To add a detector (AGENTS.md): write `_detect_x(vault, root, today) -> [Proposal]`, register it in DETECTORS with the
schema version that ships it, and mention its id in that version's CHANGELOG section (a test enforces this).
"""
import collections
import datetime as dt
import hashlib
import json
import os
import re

from .model import BLOCK_RE, CHILD_RE, TIER_RANK, Day, Vault
from .recurrence import WEEKDAYS, Rule, nth_of_month, parse_commitments
from .util import fmt_time

MIN_OCCURRENCES = 3
STALE_DAYS = 70                 # a hand-written pattern that stopped this long ago is probably over
MIN_SUPPORT = 0.6               # share of the rule's dates (in the observed span) that really have the entry
SKIP_CATEGORIES = {"sleep", "goal", "rest", "prep"}
SKIP_TITLES = {"Breather", "Downtime"}


class Proposal:
    def __init__(self, detector, key, title, before, after, apply, result=""):
        self.detector, self.title, self.before, self.after, self.result = detector, title, before, after, result
        self.apply = apply          # fn(ctx) -> None; edits via ctx.write
        self.id = hashlib.sha1(f"{detector}|{key}".encode()).hexdigest()[:6]


def _short(dates, n=4):
    s = ", ".join(d.isoformat() for d in dates[:n])
    return s + (f" (+{len(dates) - n} more)" if len(dates) > n else "")


def _days(vault):
    """[(date, Day)] for every real daily note (demo notes marked `sample: true` are ignored)."""
    out = []
    for f in vault.day_files():
        d = Day.load(f)
        if not d.sample:
            out.append((d.date, d))
    return out


# ------------------------------------------------------------------ detector 1: hand-written repeats -> commitments.md
def _days_spec(weekdays):
    idx = sorted(WEEKDAYS.index(w) for w in weekdays)
    if len(idx) == 7:
        return "Daily"
    if idx == list(range(5)):
        return "Weekdays"
    if idx == [5, 6]:
        return "Weekends"
    runs, cur = [], [idx[0]]
    for i in idx[1:]:
        if i == cur[-1] + 1:
            cur.append(i)
        else:
            runs.append(cur)
            cur = [i]
    runs.append(cur)
    return ",".join(WEEKDAYS[r[0]] if len(r) < 3 else f"{WEEKDAYS[r[0]]}-{WEEKDAYS[r[-1]]}" for r in runs) if len(runs) == 1 or all(len(r) < 3 for r in runs) \
        else ",".join(WEEKDAYS[i] for i in idx)


def _candidates(obs):
    """Schedule candidates, simplest first: [(label, extra_keys, days_spec, Rule)]."""
    from .recurrence import _build_rule
    wds = {WEEKDAYS[d.weekday()] for d in obs}
    spec = _days_spec(wds)
    out = [("weekly", {}, spec)]
    if len(wds) == 1:
        pos = set()
        for d in obs:
            n, last = nth_of_month(d)
            pos.add(-1 if last is not None else n)
        if len(pos) <= 2 and not (pos >= {1, 2, 3, 4}):
            out.append(("nth", {"nth": ",".join(str(p) for p in sorted(pos, key=lambda x: (x < 0, x)))}, spec))
        first = obs[0]
        for n in (2, 3, 4):
            if all(((d - first).days // 7) % n == 0 and (d - first).days % 7 == 0 for d in obs):
                out.append((f"every {n} weeks", {"every": f"{n}w", "anchor": first.isoformat()}, spec))
        parities = {d.isocalendar()[1] % 2 for d in obs}
        if len(parities) == 1:
            out.append(("alternate weeks", {"weeks": "even" if parities == {0} else "odd"}, spec))
    mds = {d.day for d in obs}
    if len(mds) == 1:
        out.append(("monthly", {"monthday": str(next(iter(mds)))}, None))
    elif all((d + dt.timedelta(days=1)).month != d.month for d in obs):
        out.append(("monthly", {"monthday": "last"}, None))
    res = []
    for label, kv, spec_ in out:
        try:
            res.append((label, kv, spec_, _build_rule(spec_, dict(kv))))
        except Exception:
            continue
    return res


def _fit(obs, note_dates, have):
    """Best rule for observed dates `obs` (sorted): never contradicted by an existing note beyond a few exceptions."""
    span_a, span_b = obs[0], obs[-1]
    n_days = (span_b - span_a).days + 1
    best = None
    for rank, (label, kv, spec, rule) in enumerate(_candidates(obs)):
        if not all(rule.matches(d) for d in obs):
            continue
        matches = [span_a + dt.timedelta(days=i) for i in range(n_days) if rule.matches(span_a + dt.timedelta(days=i))]
        extras = [d for d in matches if d not in have]
        contradicted = [d for d in extras if d in note_dates]
        if len(contradicted) > max(1, int(0.15 * len(matches))):
            continue
        score = len(obs) / max(1, len(matches) - len(contradicted))
        if score < MIN_SUPPORT:
            continue
        if best is None or score > best[0] + 1e-9:
            best = (score, rank, label, kv, spec, contradicted)
    return best


def _commitment_line(key, label, kv, spec, exceptions):
    title, s, e, tier, loc, cat, with_ = key
    head = f"{spec} " if spec else ""
    parts = [f"- {head}{fmt_time(s)}-{fmt_time(e)}", title, f"tier={tier}"]
    if loc:
        parts.append(f"location={loc}")
    if cat:
        parts.append(f"category={cat}")
    if with_:
        parts.append(f"with={with_}")
    parts += [f"{k}={v}" for k, v in kv.items()]
    if exceptions:
        parts.append("except=" + ",".join(d.isoformat() for d in exceptions))
    return " | ".join(parts)


def _detect_recurrence(vault, root, today):
    notes = _days(vault)
    note_dates = {d for d, _ in notes}
    groups = collections.defaultdict(set)
    for d, day in notes:
        covered = {c.title for c in vault.commitments_on(d)}
        for b in day.blocks:
            if (not b.active or b.category in SKIP_CATEGORIES or b.title in SKIP_TITLES or b.title.startswith("Prep:")
                    or b.title in covered or b.extra.get("goal") or b.end <= b.start or b.end > 1440):
                continue
            groups[(b.title, b.start, b.end, b.tier, b.location, b.category, b.with_)].add(d)
    out = []
    for key, dates in sorted(groups.items(), key=lambda kv: kv[0][:3]):
        obs = sorted(dates)
        if len(obs) < MIN_OCCURRENCES or (obs[-1] - obs[0]).days < 7:
            continue
        if obs[-1] < today - dt.timedelta(days=STALE_DAYS):
            continue
        fit = _fit(obs, note_dates, dates)
        if fit is None:
            continue
        _, _, label, kv, spec, exc = fit
        line = _commitment_line(key, label, kv, spec, exc)
        if parse_commitments(line + "\n")[2]:
            continue
        title, s, e = key[:3]
        where = f" at {key[4]}" if key[4] else ""
        before = [f"'{title}' {fmt_time(s)}-{fmt_time(e)}{where} is typed into {len(obs)} separate daily notes: {_short(obs)}"]
        after = [f"commitments.md gets one line ({label}):", "  " + line]

        def apply(ctx, line=line):
            text = ctx.read("commitments.md") if ctx.exists("commitments.md") else "# Commitments\n\n"
            nl = "\r\n" if "\r\n" in text else "\n"
            ctx.write("commitments.md", text.rstrip("\r\n") + nl + line + nl)
        out.append(Proposal("recurrence", f"{key}|{line}", f"Make '{title}' a recurring commitment ({label})", before, after, apply,
                            "New days will include it automatically. Notes you already have stay exactly as they are."))
    return out


# ------------------------------------------------------------------ detector 2: back-to-back blocks in one place -> a container
def _runs(day):
    """Runs of >= 3 consecutive plain, planned blocks at the same away-from-home place with small gaps."""
    blocks = sorted((b for b in day.blocks if b.active), key=lambda b: (b.start, b.end))
    runs, cur = [], []
    for b in blocks:
        ok = (b.location and b.location.lower() not in ("any", "*") and b.status == "planned" and not b.children
              and not any(k in b.extra for k in ("return_buffer", "buffer_after", "actual", "after", "prep"))
              and b.category != "sleep")
        if ok and cur and b.location == cur[-1].location and b.tier == cur[-1].tier and 0 <= b.start - cur[-1].end <= 20 \
                and b.travel_buffer == 0:
            cur.append(b)
            continue
        if len(cur) >= 3:
            runs.append(cur)
        cur = [b] if ok else []
    if len(cur) >= 3:
        runs.append(cur)
    return runs


def _detect_container(vault, root, today):
    sigs = collections.defaultdict(list)
    for d, day in _days(vault):
        if d < today:
            continue
        for run in _runs(day):
            sigs[(run[0].location, tuple((b.title, b.start, b.end) for b in run))].append((d, run))
    out = []
    for (loc, parts), found in sorted(sigs.items(), key=lambda kv: kv[1][0][0]):
        if len(found) < 2:
            continue
        first = found[0][1][0]
        title = f"{loc} day"
        s, e = parts[0][1], parts[-1][2]
        before = [f"{len(parts)} back-to-back blocks at {loc} ({fmt_time(s)}-{fmt_time(e)}) repeat on {len(found)} days: "
                  f"{_short([d for d, _ in found])}"]
        after = [f"Each of those days gets one '{title}' block {fmt_time(s)}-{fmt_time(e)} holding them as children:",
                 f"  - {fmt_time(s)}-{fmt_time(e)} | {title} | tier={first.tier} | ...",
                 *[f"      - {fmt_time(b[1])}-{fmt_time(b[2])} | {b[0]}" for b in parts]]

        def apply(ctx, found=found, title=title, loc=loc):
            for d, run in found:
                rel = os.path.join("daily", f"{d.isoformat()}.md")
                text = ctx.read(rel)
                nl = "\r\n" if "\r\n" in text else "\n"
                lines = text.split(nl)
                originals = {b.to_line().strip(): b for b in run}
                idx = [i for i, ln in enumerate(lines) if _same_block(ln, run)]
                if len(idx) != len(run):
                    continue            # the note changed since the scan: leave it alone
                first = run[0]
                cats = [b.category for b in run if b.category]
                cat = max(set(cats), key=cats.count) if cats else ""
                head = f"- {fmt_time(run[0].start)}-{fmt_time(run[-1].end)} | {title} | tier={first.tier} | " \
                       f"travel_buffer={first.travel_buffer} | status=planned | location={loc}" + (f" | category={cat}" if cat else "")
                kids = []
                for b in run:
                    extra = {k: v for k, v in b.extra.items() if k not in ("location",)}
                    seg = [b.title] + ([f"category={extra.pop('category')}"] if "category" in extra else []) + \
                          [f"{k}={v}" for k, v in extra.items()]
                    kids.append(f"  - {fmt_time(b.start)}-{fmt_time(b.end)} | " + " | ".join(seg))
                new = lines[:idx[0]] + [head] + kids + [ln for i, ln in enumerate(lines[idx[0]:], idx[0]) if i not in idx]
                ctx.write(rel, nl.join(new))
        out.append(Proposal("container", f"{loc}|{parts}", f"Group the {loc} blocks into one '{title}' block", before, after, apply,
                            "The group moves, travels and is protected as one; each part keeps its own status."))
    return out


def _same_block(line, run):
    if not (line.startswith("- ") and BLOCK_RE.match(line.strip())):
        return False
    try:
        b = Day.from_text("---\ndate: 2000-01-01\n---\n" + line).blocks[0]
    except Exception:
        return False
    return any(b.to_line() == r.to_line() for r in run)


def _set_fm(text, key, value):
    return re.sub(rf"^{key}\s*:[^#\n]*", f"{key}: {value}", text, count=1, flags=re.M)


def _detect_learning(vault, root, today):
    """A vault with a few weeks of logged days that has not switched on the learning layer / coaching: offer it (never switch it on silently)."""
    from . import learning as Lr
    cfg = Lr.Settings(vault)
    if not cfg.exists:
        return []
    days = _days(vault)
    real = [d for d, day in days if d < today and day.blocks]
    done_actual = sum(1 for d, day in days if d < today for b in day.blocks if b.status == "done" and b.actual and b.tier != "ANCHOR")
    out = []
    if len(real) >= 14 and done_actual >= 8 and cfg.state != "on":
        def apply(ctx):
            ctx.write("learning.md", _set_fm(ctx.read("learning.md"), "learning", "on"))
        out.append(Proposal("learning", "on", "Turn on the learning layer (it learns how you work, only ever proposes)",
                            [f"learning.md says learning: {cfg.state}; you have {len(real)} logged days and {done_actual} finished blocks with actual times"],
                            ["learning: on. Then `scripts/lifeplan learn` records a readable ledger (categories only, never titles) and lists patterns for you to approve or decline"],
                            apply, "Nothing changes in your plan until you approve a specific pattern. Switch off any time: `learn off`."))
    cs = str(cfg.fm.get("coaching", "ask")).strip().lower()
    if len(real) >= 14 and cs != "on":
        def apply_c(ctx):
            ctx.write("learning.md", _set_fm(ctx.read("learning.md"), "coaching", "on"))
        out.append(Proposal("learning", "coaching", "Turn on coaching (gentle heads-ups when something keeps slipping)",
                            [f"learning.md says coaching: {cs}"],
                            ["coaching: on. I mention patterns like a task slipping again and again or a goal falling short, at most 3 a week, each at most 3 times, with options; I never change anything myself"],
                            apply_c, "Mute one with `coach snooze ID` / `coach dismiss ID`, one pattern with `coach pattern NAME off`, everything with `coach off`."))
    return out


# detector id -> (schema version that ships it, what it looks for, function)
DETECTORS = {
    "recurrence": (6, "entries typed by hand into several daily notes that one commitments.md rule (weekly, nth weekday, every N weeks, "
                      "alternate weeks, monthly) now expresses", _detect_recurrence),
    "learning": (8, "a vault with weeks of logged days that has not yet switched on the learning layer or coaching (offered, never enabled silently)", _detect_learning),
    "container": (6, "the same run of back-to-back blocks at one place on several days that can be one block with children", _detect_container),
}


# ------------------------------------------------------------------ dismissed ids
def _dismissed_path(root):
    return os.path.join(root, ".lifeplan", "dismissed.json")


def dismissed(root):
    try:
        with open(_dismissed_path(root), encoding="utf-8") as f:
            return set(json.load(f))
    except (OSError, ValueError):
        return set()


def dismiss(root, ids):
    cur = dismissed(root) | set(ids)
    os.makedirs(os.path.dirname(_dismissed_path(root)), exist_ok=True)
    with open(_dismissed_path(root), "w", encoding="utf-8") as f:
        json.dump(sorted(cur), f)


def detect(root, today=None, since=0):
    """All current proposals (minus dismissed ones). `since`: only detectors shipped after that schema version."""
    today = today or dt.date.today()
    vault = Vault(root)
    gone = dismissed(root)
    out = []
    for name, (ver, _, fn) in DETECTORS.items():
        if ver > since:
            out += [p for p in fn(vault, root, today) if p.id not in gone]
    return out


def describe(p):
    lines = [f"[{p.id}] {p.title}"]
    lines += ["    before: " + p.before[0]] + ["            " + x for x in p.before[1:]]
    lines += ["    after:  " + p.after[0]] + ["            " + x for x in p.after[1:]]
    if p.result:
        lines.append("    effect: " + p.result)
    return lines


def _error_count(root, today):
    from .validate import has_errors, validate_commitments, validate_vault
    n = 0
    for _, issues in validate_vault(root).items():
        n += sum(1 for i in issues if i.level == "error")
    n += sum(1 for i in validate_commitments(root, today, 60) if i.level == "error")
    return n


def apply_ids(root, ids, today=None, out=print):
    """Apply the approved proposals with a backup; roll back if the vault validates worse afterwards. Returns exit code."""
    from . import migrations as M
    today = today or dt.date.today()
    props = detect(root, today)
    by = {p.id: p for p in props}
    chosen = list(by.values()) if ids == ["all"] else [by[i] for i in ids if i in by]
    missing = [i for i in ids if i != "all" and i not in by]
    for i in missing:
        out(f"no current proposal with id {i} (it may already be applied or dismissed; run --improve to list them)")
    if not chosen:
        return 2 if missing else 0
    before = _error_count(root, today)
    c = M.Ctx(root, today)
    for p in chosen:
        p.apply(c)
    cur = M.read_version(root)
    bdir = M.apply(root, c, cur)
    after = _error_count(root, today)
    if after > before:
        stamp, *_ = M.rollback(root, os.path.basename(bdir))
        out(f"Rolled back: the change would have added {after - before} validation error(s) ({stamp}). Nothing was kept.")
        return 1
    for p in chosen:
        out(f"applied [{p.id}] {p.title}")
    out(f"backup: {os.path.relpath(bdir, root)}  (undo with `scripts/lifeplan update --rollback`)")
    return 0


def run(root, today=None, apply=None, dismiss_ids=None, out=print, since=0):
    """`--improve`: list proposals; with `apply` ids ('all' or a list), apply them; with `dismiss_ids`, hide them."""
    today = today or dt.date.today()
    if dismiss_ids:
        dismiss(root, dismiss_ids)
        out(f"dismissed: {', '.join(dismiss_ids)} (they will not be proposed again)")
        return 0
    if apply:
        return apply_ids(root, apply, today, out)
    props = detect(root, today, since)
    if not props:
        out("Improvements: nothing to propose. Your vault already uses what this engine offers.")
        return 0
    out(f"Improvements you can approve ({len(props)}); nothing has been changed:")
    for p in props:
        for ln in describe(p):
            out("  " + ln)
    out("Approve with: scripts/lifeplan update --improve --apply ID[,ID]   (or --apply all)   |   hide one: --dismiss ID")
    return 0
