"""Deterministic replanning helpers: the rules in skill/rules/replanning.md as code.

An LLM agent following the markdown rules should produce plans that satisfy the
same invariants; this module is the reference implementation the tests exercise.
"""
import datetime as dt
import re

from .model import Block, InboxItem, Vault, resolve_locations
from .util import DAY, fmt_time, parse_time, round_up

AUTO_MAX_SHIFT = 30   # PROTECTED: minutes; larger shifts need approval
HORIZON_DAYS = 7      # how far ahead blocks may be deferred
STEP = 5              # placement granularity in minutes


class Option:
    def __init__(self, label, description, days, changes, recommended=False,
                 inbox_add=None):
        self.label, self.description, self.days = label, description, days
        self.changes, self.recommended = changes, recommended
        self.inbox_add = inbox_add or []


class Result:
    def __init__(self):
        self.kind = "plan"            # plan | clarify | nochange
        self.fits = True
        self.auto_apply = False
        self.reasons = []             # why approval is needed
        self.summary = ""             # short "what moved and why"
        self.changes = []             # log lines for the day note
        self.days = {}                # date -> Day (new versions)
        self.before = {}              # date -> Day (versions before)
        self.options = []             # for can't-fit / conflicts
        self.question = None
        self.inbox_add = []           # InboxItem to append
        self.inbox_done = []          # titles scheduled from the inbox
        self.attention = []           # things only the user can do
        self.moved = []               # (title, old_start, new_start)
        self.dropped = []             # titles cut
        self.deferred = []            # (title, date): existing blocks pushed to another day
        self.scheduled = []           # (title, date): new items placed on a later day

    @property
    def needs_approval(self):
        return self.kind == "plan" and not self.auto_apply


# ---------------------------------------------------------------- placement
def _item_loc(item):
    """Items without a location key are portable ('any'); an explicit '' means home."""
    return item["location"] if "location" in item else "any"


def occupancy(profile, blocks):
    """Sorted [(start, end, effective_location, return_buffer, anchor_travel_floor)]. Includes 'at home until wake', 'home from
    bedtime' (so the trip home must fit before sleep), blocked ranges and overnight carry-in. `end` includes
    a block's buffer_after."""
    items = sorted((b for b in blocks if b.active and b.category != "sleep" and b.end > b.start),
                   key=lambda b: (b.eff_start, b.eff_end))
    locs = resolve_locations(profile, items)
    out = [(0, profile.wake, profile.home, 0, 0)]
    for b in items:
        out.append((b.eff_start, b.eff_end + b.buffer_after, locs[id(b)], b.return_buffer,
                    b.travel_buffer if b.tier == "ANCHOR" else 0))
    out.append((profile.sleep, profile.sleep + 1, profile.home, 0, 0))
    for s_, e_, l_ in profile.extra_busy:
        out.append((s_, e_, l_ or profile.home, 0, 0))
    return sorted(out)


def find_slot(profile, occ, dur, lower, upper, loc="", step=STEP, rb=0, ba=0):
    """Earliest start >= lower with end <= upper that overlaps nothing and leaves enough travel time
    both BEFORE it (from the previous block) and AFTER it (to the next block, or home before bed)."""
    t = round_up(max(lower, profile.wake), step)
    while t + dur + ba <= upper:
        end = t + dur + ba          # the candidate's own buffer_after is reserved too
        ok, pred, succ = True, None, None
        for s, e, l, r, tb in occ:
            if s < end and e > t:
                ok = False
                break
            if e <= t and (pred is None or e >= pred[1]):
                pred = (s, e, l, r, tb)
            if s >= end and (succ is None or s < succ[0]):
                succ = (s, e, l, r, tb)
        if ok:
            pl = pred[2] if pred else profile.home
            raw = (loc or "")
            cl = pl if raw.lower() in ("any", "*") else (raw or profile.home)
            if pred and cl != pl and t - pred[1] < max(profile.travel(pl, cl, pred[1]), pred[3]):
                ok = False
            if ok and succ and succ[2] != cl and succ[0] - end < max(profile.travel(cl, succ[2], end), rb, succ[4]):
                ok = False
        if ok:
            return t
        t += step
    return None


def find_slot_item(profile, occ, item, lower, upper):
    """find_slot for an inbox-style item: tries the full duration, then shrinks towards `min_duration`
    (from `duration=45-90`). Sets item["duration"] to what was actually placed."""
    rb = int(item.get("return_buffer", 0) or 0)
    ba = int(item.get("buffer_after", 0) or 0)
    t = find_slot(profile, occ, item["duration"], lower, upper, _item_loc(item), rb=rb, ba=ba)
    lo = item.get("min_duration")
    if t is None and lo and lo < item["duration"]:
        t = find_slot(profile, occ, lo, lower, upper, _item_loc(item), rb=rb, ba=ba)
        if t is not None:
            item["duration"] = lo
            item["note"] = (item.get("note", "") + " shortened to fit").strip()
    return t


def _energy_penalty(profile, item, t):
    """0 when an item's `energy` need matches the time of day, else 1 (used only to break ties)."""
    need = item.get("energy")
    if not need and (item.get("category") or "").lower() in getattr(profile, "learned_focus", ()):
        need = "high"                  # an approved best-time insight: this kind of work belongs in the high-energy window
    if not need or need not in ("high", "low"):
        return 0
    wins = profile.energy_windows(need)
    if not wins:
        return 0
    end = t + item["duration"]
    return 0 if any(a <= t and end <= b for a, b in wins) else 1


def _dep_end(blocks, title):
    ends = [b.eff_end + b.buffer_after for b in blocks if b.active and b.title == title]
    return max(ends) if ends else 0


def fix_travel_buffers(profile, blocks, now=0):
    """Set travel_buffer (trip out) on non-anchor planned blocks from the profile's travel times."""
    items = sorted((x for x in blocks if x.active and x.category != "sleep" and x.end > x.start),
                   key=lambda b: (b.eff_start, b.eff_end))
    locs = resolve_locations(profile, items)
    last, last_end = profile.home, profile.wake
    for b in items:
        loc = locs[id(b)]
        if b.status == "planned":
            need = profile.travel(last, loc, last_end) if loc != last else 0
            # anchors keep (or grow) their buffer; their time, tier and location are never touched
            b.travel_buffer = max(b.travel_buffer, need) if b.tier == "ANCHOR" else need
        last, last_end = loc, b.eff_end


def _mk_block(item, start):
    extra = {k: item[k] for k in ("priority", "energy", "after", "return_buffer", "buffer_after", "due") if item.get(k) not in (None, "")}
    return Block(start, start + item["duration"], item["title"], item.get("tier", "FLEXIBLE"), 0, "planned",
                 location=_item_loc(item), category=item.get("category", ""),
                 **{"with": item.get("with", ""), "note": item.get("note", ""), **extra})


class Solve:
    def __init__(self):
        self.blocks = []     # final list
        self.failed = []     # Blocks (existing) or dict-items (new) that could not be placed
        self.dropped = []    # droppable blocks cut
        self.moved = []      # (old Block, new Block)
        self.placed_new = []  # new Blocks


def _place_flex(profile, blocks, flex, now, upper):
    """Slide FLEXIBLE blocks later (never earlier) into the first slot that fits."""
    blocks, failed, moved = list(blocks), [], []
    for f in flex:
        dep = f.extra.get("after")
        lower = max(f.start, now, _dep_end(blocks, dep) if dep else 0)
        t = find_slot(profile, occupancy(profile, blocks), f.duration, lower, upper, f.location,
                      rb=f.return_buffer, ba=f.buffer_after)
        if t is None:
            failed.append(f)
            continue
        nf = f.copy()
        nf.start, nf.end = t, t + f.duration
        blocks.append(nf)
        if t != f.start:
            moved.append((f, nf))
    return blocks, failed, moved


def _candidates(profile, blocks, item, lower, upper):
    occ, out, t = occupancy(profile, blocks), [], lower
    while True:
        s = find_slot(profile, occ, item["duration"], t, upper, _item_loc(item), rb=int(item.get("return_buffer", 0) or 0),
                      ba=int(item.get("buffer_after", 0) or 0))
        if s is None:
            return out
        out.append(s)
        t = s + STEP


def solve_day(profile, blocks, now, new_items=(), cut_extra=(), allow_cut=True):
    """Core algorithm (see rules/replanning.md).

    1. ANCHORs, finished/started blocks never move.
    2. New items are placed first, each in the slot that disturbs the day least
       (fewest blocks that cannot be re-placed, then least total shift, then earliest).
    3. FLEXIBLE blocks slide later around them (travel time and sleep respected).
    4. DROPPABLE blocks are cut only if that is the only way everything else fits
       (latest first); a droppable that merely collides is moved if possible.
    """
    blocks = [b.copy() for b in blocks]
    movable = lambda b: b.status == "planned" and b.tier != "ANCHOR" and b.start >= now
    frozen = [b for b in blocks if not movable(b)]
    cut_titles = set(cut_extra)
    flex_all = sorted((b for b in blocks if movable(b) and b.tier == "FLEXIBLE"), key=lambda b: b.start)
    extra_cut = [b for b in flex_all if b.title in cut_titles]
    flex = [b for b in flex_all if b.title not in cut_titles]
    drops = sorted((b for b in blocks if movable(b) and b.tier == "DROPPABLE"), key=lambda b: b.start)
    cut_order = sorted(drops, key=lambda b: (-b.priority, -b.start))   # lowest priority first, then latest
    upper = profile.sleep
    frozen_active = [b for b in frozen if b.active]

    first = None
    for k in range(len(cut_order) + 1 if allow_cut else 1):
        cut = {id(b) for b in cut_order[:k]}
        kept = [d for d in drops if id(d) not in cut]
        out = Solve()
        fixed, late = list(frozen_active), []
        for d in kept:
            clash = any(d.start < f.eff_end and d.end > f.eff_start for f in frozen_active + [x for x in fixed if x.tier == "DROPPABLE"])
            if not clash:       # too little travel time next to an earlier droppable also counts as a clash
                for x in frozen_active + [y for y in fixed if y.tier == "DROPPABLE"]:
                    if x.eff_end <= d.start:
                        a_, b_ = x.location, d.location
                        if a_ and b_ and "any" not in (a_.lower(), b_.lower()) and a_ != b_ \
                                and d.start - x.eff_end < profile.travel(a_, b_, x.eff_end):
                            clash = True
            (late if clash else fixed).append(d)
        chosen = []
        for item in new_items:
            lower = max(now, item.get("earliest", 0))
            if item.get("start") is not None:
                lower = max(item["start"], now)
            up = min(upper, item.get("latest_end", upper))
            if item.get("after"):
                lower = max(lower, _dep_end(fixed + chosen, item["after"]))
            cands = _candidates(profile, fixed + chosen, item, lower, up)
            lo_d = item.get("min_duration")
            if not cands and lo_d and lo_d < item["duration"]:
                item = {**item, "duration": lo_d, "note": (item.get("note", "") + " shortened to fit").strip()}
                cands = _candidates(profile, fixed + chosen, item, lower, up)
            if item.get("start") is not None and not item.get("after"):
                cands = cands[:1]  # a requested time: take the nearest feasible slot (with `after`, the first one after the predecessor)
            best = None
            for t in cands:
                nb = _mk_block(item, t)
                pb, failed, moved = _place_flex(profile, fixed + chosen + [nb], flex, now, upper)
                if item.get("after") and nb.start < _dep_end([x for x in pb if x is not nb], item["after"]):
                    continue        # the predecessor (a movable block) ends up after this slot
                cost = (len(failed), sum(abs(n.start - o.start) for o, n in moved), _energy_penalty(profile, item, t), t)
                if best is None or cost < best[0]:
                    best = (cost, nb)
            if best is None:
                out.failed.append(item)
                continue
            chosen.append(best[1])
            out.placed_new.append(best[1])
        placed, failed, moved = _place_flex(profile, fixed + chosen, flex, now, upper)
        out.failed += failed
        out.moved += moved
        for d in late:
            t = find_slot(profile, occupancy(profile, placed), d.duration, max(d.start, now), upper, d.location, rb=d.return_buffer, ba=d.buffer_after)
            if t is None:
                cut.add(id(d))
                continue
            nd = d.copy()
            nd.start, nd.end = t, t + d.duration
            placed.append(nd)
            if t != d.start:
                out.moved.append((d, nd))
        out.dropped = [b for b in drops if id(b) in cut]
        for b in out.dropped:
            c = b.copy()
            c.status, c.extra["note"] = "skipped", "dropped to make room"
            placed.append(c)
        for b in extra_cut:
            c = b.copy()
            c.status, c.extra["note"] = "skipped", "back to inbox"
            placed.append(c)
        out.blocks = _dedupe(placed, [b for b in frozen if not b.active])
        if first is None:
            first = out
        if not out.failed:
            return out
    return first  # nothing worked: report the attempt that cuts nothing


def _dedupe(blocks, inactive):
    seen, res = set(), []
    for b in list(blocks) + list(inactive):
        if id(b) not in seen:
            seen.add(id(b))
            res.append(b)
    return res


def anchor_conflicts(blocks, profile=None):
    """Pairs of immovable active blocks that overlap or leave too little travel time between them."""
    fixed = sorted((b for b in blocks if b.active and (b.tier == "ANCHOR" or b.status == "done")),
                   key=lambda b: b.eff_start)
    locs = resolve_locations(profile, fixed) if profile else {}
    out = []
    for i, a in enumerate(fixed):
        for b in fixed[i + 1:]:
            if b.eff_start < a.eff_end and b.eff_end > a.eff_start:
                out.append((a, b))
        if profile and i + 1 < len(fixed):
            nxt = fixed[i + 1]
            if (a.tier == "ANCHOR" or nxt.tier == "ANCHOR") and nxt.eff_start >= a.eff_end and (a, nxt) not in out:
                la, ln = locs[id(a)], locs[id(nxt)]
                if la != ln and nxt.eff_start - a.eff_end < max(profile.travel(la, ln, a.eff_end), a.return_buffer):
                    out.append((a, nxt))
    return out


# ---------------------------------------------------------------- spill
def spill(vault, work, items, after, due=None, horizon=HORIZON_DAYS):
    """Place items (dicts) on days after `after`. Returns (placed[(item, date, start)], unplaced)."""
    placed, unplaced = [], list(items)
    for n in range(1, horizon + 1):
        d = after + dt.timedelta(days=n)
        if not unplaced:
            break
        day = work.day(d)
        remaining = []
        for it in unplaced:
            idue = _parse_due(it.get("due")) or due   # an item's own hard deadline wins over the group's
            if idue and d > idue[0]:
                remaining.append(it)   # past its deadline: never placed here, the caller flags it
                continue
            prof_d = vault.profile_for(d, day)
            occ = occupancy(prof_d, day.blocks)
            up = prof_d.sleep
            if idue and d == idue[0] and idue[1] is not None:
                up = min(up, idue[1])
            t = find_slot_item(prof_d, occ, it, prof_d.wake + prof_d.morning_buffer, up)
            if t is None:
                remaining.append(it)
                continue
            b = _mk_block(it, t)
            day.blocks.append(b)
            fix_travel_buffers(prof_d, day.blocks, 0)
            placed.append((it, d, t))
        unplaced = remaining
        if not unplaced:
            break
    return placed, unplaced


class Work:
    """Working copies of day notes, loaded lazily."""

    def __init__(self, vault):
        self.vault, self._days, self._orig = vault, {}, {}

    def day(self, date):
        if date not in self._days:
            d = self.vault.load_day(date)
            self._orig[date] = d.copy()
            self._days[date] = d
            d.blocks = [b.copy() for b in d.blocks]
        return self._days[date]

    @property
    def touched(self):
        return self._days

    def original(self, date):
        self.day(date)
        return self._orig[date]


def block_to_item(b):
    return {"title": b.title, "duration": b.duration, "tier": b.tier if b.tier != "ANCHOR" else "FLEXIBLE",
            "category": b.category, "location": b.location, "with": b.with_, "note": "moved from another day",
            **({"due": b.extra["due"]} if b.extra.get("due") else {})}


# ---------------------------------------------------------------- events
def _find_block(day, title, only_planned=True):
    """Find a block by title substring; planned ones win, then done ones."""
    t = title.lower()
    cands = [b for b in day.blocks if t in b.title.lower() and b.status in ("planned", "done")]
    cands.sort(key=lambda b: b.status != "planned")
    return cands[0] if cands else None


def _adjusted_duration(vault, item):
    mult = vault.multiplier(item.get("category", ""))
    if mult != 1.0 and not item.get("exact"):
        d = round_up(item["duration"] * mult, 5)
        learned = vault.learned.pad(item.get("category", "")) is not None
        item["note"] = (item.get("note", "") + (f" estimate x{mult:g} (padding you approved)" if learned else f" estimate x{mult:g} from history")).strip()
        item["duration"] = d
    return item


def replan(vault, date, now, event):
    """Apply one event to the vault's plan *in memory*. Returns a Result.

    event keys by type:
      extend   block, minutes
      add      title, duration, [tier, category, location, with, earliest, start, due]
      free_time from, to           (fill with inbox items)
      cancel   block [, fill]
      sick     [from, days]
      reset    (stuff slipped: put unstarted past-due blocks back into the rest of today from now)
      rollover (evening shutdown: carry unfinished blocks to the next days)
      unclear  (needs one clarifying question)
    """
    if isinstance(now, str):
        now = parse_time(now)
    typ = event.get("type")
    res = Result()
    work = Work(vault)
    prof = vault.profile_for(date)
    day = work.day(date)

    if typ == "unclear":
        res.kind = "clarify"
        res.question = event.get("question") or "What changed - did something take longer, get cancelled, or is something new?"
        res.summary = "Not enough detail to re-plan. Plan left unchanged. Question: " + res.question
        res.auto_apply = True
        return res

    new_items, cause = [], ""
    if typ == "extend":
        b = _find_block(day, event["block"])
        if b is None:
            return _clarify(res, f"I can't find a block like '{event['block']}' today. Which one?")
        new_end = b.eff_end + int(event["minutes"])
        unstarted = b.tier != "ANCHOR" and b.start > now and not b.actual
        if b.tier != "ANCHOR" and not unstarted:
            # a flexible block can never run into an anchor: the anchor wins, record the overrun up to it
            walls = [a.eff_start for a in day.blocks if a is not b and a.active and a.tier == "ANCHOR"
                     and a.eff_start >= b.eff_start and a.eff_start < new_end]
            if walls and min(walls) < new_end:
                new_end = max(b.eff_end, min(walls))
                res.attention.append(f"'{b.title}' can't run past an anchor that starts at {fmt_time(new_end)}; "
                                     "I recorded it as ending there. Tell me if you were actually late to it.")
        if not unstarted and new_end > prof.sleep:
            new_end = max(b.eff_end, prof.sleep)
            res.attention.append(f"'{b.title}' can't run past bedtime ({fmt_time(prof.sleep)}); sleep is protected, "
                                 "so I recorded it as ending then.")
        if unstarted:
            b.end = new_end            # not started yet: it is simply a longer block (movable like any other)
        else:
            b.extra["actual"] = f"{fmt_time(b.eff_start)}-{fmt_time(new_end)}"
        cause = f"'{b.title}' ran {event['minutes']} min long"
        res.changes += _swallow(day, b, now, prof, res)
        if b.tier == "ANCHOR":
            conflicts = [(a, c) for a, c in anchor_conflicts(day.blocks, prof) if b in (a, c)]
            if conflicts:
                return _anchor_conflict_options(vault, work, res, date, now, b, conflicts, int(event["minutes"]))
    elif typ == "add":
        item = dict(event)
        item.setdefault("tier", "FLEXIBLE")
        for k in ("earliest", "start"):
            if isinstance(item.get(k), str):
                item[k] = parse_time(item[k])
        item = _adjusted_duration(vault, item)
        due = _parse_due(item.get("due"))
        cause = f"new item '{item['title']}'"
        if item["tier"] == "ANCHOR" and item.get("start") is not None:
            nb = _mk_block(item, item["start"])
            day.blocks.append(nb)
            conflicts = [c for c in anchor_conflicts(day.blocks, prof) if nb in c]
            gap = _gap_violation(prof, day.blocks, nb)
            if conflicts or gap:
                day.blocks.remove(nb)
                item["tier"] = "FLEXIBLE"
                item["earliest"] = item["start"]
                item.pop("start")
                return _options_for_failure(vault, res, date, now, [b.copy() for b in day.blocks], [item], [], cause, forced=True,
                                            why=f"'{item['title']}' can't go at {fmt_time(nb.start)} (it collides with an anchor or travel time)")
            res.changes.append(f"{fmt_time(now)} Added anchor '{nb.title}' {fmt_time(nb.start)}-{fmt_time(nb.end)}.")
            new_items = []
        elif due and due[0] > date:
            new_items = [item]
            item["_due"] = due
        else:
            if due and due[1] is not None:
                item["latest_end"] = due[1]
            new_items = [item]
    elif typ == "pause":
        b = _find_block(day, event["block"])
        if b is None:
            return _clarify(res, f"I can't find a block like '{event['block']}' today. Which one?")
        if not (b.start < now < b.end):
            return _clarify(res, f"'{b.title}' is not running now ({fmt_time(b.start)}-{fmt_time(b.end)}), so there is nothing to pause. Did you mean something else?")
        rest = b.end - now
        if event.get("remaining"):
            rest = int(event["remaining"])
        b.extra["actual"] = f"{fmt_time(b.start)}-{fmt_time(now)}"
        b.status = "done"
        b.extra["note"] = "paused; rest rescheduled"
        item = block_to_item(b)
        item["title"] = b.title + " (rest)"
        item["duration"] = rest
        item["note"] = f"second part of '{b.title}'"
        item["tier"] = b.tier if b.tier != "ANCHOR" else "FLEXIBLE"
        item["earliest"] = now
        new_items = [item]
        cause = f"'{b.title}' paused at {fmt_time(now)} ({rest} min left)"
        res.changes.append(f"{fmt_time(now)} '{b.title}' paused after {now - b.start} min (recorded as done).")
    elif typ in ("free_time", "cancel"):
        return _fill_window(vault, work, res, date, now, event)
    elif typ == "sick":
        return _sick(vault, work, res, date, now, event)
    elif typ == "rollover":
        return _rollover(vault, work, res, date, now)
    elif typ == "reset":
        new_items, cause = _reset_items(day, now, res)
        if not new_items:
            res.kind = "nochange"
            res.auto_apply = True
            res.summary = "Nothing has slipped, so nothing to reset. The rest of today stands as planned."
            return res
    else:
        return _clarify(res, f"I don't know how to handle event type {typ!r}.")

    # place the new item(s) (today first)
    today_items = [i for i in new_items]
    for i in today_items:
        if "_due" in i:  # due later than today: still try today first
            i["latest_end"] = prof.sleep
    sol = solve_day(prof, day.blocks, now, today_items)
    spilled_new = []
    if any("_due" in i for i in today_items) and (sol.failed or sol.dropped or sol.moved):
        # due later: do not disturb today, find room on a later day instead
        sol = solve_day(prof, day.blocks, now, [])
        placed, un = spill(vault, work, today_items, date, due=today_items[0]["_due"])
        if not un:
            spilled_new = placed
        else:
            return _options_for_failure(vault, res, date, now, [b.copy() for b in day.blocks], un, [], cause)
    if sol.failed:
        # items with a later due date may spill; others -> options
        later = [i for i in sol.failed if isinstance(i, dict) and "_due" in i]
        if later and len(later) == len(sol.failed):
            placed, un = spill(vault, work, later, date, due=later[0]["_due"])
            if not un:
                spilled_new = placed
                sol.failed = []
            else:
                return _options_for_failure(vault, res, date, now, [b.copy() for b in day.blocks], un, [], cause)
        else:
            fx = [f for f in sol.failed]
            return _options_for_failure(vault, res, date, now, [b.copy() for b in day.blocks],
                                        [f for f in fx if isinstance(f, dict)],
                                        [f for f in fx if isinstance(f, Block)], cause)
    return _finish_success(vault, work, res, date, now, day, sol, cause, spilled_new)


SLIP_SKIP_CATEGORIES = {"meal", "lunch", "break", "rest", "downtime", "walk"}


def _reset_items(day, now, res):
    """`reset`: 'start the rest of today from now'. A planned block that was due before now and was never started or logged
    has slipped. It is not failed or cut: it goes back into the rest of today as a new item from now on (at its `min=`
    length if the full length no longer fits), and the original is marked skipped with a neutral note. Meals and rest
    are not re-placed. Anchors, running and finished blocks are untouched."""
    items = []
    slipped = [b for b in day.blocks if b.status == "planned" and b.tier != "ANCHOR" and not b.actual
               and b.end <= now and b.category not in SLIP_SKIP_CATEGORIES]
    slipped.sort(key=lambda b: (b.extra.get("must") != "yes", b.start))
    for b in slipped:
        item = block_to_item(b)
        item["note"] = "re-planned from now"
        item["earliest"] = now
        try:
            lo = int(b.extra.get("min", 0) or 0)
        except (TypeError, ValueError):
            lo = 0
        if 0 < lo < b.duration:
            item["min_duration"] = lo
        for k in ("priority", "energy", "must", "min"):
            if b.extra.get(k):
                item[k] = b.extra[k]
        items.append(item)
        b.status = "skipped"
        b.extra["note"] = "slipped; re-planned from now"
        res.changes.append(f"{fmt_time(now)} '{b.title}' did not start; put back into the rest of today.")
    return items, f"reset from {fmt_time(now)}"


def _clarify(res, q):
    res.kind = "clarify"
    res.question = q
    res.summary = "Plan left unchanged. Question: " + q
    res.auto_apply = True
    return res


def _parse_due(s):
    if not s:
        return None
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}:\d{2}))?", str(s))
    if not m:
        return None
    return dt.date.fromisoformat(m.group(1)), (parse_time(m.group(2)) if m.group(2) else None)


def _gap_violation(profile, blocks, nb):
    occ = occupancy(profile, [b for b in blocks if b is not nb])
    return find_slot(profile, occ, nb.duration, nb.start, nb.start + nb.duration + nb.buffer_after, nb.location, rb=nb.return_buffer, ba=nb.buffer_after) is None


def _finish_success(vault, work, res, date, now, day, sol, cause, spilled_new=()):
    prof = vault.profile_for(date)
    day.blocks = sol.blocks
    fix_travel_buffers(prof, day.blocks, now)
    for nb in sol.placed_new:
        res.changes.append(f"{fmt_time(now)} Added '{nb.title}' {fmt_time(nb.start)}-{fmt_time(nb.end)}"
                           f" ({cause}).")
    for it, d, t in spilled_new:
        res.scheduled.append((it["title"], d))
        res.changes.append(f"{fmt_time(now)} Scheduled '{it['title']}' on {d.isoformat()} "
                           f"{fmt_time(t)}-{fmt_time(t + it['duration'])} (does not fit today; due in time).")
    for old, new in sol.moved:
        res.moved.append((new.title, old.start, new.start))
        res.changes.append(f"{fmt_time(now)} '{new.title}' {fmt_time(old.start)}-{fmt_time(old.end)} -> "
                           f"{fmt_time(new.start)}-{fmt_time(new.end)} ({new.start - old.start:+d} min): "
                           f"{cause}; flexible blocks slide later, travel and sleep preserved.")
    for d in sol.dropped:
        res.dropped.append(d.title)
        res.changes.append(f"{fmt_time(now)} Dropped '{d.title}' (droppable, cut to make room for {cause}).")
    return _assess(vault, work, res, date, cause)


def _assess(vault, work, res, date, cause):
    res.days = {d: dy for d, dy in work.touched.items()}
    res.before = {d: work.original(d) for d in res.days}
    # keep only days that actually changed
    for d in list(res.days):
        res.days[d].set_blocks(res.days[d].blocks)
        if res.days[d].text() == res.before[d].text():
            del res.days[d]
            del res.before[d]
    reasons = []
    if res.dropped:
        reasons.append("cuts block(s): " + ", ".join(res.dropped) + " (not reversible without re-planning)")
    if res.deferred:
        reasons.append("moves item(s) to another day: " + ", ".join(f"{t} -> {d}" for t, d in res.deferred))
    for title, old, new in res.moved:
        if abs(new - old) > AUTO_MAX_SHIFT:
            reasons.append(f"'{title}' shifts {abs(new - old)} min (limit {AUTO_MAX_SHIFT})")
    for d, dy in res.days.items():
        old = {b.key(): b for b in res.before[d].blocks}
        for k, b in old.items():
            if b.tier == "ANCHOR":
                nb = next((x for x in dy.blocks if x.key() == k), None)
                if nb is None or (nb.end, nb.tier, nb.location) != (b.end, b.tier, b.location):
                    reasons.append(f"touches anchor '{b.title}'")
        for b in dy.blocks:
            if b.with_ and b.status == "planned" and (b.key() not in old or
                                                      old[b.key()].start != b.start):
                reasons.append(f"involves other people ('{b.title}' with {b.with_})")
    res.reasons = sorted(set(reasons))
    res.auto_apply = not res.reasons
    res.summary = _summary(res, cause)
    return res


def _summary(res, cause):
    bits = []
    if res.moved:
        bits.append("moved " + ", ".join(f"{t} {fmt_time(o)}->{fmt_time(n)}" for t, o, n in res.moved))
    if res.dropped:
        bits.append("dropped " + ", ".join(res.dropped))
    if res.deferred:
        bits.append("deferred " + ", ".join(f"{t} to {d}" for t, d in res.deferred))
    if res.scheduled:
        bits.append("scheduled " + ", ".join(f"{t} on {d}" for t, d in res.scheduled))
    if res.inbox_done:
        bits.append("scheduled from inbox: " + ", ".join(res.inbox_done))
    for c in res.changes:
        if "Added" in c and "Added" not in " ".join(bits):
            bits.insert(0, "added item")
            break
    what = "; ".join(bits) or "no other blocks needed to move"
    tail = "Applied automatically." if res.auto_apply else "Needs your OK: " + "; ".join(res.reasons) + ". Reply 'ok' to apply."
    return f"{cause}: {what}. {tail}"


# ---------------------------------------------------------------- failure options
def _inbox_item_from(it, note):
    kv = {"duration": it["duration"]}
    if it.get("category"):
        kv["category"] = it["category"]
    if it.get("due"):
        kv["due"] = it["due"]
    kv["note"] = note
    return InboxItem(it["title"], kv)


def _options_for_failure(vault, res, date, now, base_blocks, new_failed, old_failed, cause,
                         why=None, forced=False):
    """Build two options (recommended first) for something that cannot fit.

    base_blocks: today's blocks including facts already true (e.g. an overrun).
    new_failed: new items (dicts) that did not fit; old_failed: existing Blocks that did not.
    """
    prof = vault.profile_for(date)
    res.kind, res.fits, res.auto_apply = "plan", False, False
    names = [i["title"] for i in new_failed] + [b.title for b in old_failed]
    free = _free_minutes(prof, base_blocks, now)
    res.reasons = ["does not fit before bedtime without cutting something"]
    msg = why or f"'{', '.join(names)}' does not fit today ({free} min free between now and bedtime)"
    stamp = fmt_time(now)

    def fresh():
        w = Work(vault)
        d = w.day(date)
        d.blocks = [b.copy() for b in base_blocks]
        return w, d

    def finish(w, d, label, desc, changes, inbox=()):
        fix_travel_buffers(prof, d.blocks, now)
        return Option(label, desc, dict(w.touched), changes, inbox_add=list(inbox))

    def settle(w, d, changes, new_items, spill_new, allow_cut=False):
        """Solve today with `new_items`; spill/park what still fails. Returns (failed_old, failed_new)."""
        sol = solve_day(prof, d.blocks, now, new_items, allow_cut=allow_cut)
        d.blocks = sol.blocks
        for nb in sol.placed_new:
            changes.append(f"{stamp} Added '{nb.title}' {fmt_time(nb.start)}-{fmt_time(nb.end)}.")
        for old, new in sol.moved:
            changes.append(f"{stamp} '{new.title}' {fmt_time(old.start)} -> {fmt_time(new.start)}.")
        for dr in sol.dropped:
            changes.append(f"{stamp} Dropped '{dr.title}' (droppable).")
        return [x for x in sol.failed if isinstance(x, Block)], [x for x in sol.failed if isinstance(x, dict)]

    def park(d, blocks, status, note):
        for b in blocks:
            c = b.copy()
            c.status, c.extra["note"] = status, note
            d.blocks.append(c)

    cands = []

    # ---- defer: nothing is lost, it just happens on a later day
    def build_defer():
        w, d = fresh()
        changes = []
        old_f, _ = settle(w, d, changes, [], False)
        items = [dict(i) for i in new_failed] + [block_to_item(b) for b in old_f]
        due = _parse_due(new_failed[0].get("due")) if new_failed and len(new_failed) == len(items) else None
        placed, un = spill(vault, w, items, date, due=due)
        if un:
            return None
        for i, dd, t in placed:
            changes.append(f"{stamp} '{i['title']}' deferred to {dd.isoformat()} {fmt_time(t)} (did not fit today).")
        park(d, old_f, "moved", "deferred to a later day")
        return finish(w, d, "Defer to a later day",
                      f"Keep today as planned; move {', '.join(names)} to the next free slot on a later day. Nothing is lost.",
                      changes)
    cands.append(build_defer)

    # ---- partial: do the biggest chunk that fits, park the rest
    def build_partial():
        if not new_failed or len(new_failed) != 1 or old_failed:
            return None
        item = new_failed[0]
        for chunk in range(round_up(item["duration"], 15) - 15, 29, -15):
            w, d = fresh()
            changes = []
            part = dict(item, duration=chunk, title=item["title"] + " (part 1)")
            old_f, new_f = settle(w, d, changes, [part], False)
            if old_f or new_f:
                continue
            rest = item["duration"] - chunk
            inbox = [_inbox_item_from(dict(item, duration=rest, title=item["title"] + " (rest)"), "remaining after partial block")]
            changes.append(f"{stamp} '{item['title']}': {chunk} min today, {rest} min parked in the inbox.")
            return finish(w, d, f"Do {chunk} min now, park the rest",
                          f"Schedule the biggest block that fits ({chunk} min) and park the remaining {rest} min in the inbox.",
                          changes, inbox)
        return None
    cands.append(build_partial)

    # ---- swap: cut the latest flexible blocks (to inbox) to make room
    def build_swap():
        if not new_failed or forced:
            return None
        order = [b for b in sorted((b for b in base_blocks if b.status == "planned" and b.tier == "FLEXIBLE"
                                    and b.start >= now), key=lambda b: -b.start)]
        for n in range(1, len(order) + 1):
            cut = order[:n]
            w, d = fresh()
            changes = []
            sol = solve_day(prof, d.blocks, now, [dict(i) for i in new_failed], cut_extra=[b.title for b in cut],
                            allow_cut=False)
            if sol.failed:
                continue
            d.blocks = sol.blocks
            for b in cut:
                changes.append(f"{stamp} '{b.title}' cut to the inbox to make room.")
            for nb in sol.placed_new:
                changes.append(f"{stamp} Added '{nb.title}' {fmt_time(nb.start)}-{fmt_time(nb.end)}.")
            for old, new in sol.moved:
                changes.append(f"{stamp} '{new.title}' {fmt_time(old.start)} -> {fmt_time(new.start)}.")
            names_cut = ", ".join(b.title for b in cut)
            return finish(w, d, f"Make room by cutting {names_cut}",
                          f"Move {names_cut} to the inbox so {', '.join(names)} fits today.", changes,
                          [_inbox_item_from(block_to_item(b), "cut for a new item") for b in cut])
        return None
    cands.append(build_swap)

    # ---- inbox: leave today as is, park what does not fit
    def build_inbox():
        w, d = fresh()
        changes = []
        old_f, _ = settle(w, d, changes, [], False)
        park(d, old_f, "skipped", "back to inbox")
        for b in old_f:
            changes.append(f"{stamp} '{b.title}' sent back to the inbox (did not fit).")
        for i in new_failed:
            changes.append(f"{stamp} '{i['title']}' kept in the inbox, not scheduled.")
        items = [_inbox_item_from(i, "did not fit; reschedule") for i in new_failed]
        items += [_inbox_item_from(block_to_item(b), "did not fit; reschedule") for b in old_f]
        return finish(w, d, "Keep it in the inbox",
                      f"Leave today as planned and park {', '.join(names)} in the inbox to schedule later.",
                      changes, items)
    cands.append(build_inbox)

    if forced:  # new anchor collided: book at the next free time instead
        def build_next():
            w, d = fresh()
            changes = []
            old_f, new_f = settle(w, d, changes, [dict(i) for i in new_failed], False)
            if old_f or new_f:
                return None
            return finish(w, d, "Book at the next free time",
                          f"Place {', '.join(names)} in the next free slot instead of the requested time.", changes)
        cands.insert(0, build_next)

    opts = []
    for build in cands:
        o = build()
        if o is not None:
            opts.append(o)
        if len(opts) == 2:
            break
    if opts:
        opts[0].recommended = True
    res.options = opts
    res.summary = (msg + ". What has to give: " + "; ".join(
        f"[{n + 1}] {o.label}{' (recommended)' if o.recommended else ''}" for n, o in enumerate(opts))
        + ". Reply 1 or 2.")
    return res


def _free_minutes(profile, blocks, now):
    occ = occupancy(profile, blocks)
    free, t = 0, max(now, profile.wake)
    for s, e, _, _, _ in occ:
        if e <= t:
            continue
        if s > t:
            free += s - t
        t = max(t, e)
    if profile.sleep > t:
        free += profile.sleep - t
    return free


def _swallow(day, b, now, prof, res=None):
    """Blocks that were already due to have started cannot move; an overrun of `b` swallows them (skipped),
    including one that now starts too soon after `b` to get there."""
    out = []
    locs = resolve_locations(prof, [x for x in day.blocks if x.active])
    for c in day.blocks:
        if c is b or not c.active or c.status != "planned" or c.tier == "ANCHOR" or c.start >= now:
            continue
        hit = c.eff_start < b.eff_end and c.eff_end > b.eff_start
        if not hit and c.eff_start >= b.eff_end and id(b) in locs and id(c) in locs and locs[id(b)] != locs[id(c)]:
            hit = c.eff_start - b.eff_end - b.buffer_after < max(prof.travel(locs[id(b)], locs[id(c)], b.eff_end), b.return_buffer)
        if hit:
            c.status = "skipped"
            c.extra["note"] = f"'{b.title}' ran over it"
            out.append(f"{fmt_time(now)} '{c.title}' skipped: '{b.title}' ran over it.")
            if res is not None:
                res.dropped.append(c.title)       # a skip is a cut: it needs approval (rules, section 3)
    return out


def _anchor_conflict_options(vault, work, res, date, now, b, conflicts, minutes):
    prof = vault.profile_for(date)
    res.kind, res.fits, res.auto_apply = "plan", False, False
    res.reasons = ["the overrun collides with another anchor, which I never move"]
    later = sorted({x.title for a, c in conflicts for x in (a, c) if x is not b})
    orig = work.original(date)
    # option 1: wrap up at the planned time (no change)
    w1 = Work(vault)
    d1 = w1.day(date)
    o1 = Option("Wrap up on time",
                f"Leave the day as planned and end '{b.title}' at its planned time; nothing moves.",
                {date: d1}, [f"{fmt_time(now)} '{b.title}' overrun ignored: wrapped up on time to protect {', '.join(later)}."])
    # option 2: skip the later anchor(s), reflow flexible blocks
    w2 = Work(vault)
    d2 = w2.day(date)
    bb = _find_block(d2, b.title)
    bb.extra["actual"] = f"{fmt_time(bb.eff_start)}-{fmt_time(bb.eff_end + minutes)}"
    changes = _swallow(d2, bb, now, prof)
    for t in later:
        x = _find_block(d2, t)
        x.status = "skipped"
        x.extra["note"] = f"skipped because {b.title} ran long"
        changes.append(f"{fmt_time(now)} Anchor '{t}' skipped by choice because '{b.title}' ran {minutes} min long (people involved must be told).")
    sol = solve_day(prof, d2.blocks, now, [])
    d2.blocks = sol.blocks
    fix_travel_buffers(prof, d2.blocks, now)
    for old, new in sol.moved:
        changes.append(f"{fmt_time(now)} '{new.title}' {fmt_time(old.start)} -> {fmt_time(new.start)}.")
    o2 = Option("Skip " + ", ".join(later), f"Let '{b.title}' run over and skip {', '.join(later)} (you must tell the people involved).",
                {date: d2}, changes)
    o1.recommended = True
    res.options = [o1, o2]
    res.summary = (f"'{b.title}' running {minutes} min over collides with {', '.join(later)} (anchor). I never move anchors. "
                   f"[1] {o1.label} (recommended); [2] {o2.label}. Reply 1 or 2.")
    return res


# ---------------------------------------------------------------- fill / sick
def _fill_window(vault, work, res, date, now, event):
    prof = vault.profile_for(date)
    day = work.day(date)
    cause = "free time"
    if event["type"] == "cancel":
        b = _find_block(day, event["block"])
        if b is None:
            return _clarify(res, f"I can't find a block like '{event['block']}' today. Which one?")
        b.status = "skipped"
        b.extra["note"] = "cancelled"
        lo, hi = max(now, b.start), b.end
        cause = f"'{b.title}' was cancelled"
        res.changes.append(f"{fmt_time(now)} '{b.title}' cancelled (recorded as skipped).")
        if event.get("fill", True) is False:
            return _assess(vault, work, res, date, cause)
    else:
        lo = parse_time(event["from"]) if event.get("from") else now
        hi = parse_time(event["to"])
        lo = max(lo, now)
        cause = f"free time {fmt_time(lo)}-{fmt_time(hi)}"
    items = sorted(vault.open_inbox(), key=lambda i: (i.due or "9999", i.duration))
    for it in items:
        d = {"title": it.title, "duration": it.duration, "min_duration": it.min_duration, "category": it.category,
             **{k: it.kv[k] for k in ("priority", "energy", "after", "return_buffer", "buffer_after") if k in it.kv},
             "tier": it.kv.get("tier", "FLEXIBLE"), "location": it.kv.get("location", "any"), "with": it.kv.get("with", "")}
        d = _adjusted_duration(vault, d)
        occ = occupancy(prof, day.blocks)
        t = find_slot_item(prof, occ, d, lo, hi)
        if t is None:
            continue
        nb = _mk_block(d, t)
        day.blocks.append(nb)
        res.inbox_done.append(it.title)
        res.changes.append(f"{fmt_time(now)} Pulled '{it.title}' from the inbox into {fmt_time(t)}-{fmt_time(t + d['duration'])} ({cause}).")
    fix_travel_buffers(prof, day.blocks, now)
    if not res.inbox_done and event["type"] == "free_time":
        res.kind = "nochange"
        res.auto_apply = True
        res.summary = f"{cause}: nothing in the inbox fits; plan unchanged. Take the break."
        return res
    return _assess(vault, work, res, date, cause)


def _sick(vault, work, res, date, now, event):
    prof = vault.profile_for(date)
    start = parse_time(event["from"]) if event.get("from") else now
    ndays = int(event.get("days", 1))
    last = date + dt.timedelta(days=ndays - 1)
    to_defer = []
    for n in range(ndays):
        d = date + dt.timedelta(days=n)
        day = work.day(d)
        lo = start if n == 0 else 0
        for b in day.blocks:
            if b.status != "planned" or b.start < lo:
                continue
            if b.category == "meal":
                continue  # you still eat on a sick day
            if b.tier == "ANCHOR":
                res.attention.append(f"{d.isoformat()} {fmt_time(b.start)} '{b.title}' is an anchor: I won't move it. "
                                     "Tell the people involved or tell me to skip it.")
            elif b.tier == "DROPPABLE" or b.category == "gym":
                b.status = "skipped"
                b.extra["note"] = "sick day"
                res.dropped.append(b.title)
                res.changes.append(f"{fmt_time(now)} '{b.title}' dropped (sick day).")
            else:
                to_defer.append((b, block_to_item(b)))
                b.status = "moved"
                b.extra["note"] = "sick day: deferred"
    items = [i for _, i in to_defer]
    placed, un = spill(vault, work, items, last)
    for i, d, t in placed:
        res.deferred.append((i["title"], d))
        res.changes.append(f"{fmt_time(now)} '{i['title']}' deferred to {d.isoformat()} {fmt_time(t)} (sick day).")
    for i in un:
        res.inbox_add.append(_inbox_item_from(i, "sick day; reschedule"))
        res.changes.append(f"{fmt_time(now)} '{i['title']}' sent to the inbox (sick day, no room soon).")
    res.reasons = ["sick day: cuts and defers several blocks and anchors involve other people"]
    res.days = {d: dy for d, dy in work.touched.items()}
    res.before = {d: work.original(d) for d in res.days}
    res.auto_apply = False
    res.summary = ("Sick day: " + (f"deferred {len(res.deferred)} flexible block(s), " if res.deferred else "") +
                   (f"dropped {len(res.dropped)} droppable block(s), " if res.dropped else "") +
                   ("sent the rest to the inbox. " if res.inbox_add else "") +
                   ("Anchors untouched: " + "; ".join(res.attention) + " " if res.attention else "") +
                   "Needs your OK. Reply 'ok' to apply. Rest up.")
    return res


def _rollover(vault, work, res, date, now):
    """Evening shutdown. Past blocks still marked planned were not logged as done:
    carry FLEXIBLE work to the next days, skip DROPPABLE ones, never touch meals or anchors.
    Always a proposal (it moves things to another day)."""
    day = work.day(date)
    carry = []
    for b in day.blocks:
        if b.status != "planned" or b.eff_end > now or b.category == "meal":  # eff_end: an overrun still in progress
            continue
        if b.tier == "ANCHOR":
            res.attention.append(f"'{b.title}' ({fmt_time(b.start)}) is still marked planned: tell me if it was done or skipped.")
        elif b.tier == "DROPPABLE":
            b.status, b.extra["note"] = "skipped", "not done"
            res.dropped.append(b.title)
            res.changes.append(f"{fmt_time(now)} '{b.title}' not done: skipped (droppable).")
        else:
            carry.append((b, block_to_item(b)))
            b.status, b.extra["note"] = "moved", "carried over"
    placed, un = spill(vault, work, [i for _, i in carry], date)
    for i, d, t in placed:
        res.deferred.append((i["title"], d))
        res.changes.append(f"{fmt_time(now)} '{i['title']}' not done: carried over to {d.isoformat()} {fmt_time(t)}.")
    for i in un:
        if i.get("due"):
            res.inbox_add.append(_inbox_item_from(i, "carried over; AT RISK: no room before its deadline"))
            res.changes.append(f"{fmt_time(now)} '{i['title']}' not done: sent to the inbox, AT RISK (no room before its deadline {i['due']}).")
            res.attention.append(f"AT RISK: '{i['title']}' has a hard deadline ({i['due']}) and there is no room before it. Make room, split it, or tell me it can slip.")
        else:
            res.inbox_add.append(_inbox_item_from(i, "carried over; no room soon"))
            res.changes.append(f"{fmt_time(now)} '{i['title']}' not done: sent to the inbox (no room soon).")
    if not carry and not res.dropped:
        res.kind, res.auto_apply = "nochange", True
        res.summary = "Shutdown: nothing unfinished to carry over." + (" " + " ".join(res.attention) if res.attention else "")
        return res
    res.reasons = ["carrying unfinished blocks to another day moves them (and may cut some)"]
    res.days = {d: dy for d, dy in work.touched.items()}
    res.before = {d: work.original(d) for d in res.days}
    res.auto_apply = False
    res.summary = ("Shutdown: " + (f"carry over {len(carry)} unfinished block(s) " if carry else "") +
                   (f"and skip {len(res.dropped)} droppable " if res.dropped else "") +
                   ". Needs your OK. Reply 'ok' to apply." + (" " + " ".join(res.attention) if res.attention else ""))
    return res


# ---------------------------------------------------------------- schedule the inbox against deadlines
def schedule_inbox(vault, start, now=0, horizon=HORIZON_DAYS):
    """Place every open inbox item on the days from `start`, earliest deadline first (then priority).
    An item goes whole on the first day it fits; if no single day has room it is split into chunks of at
    least `min_chunk` minutes (default 30) over several days. `after=<title>` items start after that item
    ends. Anything that cannot be placed before its `due` stays in the inbox and is flagged as at risk.
    Returns a Result (always a proposal: it adds blocks to several days)."""
    res = Result()
    work = Work(vault)
    items = sorted(vault.open_inbox(), key=lambda i: (i.due or "9999", i.priority, i.duration))
    ordered, seen = [], set()
    titles = {i.title for i in items}
    def visit(it):
        if it.title in seen:
            return
        seen.add(it.title)
        dep = it.kv.get("after")
        for o in items:
            if dep and o.title == dep:
                visit(o)
        ordered.append(it)
    for it in items:
        visit(it)
    finished = {}     # title -> (date, end minute) of the last part placed
    for it in ordered:
        due = _parse_due(it.due)
        dep = it.kv.get("after")
        first_day = start
        dep_end = 0
        if dep and dep in finished:
            first_day, dep_end = finished[dep]
        elif dep and dep not in titles:
            # the predecessor may already be planned on a day (not in the inbox)
            d_ = start
            while d_ <= start + dt.timedelta(days=horizon):
                hit = [b for b in work.day(d_).blocks if b.active and b.title == dep]
                if hit:
                    first_day, dep_end = d_, max(b.eff_end + b.buffer_after for b in hit)
                    break
                d_ += dt.timedelta(days=1)
        elif dep and dep in titles:
            res.attention.append(f"'{it.title}' waits for '{dep}', which could not be scheduled.")
            continue
        last_day = min(due[0], start + dt.timedelta(days=horizon)) if due else start + dt.timedelta(days=horizon)
        item = {"title": it.title, "duration": it.duration, "min_duration": it.min_duration, "category": it.category,
                "tier": it.kv.get("tier", "FLEXIBLE"), "location": it.kv.get("location", "any"), "with": it.kv.get("with", ""),
                **{k: it.kv[k] for k in ("priority", "energy", "return_buffer", "buffer_after", "after") if k in it.kv}}
        item = _adjusted_duration(vault, item)
        try:
            chunk_min = max(15, int(it.kv.get("min_chunk", 30)))
        except ValueError:
            chunk_min = 30

        def day_range():
            d = first_day
            while d <= last_day:
                yield d
                d += dt.timedelta(days=1)

        def bounds(d, prof_d):
            lo = prof_d.wake + prof_d.morning_buffer
            if d == start:
                lo = max(lo, now)
            if d == first_day and dep_end:
                lo = max(lo, dep_end)
            up = prof_d.sleep
            if due and d == due[0] and due[1] is not None:
                up = min(up, due[1])
            return lo, up

        placed_whole = None
        for d in day_range():
            day = work.day(d)
            prof_d = vault.profile_for(d, day)
            lo, up = bounds(d, prof_d)
            trial = dict(item)
            t = find_slot_item(prof_d, occupancy(prof_d, day.blocks), trial, lo, up)
            if t is not None:
                day.blocks.append(_mk_block(trial, t))
                fix_travel_buffers(prof_d, day.blocks, 0)
                placed_whole = (d, t + trial["duration"])
                res.scheduled.append((it.title, d))
                res.changes.append(f"Scheduled '{it.title}' on {d.isoformat()} {fmt_time(t)}-{fmt_time(t + trial['duration'])}.")
                break
        if placed_whole:
            finished[it.title] = placed_whole
            res.inbox_done.append(it.title)
            continue
        # split into chunks
        remaining, part, parts = item["duration"], 1, []
        for d in day_range():
            day = work.day(d)
            prof_d = vault.profile_for(d, day)
            lo, up = bounds(d, prof_d)
            while remaining >= chunk_min:
                size = remaining
                t = None
                while size >= chunk_min:
                    t = find_slot(prof_d, occupancy(prof_d, day.blocks), size, lo, up, _item_loc(item),
                                  rb=int(item.get("return_buffer", 0) or 0), ba=int(item.get("buffer_after", 0) or 0))
                    if t is not None:
                        break
                    size -= 15
                if t is None:
                    break
                it2 = dict(item, title=f"{it.title} (part {part})", duration=size)
                day.blocks.append(_mk_block(it2, t))
                fix_travel_buffers(prof_d, day.blocks, 0)
                parts.append((d, t, size))
                remaining -= size
                part += 1
                lo = t + size          # at most one chunk per slot search; the next can follow later that day
                if remaining < chunk_min:
                    break
            if remaining <= 0 or remaining < chunk_min and parts:
                break
        if parts and remaining <= 0:
            # tidy: if only one part was needed, drop the numbering is unnecessary; keep as placed
            finished[it.title] = (parts[-1][0], parts[-1][1] + parts[-1][2])
            res.inbox_done.append(it.title)
            for d, t, size in parts:
                res.scheduled.append((it.title, d))
                res.changes.append(f"Scheduled part of '{it.title}' on {d.isoformat()} {fmt_time(t)}-{fmt_time(t + size)}.")
            if remaining > 0:
                res.attention.append(f"'{it.title}': {remaining} min short (too small to schedule as its own chunk).")
        else:
            # undo partial placements of this item
            for d, t, size in parts:
                day = work.day(d)
                day.blocks = [b for b in day.blocks if not (b.title.startswith(f"{it.title} (part") and b.start == t)]
            when = f" before {it.due}" if it.due else ""
            res.attention.append(f"At risk: '{it.title}' ({item['duration']} min) does not fit{when}. It stays in the inbox.")
    if not res.changes:
        res.kind, res.auto_apply = "nochange", True
        res.summary = "Nothing to schedule." + ((" " + " ".join(res.attention)) if res.attention else "")
        return res
    res.reasons = ["scheduling the inbox adds blocks on several days"]
    res.days = {d: dy for d, dy in work.touched.items() if [b for b in dy.blocks] != [b for b in work.original(d).blocks]}
    res.before = {d: work.original(d) for d in res.days}
    res.auto_apply = False
    res.summary = (f"Scheduled {len(res.inbox_done)} inbox item(s) across {len(res.days)} day(s). " +
                   ("; ".join(res.attention) + " " if res.attention else "") + "Needs your OK. Reply 'ok' to apply.")
    return res


# ---------------------------------------------------------------- applying
def apply_result(vault, res, option=None):
    """Write a Result (or one of its options) into the vault files. Returns list of paths."""
    if option is not None:
        o = res.options[option - 1]
        days, changes, inbox_add = o.days, o.changes, o.inbox_add
        inbox_done = []
    else:
        days, changes, inbox_add, inbox_done = res.days, res.changes, res.inbox_add, res.inbox_done
    written = []
    first = True
    for d, day in sorted(days.items()):
        if first:
            day.add_changes(changes)
            first = False
        day.set_blocks(day.blocks)
        vault.snapshot(day)
        day.save(vault.day_path(d))
        written.append(vault.day_path(d))
    _update_inbox(vault, inbox_add, inbox_done)
    return written


def _update_inbox(vault, add, done_titles):
    path = vault.p("inbox.md")
    lines = list(getattr(vault, "inbox_lines", []))
    if not lines:
        lines = ["# Inbox", ""]
    out = []
    for ln in lines:
        m = re.match(r"^- \[ \] ([^|]+?)( \||$)", ln.strip())
        if m and m.group(1).strip() in done_titles:
            ln = ln.replace("- [ ]", "- [x]", 1)
        out.append(ln)
    while out and not out[-1].strip():
        out.pop()
    out += [i.to_line() for i in add]
    if add or done_titles:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")


# ---------------------------------------------------------------- interpret (fallback NL parser)
def interpret(message, now=None, blocks=()):
    """Tiny deterministic message->event parser. The skill relies on the LLM for real
    language understanding; this keeps the portable core testable without one."""
    m = message.strip()
    low = m.lower()
    mm = re.search(r"(?:my |the )?(.+?)\s+(?:is |was |ran |runs |went |running )?(?:running )?(\d+)\s*(?:min|mins|minutes)\s+(?:long|over|late)", low)
    if mm:
        return {"type": "extend", "block": mm.group(1).strip(), "minutes": int(mm.group(2))}
    if re.search(r"\b(sick|ill|unwell|not feeling well)\b", low):
        return {"type": "sick"}
    mm = re.search(r"(?:my |the )?(.+?)\s+(?:got |was |is |has been )?cancel(?:l)?ed", low)
    if mm:
        return {"type": "cancel", "block": mm.group(1).strip()}
    mm = re.search(r"(\d+)\s*(min|mins|minutes|hour|hours|h)\s+free", low)
    if mm and now is not None:
        n = int(mm.group(1)) * (60 if mm.group(2).startswith("h") else 1)
        return {"type": "free_time", "to": fmt_time(parse_time(now) + n) if isinstance(now, str) else fmt_time(now + n)}
    if re.search(r"\b(reset|start over|start again|fresh start|behind)\b", low) and not re.search(r"\d+\s*(min|mins|minutes)", low):
        return {"type": "reset"}
    mm = re.search(r"(?:i )?need to (.+?)\s+(?:for\s+)?(\d+)\s*(min|mins|minutes|hour|hours|h)\b", low)
    if mm:
        n = int(mm.group(2)) * (60 if mm.group(3).startswith("h") else 1)
        return {"type": "add", "title": mm.group(1).strip().capitalize(), "duration": n}
    return {"type": "unclear"}
