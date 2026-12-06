"""Command-line entry points. Each takes a vault path so one codebase serves
vault-example and a private vault."""
import argparse
import datetime as dt
import json
import os
import sys

from . import checkin as checkin_mod
from . import ics as ics_mod
from . import leakcheck, nudges as nudges_mod, planner, stats as stats_mod, watch as watch_mod
from .model import Day, Vault
from .util import fmt_time, parse_time
from .validate import has_errors, validate_commitments, validate_vault


def _today():
    return dt.date.today()


def _now():
    n = dt.datetime.now()
    return n.hour * 60 + n.minute


def cmd_validate(argv):
    ap = argparse.ArgumentParser(prog="validate", description="Validate daily notes in a vault.")
    ap.add_argument("vault")
    ap.add_argument("--date", action="append", help="only this YYYY-MM-DD (repeatable)")
    ap.add_argument("--previous", help="previous version of the note (for the anchors-unmoved check)")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    ap.add_argument("--commitments", action="store_true", help="also lint commitments.md over the next --horizon days")
    ap.add_argument("--from", dest="start", help="first day for the commitments lint (default: today)")
    ap.add_argument("--horizon", type=int, default=400)
    a = ap.parse_args(argv)
    res = validate_vault(a.vault, a.date, a.previous)
    bad = 0
    for path, issues in res.items():
        errs = [i for i in issues if i.level == "error" or (a.strict and i.level == "warn")]
        print(f"{'FAIL' if errs else 'ok  '} {os.path.relpath(path, a.vault)}")
        for i in issues:
            print("   ", i)
        bad += bool(errs)
    if not res:
        print("no daily notes found")
    print(f"{len(res)} note(s) checked, {bad} with errors")
    from .lint import lint_vault
    li = lint_vault(a.vault)
    lerrs = [i for i in li if i.level == "error" or (a.strict and i.level == "warn")]
    from .goals import lint_goals
    from .lint import LintIssue
    li += [LintIssue(l, c, m) for l, c, m in lint_goals(Vault(a.vault))]
    lerrs = [i for i in li if i.level == "error" or (a.strict and i.level == "warn")]
    print(f"{'FAIL' if lerrs else 'ok  '} profile / inbox / config / goals")
    for i in li:
        print("   ", i)
    bad += bool(lerrs)
    if a.commitments:
        start = dt.date.fromisoformat(a.start) if a.start else _today()
        iss = validate_commitments(a.vault, start, a.horizon)
        errs = [i for i in iss if i.level == "error" or (a.strict and i.level == "warn")]
        print(f"{'FAIL' if errs else 'ok  '} commitments.md ({a.horizon} days from {start})")
        for i in iss:
            print("   ", i)
        bad += bool(errs)
    return 1 if bad else 0


def cmd_ics(argv):
    ap = argparse.ArgumentParser(prog="ics-export")
    ap.add_argument("vault")
    ap.add_argument("-o", "--out", default=None, help="output file (default: stdout)")
    ap.add_argument("--date", action="append")
    a = ap.parse_args(argv)
    text = ics_mod.export_vault(a.vault, a.out, a.date)
    ics_mod.parse_ics(text)  # self-check
    if a.out:
        print(f"wrote {a.out} ({text.count('BEGIN:VEVENT')} events)")
    else:
        sys.stdout.write(text)
    return 0


def cmd_stats(argv):
    ap = argparse.ArgumentParser(prog="stats")
    ap.add_argument("vault")
    ap.add_argument("--write", action="store_true", help="write stats.md")
    ap.add_argument("--weekly", metavar="YYYY-MM-DD", help="generate weekly review for the week starting this Monday")
    a = ap.parse_args(argv)
    if a.weekly:
        path, _ = stats_mod.weekly_review(a.vault, dt.date.fromisoformat(a.weekly))
        print("wrote", path)
    if a.write:
        rows = stats_mod.write_stats(a.vault)
    else:
        rows = stats_mod.compute(Vault(a.vault))
    for cat, r in sorted(rows.items()):
        print(f"{cat:12} n={r['n']:3} error={r['mean_error_min']:+6} min  actual/planned={r['ratio']}  multiplier={r['multiplier']}")
    if not rows:
        print("no completed blocks with actuals yet")
    return 0


def cmd_nudges(argv):
    ap = argparse.ArgumentParser(prog="nudges")
    ap.add_argument("vault")
    ap.add_argument("--date", default=None)
    ap.add_argument("--now", default=None, help="HH:MM (default: current time)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--dedupe", action="store_true", help="print each nudge only once (state in .lifeplan/state)")
    a = ap.parse_args(argv)
    date = dt.date.fromisoformat(a.date) if a.date else _today()
    now = parse_time(a.now) if a.now else _now()
    out = nudges_mod.due_nudges(a.vault, date, now)
    if a.dedupe:
        root = Vault(a.vault).root
        with watch_mod.locked(root):
            st = watch_mod.State(root)
            fresh = [(k, m) for k, m in out if not st.seen(date.isoformat(), k, m)]
            for k, m in fresh:
                st.mark(date.isoformat(), k, m)
            st.save(date)
        out = fresh
    if a.json:
        print(json.dumps([{"kind": k, "message": m} for k, m in out]))
    else:
        for k, m in out:
            print(f"[{k}] {m}")
    return 0


def cmd_watch(argv):
    ap = argparse.ArgumentParser(prog="watch", description="Fire nudges on time, once each (see lp/watch.py).")
    ap.add_argument("vault")
    ap.add_argument("--interval", type=int, default=30, help="seconds between checks")
    ap.add_argument("--once", action="store_true", help="one check, then exit (for cron/timers)")
    a = ap.parse_args(argv)
    try:
        return watch_mod.run(a.vault, a.interval, a.once) or 0
    except KeyboardInterrupt:
        return 0


def cmd_generate(argv):
    ap = argparse.ArgumentParser(prog="generate", description="Show or write day notes built from commitments.md.")
    ap.add_argument("vault")
    ap.add_argument("--date", default=None, help="first day (default: today)")
    ap.add_argument("--days", type=int, default=1)
    ap.add_argument("--write", action="store_true", help="write notes that do not exist yet (never overwrites)")
    a = ap.parse_args(argv)
    v = Vault(a.vault)
    d0 = dt.date.fromisoformat(a.date) if a.date else _today()
    for n in range(a.days):
        d = d0 + dt.timedelta(days=n)
        exists = v.has_day(d)
        day = v.load_day(d)
        names = ", ".join(f"{fmt_time(b.start)}-{fmt_time(b.end)} {b.title}" for b in sorted(day.blocks, key=lambda b: b.start)) or "(nothing)"
        print(f"{d} {dt.date.strftime(d, '%a')}{' [exists]' if exists else ''}: {names}")
        if a.write and not exists:
            day.save(v.day_path(d))
    return 0


def cmd_leak(argv):
    ap = argparse.ArgumentParser(prog="leak-check")
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--profile", help="private profile.md whose personal values must never appear")
    ap.add_argument("--deny", action="append", default=[], help="extra literal term to forbid")
    ap.add_argument("--allow-path", action="append", default=[])
    a = ap.parse_args(argv)
    deny = set(a.deny)
    if a.profile:
        deny |= leakcheck.denylist_from_profile(a.profile)
    found = leakcheck.scan(a.root, deny, allow_paths=a.allow_path)
    for f in found:
        print(f)
    print(f"leak-check: {'FAILED, ' + str(len(found)) + ' finding(s)' if found else 'clean'}"
          f" ({len(deny)} profile term(s) checked)")
    return 1 if found else 0


def cmd_checkin(argv):
    ap = argparse.ArgumentParser(prog="checkin")
    ap.add_argument("vault")
    ap.add_argument("--date", default=None)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    date = dt.date.fromisoformat(a.date) if a.date else _today()
    q = checkin_mod.write_question(a.vault, date) if a.write else checkin_mod.pick(Vault(a.vault), date)
    print(q or "(no question today)")
    return 0


def cmd_replan(argv):
    ap = argparse.ArgumentParser(prog="replan", description="Reference replanner (the skill's rules as code).")
    ap.add_argument("vault")
    ap.add_argument("--date", default=None)
    ap.add_argument("--now", default=None)
    ap.add_argument("--message", help="plain-language message (simple patterns only)")
    ap.add_argument("--event", help="JSON event, see planner.replan docstring")
    ap.add_argument("--apply", action="store_true", help="write the result (auto-apply cases, or after approval)")
    ap.add_argument("--option", type=int, help="apply option N of a can't-fit result")
    a = ap.parse_args(argv)
    date = dt.date.fromisoformat(a.date) if a.date else _today()
    now = parse_time(a.now) if a.now else _now()
    v = Vault(a.vault)
    ev = json.loads(a.event) if a.event else planner.interpret(a.message or "", now)
    res = planner.replan(v, date, now, ev)
    print(res.summary)
    for c in res.changes:
        print("  *", c)
    for n, o in enumerate(res.options, 1):
        print(f"  option {n}{' (recommended)' if o.recommended else ''}: {o.label} - {o.description}")
    if a.apply and (res.kind == "plan"):
        if res.options and not a.option:
            print("choose --option N to apply")
            return 2
        planner.apply_result(v, res, a.option)
        _refresh_calendar(v)
        print("applied")
    return 0


def cmd_schedule(argv):
    ap = argparse.ArgumentParser(prog="schedule", description="Schedule the open inbox against deadlines (splits big items).")
    ap.add_argument("vault")
    ap.add_argument("--from", dest="start", default=None)
    ap.add_argument("--now", default=None)
    ap.add_argument("--horizon", type=int, default=planner.HORIZON_DAYS)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    start = dt.date.fromisoformat(a.start) if a.start else _today()
    now = parse_time(a.now) if a.now else (_now() if start == _today() else 0)
    v = Vault(a.vault)
    res = planner.schedule_inbox(v, start, now, a.horizon)
    print(res.summary)
    for c in res.changes:
        print("  *", c)
    if a.apply and res.kind == "plan":
        planner.apply_result(v, res)
        _refresh_calendar(v)
        print("applied")
    return 0


def _refresh_calendar(v):
    """Keep the calendar file for Obsidian's Full Calendar plugin current (config.md: calendar_ics)."""
    rel = v.config.get("calendar_ics")
    if rel and isinstance(rel, str) and not rel.startswith("TODO"):
        out = v.p(rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        from .ics import export_vault
        from .calendar_view import export_lanes
        export_vault(v.root, out)
        export_lanes(v.root, out)
        _refresh_dashboard(v)
        return out


def _refresh_dashboard(v):
    """Rewrite the at-a-glance note for today (config.md: dashboard, default Today.md; `dashboard: off` disables)."""
    _refresh_upcoming(v)                  # independent of the Today note: `dashboard: off` does not switch it off
    rel = v.config.get("dashboard", "Today.md")
    if not isinstance(rel, str) or rel.lower() in ("off", "false", "no") or rel.startswith("TODO"):
        return None
    from . import today as T
    out = v.p(rel)
    os.makedirs(os.path.dirname(out) or v.root, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(T.render(v, _today(), _now()))
    return out


def _upcoming_target(v):
    """(relative path, days) for the look-ahead note, or (None, 0) when `upcoming: off`."""
    rel = v.config.get("upcoming", "Upcoming.md")
    if not isinstance(rel, str) or rel.lower() in ("off", "false", "no") or rel.startswith("TODO"):
        return None, 0
    try:
        n = int(v.config.get("upcoming_days", 7))
    except (TypeError, ValueError):
        n = 7
    return rel, max(1, min(n, 31))


def _refresh_upcoming(v):
    rel, n = _upcoming_target(v)
    if not rel:
        return None
    from . import today as T
    out = v.p(rel)
    os.makedirs(os.path.dirname(out) or v.root, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(T.render_upcoming(v, _today(), n))
    return out


def cmd_upcoming(argv):
    from . import today as T
    ap = argparse.ArgumentParser(prog="upcoming", description="The next few days at a glance (default 7; config.md: upcoming_days).")
    ap.add_argument("vault")
    ap.add_argument("--days", type=int, default=None, help="how many days after today (1-31)")
    ap.add_argument("--date", default=None, help="treat this as today")
    ap.add_argument("--write", action="store_true", help="write the note (config.md: upcoming, default Upcoming.md)")
    a = ap.parse_args(argv)
    v = Vault(a.vault)
    today = dt.date.fromisoformat(a.date) if a.date else _today()
    rel, n = _upcoming_target(v)
    days = a.days or n or 7
    text = T.render_upcoming(v, today, days)
    if a.write:
        rel = rel or "Upcoming.md"
        with open(v.p(rel), "w", encoding="utf-8") as f:
            f.write(text)
        print("wrote", rel)
    else:
        print(text)
    return 0


def cmd_today(argv):
    from . import today as T
    ap = argparse.ArgumentParser(prog="today", description="A calm one-screen view of the day: now/next, what matters, the shape of the day.")
    ap.add_argument("vault")
    ap.add_argument("--date", default=None)
    ap.add_argument("--now", default=None)
    ap.add_argument("--write", action="store_true", help="write the dashboard note (config.md: dashboard, default Today.md)")
    a = ap.parse_args(argv)
    v = Vault(a.vault)
    date = dt.date.fromisoformat(a.date) if a.date else _today()
    now = parse_time(a.now) if a.now else _now()
    text = T.render(v, date, now)
    if a.write:
        rel = v.config.get("dashboard", "Today.md")
        rel = rel if isinstance(rel, str) and rel.lower() not in ("off", "false", "no") else "Today.md"
        with open(v.p(rel), "w", encoding="utf-8") as f:
            f.write(text)
        print("wrote", rel)
    else:
        print(text)
    return 0


def cmd_calendar(argv):
    ap = argparse.ArgumentParser(prog="calendar", description="Write the .ics that Obsidian's Full Calendar reads.")
    ap.add_argument("vault")
    a = ap.parse_args(argv)
    v = Vault(a.vault)
    out = _refresh_calendar(v)
    if not out:
        from .ics import export_vault
        out = v.p("calendar", "lifeplan.ics")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        export_vault(v.root, out)
        from .calendar_view import export_lanes
        export_lanes(v.root, out)
        _refresh_dashboard(v)
    print("wrote", os.path.relpath(out, v.root), "+ one file per lane (lifeplan-fixed/flexible/focus/rest/quiet.ics)")
    return 0


def cmd_week(argv):
    from . import goals as G
    ap = argparse.ArgumentParser(prog="week", description="Reserve goal time for a week around your commitments.")
    ap.add_argument("vault")
    ap.add_argument("--monday", default=None, help="Monday of the week (default: this week)")
    ap.add_argument("--now", default=None)
    ap.add_argument("--today", default=None, help="pretend today is this date (testing)")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    today = dt.date.fromisoformat(a.today) if a.today else _today()
    monday = dt.date.fromisoformat(a.monday) if a.monday else G.monday_of(today)
    now = parse_time(a.now) if a.now else (_now() if monday <= today <= monday + dt.timedelta(days=6) else 0)
    v = Vault(a.vault)
    res = G.plan_week(v, monday, now, today=max(monday, today))
    print(res.summary)
    for c in res.changes:
        print("  *", c)
    if a.apply and res.kind == "plan":
        planner.apply_result(v, res)
        _refresh_calendar(v)
        print("applied")
    return 0


def cmd_goals(argv):
    from . import goals as G
    ap = argparse.ArgumentParser(prog="goals", description="Goal progress, upcoming capacity and milestone risk.")
    ap.add_argument("vault")
    ap.add_argument("--today", default=None)
    ap.add_argument("--weeks", type=int, default=4)
    a = ap.parse_args(argv)
    v = Vault(a.vault)
    print(G.report(v, dt.date.fromisoformat(a.today) if a.today else _today(), a.weeks))
    return 0


def cmd_wellbeing(argv):
    from . import goals as G
    from . import wellbeing as W
    ap = argparse.ArgumentParser(prog="wellbeing", description="Check (and optionally propose fixes for) rest and recovery.")
    ap.add_argument("vault")
    ap.add_argument("--date", default=None)
    ap.add_argument("--now", default=None)
    ap.add_argument("--week", action="store_true", help="also check the whole week")
    ap.add_argument("--apply", action="store_true", help="add the proposed breathers/downtime to the day")
    a = ap.parse_args(argv)
    date = dt.date.fromisoformat(a.date) if a.date else _today()
    now = parse_time(a.now) if a.now else (_now() if date == _today() else 0)
    v = Vault(a.vault)
    day = v.load_day(date)
    issues = W.check_day(day, v.profile_for(date, day))
    print(f"{date}: " + ("recovery looks fine" if not issues else f"{len(issues)} warning(s)"))
    for i in issues:
        print("   ", i)
    if a.week:
        for i in W.check_week(v, G.monday_of(date)):
            print("    week:", i)
    if a.apply:
        res = W.propose_day(v, date, now)
        print(res.summary)
        if res.kind == "plan":
            planner.apply_result(v, res)
            _refresh_calendar(v)
            print("applied")
    return 0


def cmd_undo(argv):
    ap = argparse.ArgumentParser(prog="undo", description="Restore the previous version of a day (the current one is kept in history).")
    ap.add_argument("vault")
    ap.add_argument("--date", required=True)
    a = ap.parse_args(argv)
    v = Vault(a.vault)
    date = dt.date.fromisoformat(a.date)
    hist = v.latest_history(date)
    if not hist or not v.has_day(date):
        print(f"nothing to undo for {date}")
        return 1
    cur = Day.load(v.day_path(date))
    v.snapshot(cur)                       # so the undo itself can be undone
    with open(hist, encoding="utf-8") as f:
        text = f.read()
    with open(v.day_path(date), "w", encoding="utf-8") as f:
        f.write(text)
    _refresh_calendar(v)
    print(f"restored {date} from {os.path.relpath(hist, v.root)}")
    return 0


def cmd_agenda(argv):
    ap = argparse.ArgumentParser(prog="agenda", description="Plain-text view of a day (or several).")
    ap.add_argument("vault")
    ap.add_argument("--date", default=None)
    ap.add_argument("--days", type=int, default=1)
    a = ap.parse_args(argv)
    v = Vault(a.vault)
    start = dt.date.fromisoformat(a.date) if a.date else _today()
    for n in range(a.days):
        d = start + dt.timedelta(days=n)
        day = v.load_day(d)
        print(f"{d.isoformat()} {d.strftime('%a')}")
        for t, kv in day.all_day():
            print(f"  all day  {t}" + (f" ({kv['mode']})" if kv.get("mode") else ""))
        for b in sorted(day.blocks, key=lambda b: b.start):
            mark = {"done": "[x]", "skipped": "[-]", "moved": "[>]"}.get(b.status, "[ ]")
            extra = []
            if b.travel_buffer:
                extra.append(f"travel {b.travel_buffer}m before")
            if b.location:
                extra.append(b.location)
            if b.extra.get("goal"):
                extra.append("goal")
            print(f"  {fmt_time(b.start)}-{fmt_time(b.end)} {mark} {b.title}" + (f"  ({', '.join(extra)})" if extra else ""))
        if not day.blocks and not day.all_day():
            print("  (nothing planned)")
    return 0


def cmd_upgrade(argv):
    from . import migrations as M
    ap = argparse.ArgumentParser(prog="upgrade", description="Migrate this vault to the engine's schema (run via `scripts/lifeplan update`).")
    ap.add_argument("vault")
    ap.add_argument("--check", action="store_true", help="show the plan; change nothing")
    ap.add_argument("--rollback", nargs="?", const="", default=None, metavar="STAMP", help="undo an upgrade (default: the latest)")
    ap.add_argument("--improve", action="store_true", help="list proposals (things done by hand that the engine can now do properly)")
    ap.add_argument("--apply", default=None, metavar="IDS", help="with --improve: apply these proposal ids (comma separated, or 'all')")
    ap.add_argument("--dismiss", default=None, metavar="IDS", help="with --improve: never propose these ids again")
    ap.add_argument("--today", default=None)
    a = ap.parse_args(argv)
    try:
        if a.improve or a.apply or a.dismiss:
            from . import improve as I
            ids = lambda v: [x.strip() for x in v.split(",") if x.strip()] if v else None
            return I.run(a.vault, dt.date.fromisoformat(a.today) if a.today else None, apply=ids(a.apply), dismiss_ids=ids(a.dismiss))
        if a.rollback is not None:
            stamp, restored, removed, kept = M.rollback(a.vault, a.rollback or None)
            print(f"rolled back {stamp}: restored {len(restored)} file(s), removed {len(removed)} created file(s)")
            for r in kept:
                print(f"  kept {r} (you changed it since)")
            print("The engine itself is not downgraded; if you want that, check out the previous engine commit.")
            return 0
        return M.run(a.vault, check=a.check, today=dt.date.fromisoformat(a.today) if a.today else None)
    except M.UpgradeError as e:
        print("upgrade: " + str(e))
        return 2


def cmd_learn(argv):
    from . import learning as L
    ap = argparse.ArgumentParser(prog="learn", description="The learning layer: what is recorded, what was noticed, what you approved. "
                                 "Actions: run (default) | status | show | explain | on | off | ask | signal NAME on|off | accept IDS | dismiss IDS | "
                                 "revoke IDS | forecast | log | forget | titles on|off")
    ap.add_argument("vault")
    ap.add_argument("action", nargs="?", default="run")
    ap.add_argument("args", nargs="*")
    ap.add_argument("--date", default=None)
    ap.add_argument("--now", default=None)
    ap.add_argument("--block", help="log: the block title to tag")
    ap.add_argument("--why", help="log: " + "|".join(L.WHY_TAGS))
    ap.add_argument("--felt", type=int, help="log: how the block went / your energy, 1-5")
    ap.add_argument("--actual", help="log: HH:MM-HH:MM what really happened")
    ap.add_argument("--energy", type=int, help="log: the day's energy 1-5")
    ap.add_argument("--woke", help="log: when you actually woke, HH:MM")
    ap.add_argument("--slept", help="log: when you actually went to bed, HH:MM")
    ap.add_argument("--signal", help="forget: only this signal's fields")
    ap.add_argument("--before", help="forget: ledger lines before this date")
    ap.add_argument("--all", action="store_true", help="forget: the whole learning/ folder")
    ap.add_argument("--yes", action="store_true", help="forget: really delete (otherwise it only says what it would delete)")
    a = ap.parse_args(argv)
    v = Vault(a.vault)
    today = dt.date.fromisoformat(a.date) if a.date and a.action in ("run", "show", "status", "accept", "dismiss") else _today()
    act, ids = a.action, [x.strip() for x in ",".join(a.args).split(",") if x.strip()]
    try:
        if act in ("on", "off", "ask"):
            L.set_setting(v.root, "learning", act)
            print({"on": "Learning is ON. Run `scripts/lifeplan learn` to build the ledger and see what it notices.",
                   "off": "Learning is OFF: nothing is recorded or applied. Existing files are kept (delete with `learn forget --all --yes`).",
                   "ask": "Learning is set to ASK (same as off until you say yes)."}[act])
        elif act == "signal":
            name, val = (a.args + ["", ""])[:2]
            if name not in L.SIGNALS or val not in ("on", "off"):
                print("usage: learn signal NAME on|off   (names: " + ", ".join(L.SIGNALS) + ")")
                return 2
            L.set_setting(v.root, "signals", val, signal=name)
            print(f"signal '{name}' is {val}" + (" (past data for it stays until `learn forget --signal %s --yes`)" % name if val == "off" else ""))
        elif act == "titles":
            L.set_setting(v.root, "titles", a.args[0] if a.args else "off")
            print("titles are now " + (a.args[0] if a.args else "off") + " in the ledger")
        elif act == "explain":
            print(L.explain(v))
        elif act == "status":
            print(L.status(v, today))
        elif act in ("run", "show"):
            cfg = L.Settings(v)
            if not cfg.active:
                print(L.explain(v))
                return 0
            rows, ins = L.refresh(v, today)
            print(L.status(Vault(a.vault), today))
            pend = L.pending(v, ins)
            for i in sorted(pend, key=lambda i: -i.score):
                if act == "show" or not i.advisory:
                    print("  - " + L.fmt_proposal(i))
            if not pend:
                print("  nothing new to report (patterns need at least %d observations)." % cfg.min_n)
            print("Approve: learn accept ID  |  decline: learn dismiss ID  |  see everything: learning/insights.md")
        elif act == "accept":
            for m in L.accept(v, ids, today):
                print(m)
            L.refresh(Vault(a.vault), today)
        elif act == "dismiss":
            for m in L.dismiss(v, ids, today):
                print(m)
            L.refresh(Vault(a.vault), today)
        elif act == "revoke":
            print(f"removed {L.revoke(v, ids)} approved/dismissed line(s)")
        elif act == "forecast":
            date = dt.date.fromisoformat(a.date) if a.date else _today()
            now = parse_time(a.now) if a.now else (_now() if date == _today() else 0)
            w = L.forecast(v, date, now)
            print("\n".join(w) if w else "nothing likely to run over into the next thing")
        elif act == "log":
            date = dt.date.fromisoformat(a.date) if a.date else _today()
            if a.block:
                L.tag_block(v, date, a.block, why=a.why, felt=a.felt, actual=a.actual)
            if a.energy is not None or a.woke or a.slept:
                L.tag_day(v, date, energy=a.energy, woke=a.woke, slept=a.slept)
            print(f"logged for {date}")
        elif act == "forget":
            for m in L.forget(v, signal=a.signal, before=a.before, everything=a.all, yes=a.yes):
                print(m)
            if not a.yes:
                print("Nothing deleted. Add --yes to do it.")
        else:
            print("unknown action: " + act)
            return 2
    except (ValueError, OSError) as e:
        print("learn: " + str(e))
        return 2
    return 0


def cmd_coach(argv):
    from . import coach as C
    from . import learning as L
    ap = argparse.ArgumentParser(prog="coach", description="Gentle observations about patterns that work against you (slipping tasks, goals "
                                 "falling short, skipped rest ...). Actions: show (default) | all | on | off | ask | pattern NAME on|off | snooze ID [DAYS] | dismiss ID")
    ap.add_argument("vault")
    ap.add_argument("action", nargs="?", default="show")
    ap.add_argument("args", nargs="*")
    ap.add_argument("--date", default=None)
    a = ap.parse_args(argv)
    v = Vault(a.vault)
    today = dt.date.fromisoformat(a.date) if a.date else _today()
    act = a.action
    if act in ("on", "off", "ask"):
        L.set_setting(v.root, "coaching", act)
        print({"on": "Coaching is ON: I will mention patterns I notice, at most a few a week, never changing anything myself.",
               "off": "Coaching is OFF.", "ask": "Coaching is set to ASK (same as off until you say yes)."}[act])
    elif act == "pattern":
        name, val = (a.args + ["", ""])[:2]
        if name not in C.PATTERNS or val not in ("on", "off"):
            print("usage: coach pattern NAME on|off   (names: " + ", ".join(C.PATTERNS) + ")")
            return 2
        L.set_setting(v.root, "coach", val, signal=name, section="coach")
        print(f"coaching pattern '{name}' is {val}")
    elif act == "snooze":
        print(C.snooze(v, a.args[0] if a.args else "", int(a.args[1]) if len(a.args) > 1 else 14, today))
    elif act == "dismiss":
        print(C.dismiss(v, a.args[0] if a.args else "", today))
    elif act in ("show", "all"):
        print(C.status(v, today))
        items = C.detect(v, today) if act == "all" else C.digest(v, today, mark=act == "show")
        for n in items:
            print("  " + n.render())
        for x in C.wins(v, today):
            print("  + " + x)
    else:
        print("unknown action: " + act)
        return 2
    return 0


def cmd_sync(argv):
    from . import sync
    return sync.main(argv)


def cmd_guardrails(argv):
    from . import guardrails
    return guardrails.main(argv)


COMMANDS = {"upcoming": cmd_upcoming, "sync": cmd_sync, "learn": cmd_learn, "coach": cmd_coach, "today": cmd_today, "upgrade": cmd_upgrade, "wellbeing": cmd_wellbeing, "undo": cmd_undo, "agenda": cmd_agenda, "week": cmd_week, "goals": cmd_goals, "calendar": cmd_calendar, "guardrails": cmd_guardrails, "schedule": cmd_schedule, "validate": cmd_validate, "ics": cmd_ics, "stats": cmd_stats, "nudges": cmd_nudges,
            "leak-check": cmd_leak, "generate": cmd_generate, "watch": cmd_watch, "checkin": cmd_checkin, "replan": cmd_replan}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):       # Windows consoles default to a legacy codepage; icons and arrows must not crash
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    if not argv or argv[0] not in COMMANDS:
        print("usage: lifeplan.py {" + "|".join(COMMANDS) + "} VAULT [options]")
        return 2
    return COMMANDS[argv[0]](argv[1:])
