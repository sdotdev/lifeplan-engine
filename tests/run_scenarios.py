#!/usr/bin/env python3
"""Scenario runner.

Each scenario directory holds:
  scenario.json  - description, steps (message, now, structured event, expectations), final checks
  vault/         - files overlaid on tests/fakevaults/base to form the starting fake vault

For every step the runner (1) applies the replanning rules via scripts/lp/planner.py,
(2) asserts the step's expectations, (3) applies the plan (or each option) to a COPY of
the vault and runs the validator on every day note, including the anchors-unmoved check
against the previous version. A scenario passes only if all assertions hold.

Usage: tests/run_scenarios.py [--filter SUBSTR] [-v]
"""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

from lp import checkin as checkin_mod, nudges, planner  # noqa: E402
from lp.model import Day, Vault  # noqa: E402
from lp.util import fmt_time, parse_time  # noqa: E402
from lp.validate import has_errors, validate_commitments, validate_vault  # noqa: E402

BASE = os.path.join(HERE, "fakevaults", "base")
SCEN = os.path.join(HERE, "scenarios")


class Check:
    def __init__(self):
        self.items = []  # (ok, text)

    def eq(self, label, got, want):
        self.items.append((got == want, f"{label}: expected {want!r}, got {got!r}" if got != want else f"{label} = {want!r}"))

    def true(self, label, cond, detail=""):
        self.items.append((bool(cond), label + (f" ({detail})" if detail and not cond else "")))

    @property
    def ok(self):
        return all(o for o, _ in self.items)


def make_vault(scn_dir):
    tmp = tempfile.mkdtemp(prefix="lifeplan-scn-")
    shutil.copytree(BASE, tmp, dirs_exist_ok=True)
    over = os.path.join(scn_dir, "vault")
    if os.path.isdir(over):
        shutil.copytree(over, tmp, dirs_exist_ok=True)
    return tmp


def validate_all(path):
    res = validate_vault(path)
    errs = [str(i) for issues in res.values() for i in issues if i.level == "error"]
    return errs, len(res)


def blocks_of(vault_path, date, active=True):
    v = Vault(vault_path)
    d = v.load_day(date)
    return [b for b in d.blocks if (b.active if active else True)]


def span(b):
    return f"{fmt_time(b.start)}-{fmt_time(b.end)}"


def check_result(res, exp, chk, date):
    d = date
    for key, want in exp.items():
        if key == "kind":
            chk.eq("kind", res.kind, want)
        elif key == "auto_apply":
            chk.eq("auto_apply", res.auto_apply, want)
        elif key == "fits":
            chk.eq("fits", res.fits, want)
        elif key == "moved":
            chk.eq("moved (title->new start)", {t: fmt_time(n) for t, o, n in res.moved}, want)
        elif key == "dropped":
            chk.eq("dropped", sorted(res.dropped), sorted(want))
        elif key == "deferred":
            chk.eq("deferred", sorted((t, x.isoformat()) for t, x in res.deferred), sorted(map(tuple, want)))
        elif key == "scheduled":
            chk.eq("scheduled later", sorted((t, x.isoformat()) for t, x in res.scheduled), sorted(map(tuple, want)))
        elif key == "reasons_contain":
            text = " | ".join(res.reasons)
            for w in want:
                chk.true(f"approval reason mentions '{w}'", w in text, text)
        elif key == "added":
            day = res.days.get(d)
            for title, sp in want.items():
                got = next((span(b) for b in (day.blocks if day else []) if b.title == title and b.status == "planned"), None)
                chk.eq(f"added '{title}'", got, sp)
        elif key == "duration":
            day = res.days.get(d)
            for title, mins in want.items():
                got = next((b.duration for b in (day.blocks if day else []) if b.title == title), None)
                chk.eq(f"duration of '{title}'", got, mins)
        elif key == "inbox_done":
            chk.eq("scheduled from inbox", sorted(res.inbox_done), sorted(want))
        elif key == "options":
            chk.eq("number of options", len(res.options), want)
        elif key == "recommended_first":
            rec = [o.recommended for o in res.options]
            chk.eq("recommended option listed first (and only one)", rec[:1] + [any(rec[1:])], [True, False])
        elif key == "label_contains":
            chk.true(f"first option label contains '{want}'", res.options and want in res.options[0].label,
                     res.options[0].label if res.options else "no options")
        elif key == "attention_count":
            chk.eq("anchors flagged for the user", len(res.attention), want)
        elif key == "question_count":
            chk.eq("clarifying questions", 1 if res.question else 0, want)
        elif key == "unchanged":
            chk.eq("no day changed", res.days, {})
        else:
            chk.true(f"unknown expectation {key}", False)


def run_replan(spec, scn_dir, verbose=False):
    chk, log = Check(), []
    tmp = make_vault(scn_dir)
    try:
        date = dt.date.fromisoformat(spec["date"])
        errs, n = validate_all(tmp)
        chk.true(f"starting fake vault is valid ({n} notes)", not errs, "; ".join(errs))
        for i, step in enumerate(spec["steps"], 1):
            v = Vault(tmp)
            now = parse_time(step["now"])
            event = step.get("event")
            if step.get("interpret") or event is None:
                event = planner.interpret(step["message"], now)
                chk.eq(f"step {i}: message interpreted as", event["type"], "unclear")
            res = planner.replan(v, date, now, event)
            log.append(f"step {i} [{step['now']}] \"{step['message']}\" -> {res.summary}")
            check_result(res, step.get("expect", {}), chk, date)
            # validate the proposal(s) on copies
            variants = [(None, "plan")] if not res.options else [(n, f"option {n}") for n in range(1, len(res.options) + 1)]
            if res.kind in ("plan",) and (res.days or res.options):
                for opt, label in variants:
                    cp = tempfile.mkdtemp(prefix="lifeplan-scn-cp-")
                    try:
                        shutil.copytree(tmp, cp, dirs_exist_ok=True)
                        planner.apply_result(Vault(cp), res, opt)
                        errs, _ = validate_all(cp)
                        chk.true(f"step {i}: validator passes on {label}", not errs, "; ".join(errs))
                    finally:
                        shutil.rmtree(cp, ignore_errors=True)
            approve = step.get("approve")
            if res.kind == "plan" and (res.auto_apply or approve):
                opt = approve if isinstance(approve, int) and not isinstance(approve, bool) else None
                if res.options and opt is None:
                    opt = 1
                planner.apply_result(Vault(tmp), res, opt)
                errs, _ = validate_all(tmp)
                chk.true(f"step {i}: validator passes after applying", not errs, "; ".join(errs))
        fin = spec.get("final", {})
        for title, sp in fin.get("blocks", {}).items():
            got = next((span(b) for b in blocks_of(tmp, date) if b.title == title), None)
            chk.eq(f"final '{title}'", got, sp)
        for title, st in fin.get("statuses", {}).items():
            got = next((b.status for b in blocks_of(tmp, date, False) if b.title == title), None)
            chk.eq(f"final status of '{title}'", got, st)
        for title, act in fin.get("actual", {}).items():
            got = next((b.extra.get("actual") for b in blocks_of(tmp, date) if b.title == title), None)
            chk.eq(f"final actual of '{title}'", got, act)
        for title, tb in fin.get("travel_buffer", {}).items():
            got = next((b.travel_buffer for b in blocks_of(tmp, date) if b.title == title), None)
            chk.eq(f"final travel_buffer of '{title}'", got, tb)
        for dstr, blks in fin.get("day_blocks", {}).items():
            bl = blocks_of(tmp, dt.date.fromisoformat(dstr))
            for title, sp in blks.items():
                chk.eq(f"final {dstr} '{title}'", next((span(b) for b in bl if b.title == title), None), sp)
        # anchors never moved: compare original anchors with final ones
        orig = Day.load(os.path.join(tmp, ".lifeplan", "history", sorted(os.listdir(os.path.join(tmp, ".lifeplan", "history")))[0])) \
            if os.path.isdir(os.path.join(tmp, ".lifeplan", "history")) else None
        if orig:
            cur = {b.key(): b for b in Day.load(os.path.join(tmp, "daily", f"{date}.md")).blocks}
            moved = [b.title for b in orig.blocks if b.tier == "ANCHOR" and (b.key() not in cur or cur[b.key()].end != b.end)]
            chk.eq("anchors unmoved across the whole scenario", moved, [])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return chk, log


def run_checkin(spec, scn_dir, verbose=False):
    chk, log = Check(), []
    tmp = make_vault(scn_dir)
    try:
        date = dt.date.fromisoformat(spec["date"])
        for step in spec["steps"]:
            q = checkin_mod.write_question(tmp, date)
            q2 = checkin_mod.write_question(tmp, date)  # second call must add nothing
            text = open(os.path.join(tmp, "daily", f"{date}.md")).read()
            log.append(f"question: {q}")
            exp = step["expect"]
            chk.true("a question was chosen", q)
            chk.true(f"question mentions '{exp['question_contains']}'", q and exp["question_contains"] in q, q)
            chk.eq("questions written in today's note", text.count("- Q:"), exp["question_count"])
            chk.eq("second call adds no second question", q2, None)
            chk.true("answer line present so it can be skipped", "- A:" in text)
            errs, _ = validate_all(tmp)
            chk.true("validator still passes", not errs, "; ".join(errs))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return chk, log


def run_nudges(spec, scn_dir, verbose=False):
    chk, log = Check(), []
    tmp = make_vault(scn_dir)
    try:
        date = dt.date.fromisoformat(spec["date"])
        for step in spec["steps"]:
            out = nudges.due_nudges(tmp, date, parse_time(step["now"]))
            text = " || ".join(m for _, m in out)
            log.append(f"{step['now']}: {text or '(nothing)'}")
            exp = step["expect"]
            if exp.get("none"):
                chk.eq(f"{step['now']}: no nudges", out, [])
            for w in exp.get("contains", []):
                chk.true(f"{step['now']}: nudge contains '{w}'", w in text, text)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return chk, log


def run_commitments(spec, scn_dir, verbose=False):
    """Generate days from commitments.md and check what applies (and that the lint is clean)."""
    chk, log = Check(), []
    tmp = make_vault(scn_dir)
    try:
        v = Vault(tmp)
        chk.eq("commitments.md parses without errors", v.commitment_errors, [])
        if spec.get("lint", True):
            first = dt.date.fromisoformat(spec["steps"][0]["date"])
            bad = [str(i) for i in validate_commitments(tmp, first, spec.get("horizon", 120)) if i.level == "error"]
            chk.true("commitments lint is clean", not bad, "; ".join(bad))
        for step in spec["steps"]:
            d = dt.date.fromisoformat(step["date"])
            day = v.generate_day(d)
            got = {}
            for b in sorted(day.blocks, key=lambda b: b.start):  # repeated titles (several windows) get " (2)", ...
                k, n = b.title, 2
                while k in got:
                    k, n = f"{b.title} ({n})", n + 1
                got[k] = span(b)
            log.append(f"{d} {d.strftime('%a')}: " + (", ".join(f"{t} {s}" for t, s in got.items()) or "(nothing)"))
            exp = step["expect"]
            if "blocks" in exp:
                chk.eq(f"{d} blocks", got, exp["blocks"])
            for t, n in exp.get("travel_buffer", {}).items():
                b = next((b for b in day.blocks if b.title == t), None)
                chk.eq(f"{d} travel_buffer of '{t}'", b.travel_buffer if b else None, n)
            from lp.validate import validate_day
            errs = [str(i) for i in validate_day(day, v.profile) if i.level == "error"]
            chk.true(f"{d}: generated day passes the validator", not errs, "; ".join(errs))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return chk, log


RUNNERS = {"replan": run_replan, "checkin": run_checkin, "nudges": run_nudges, "commitments": run_commitments}


def run_all(filt=None, verbose=False):
    results = []
    for name in sorted(os.listdir(SCEN)):
        d = os.path.join(SCEN, name)
        if not os.path.isfile(os.path.join(d, "scenario.json")) or (filt and filt not in name):
            continue
        spec = json.load(open(os.path.join(d, "scenario.json")))
        try:
            chk, log = RUNNERS[spec.get("kind", "replan")](spec, d, verbose)
        except Exception as e:  # a crash is a failure, with the traceback in the report
            import traceback
            chk, log = Check(), [traceback.format_exc()]
            chk.true("scenario ran without crashing", False, repr(e))
        results.append({"name": name, "description": spec["description"], "kind": spec.get("kind", "replan"),
                        "ok": chk.ok, "checks": chk.items, "log": log})
    return results


def main():
    filt = None
    if "--filter" in sys.argv:
        filt = sys.argv[sys.argv.index("--filter") + 1]
    verbose = "-v" in sys.argv
    results = run_all(filt, verbose)
    for r in results:
        print(("PASS " if r["ok"] else "FAIL ") + r["name"])
        if verbose or not r["ok"]:
            for l in r["log"]:
                print("    |", l)
            for ok, t in r["checks"]:
                if verbose or not ok:
                    print("   ", "ok  " if ok else "FAIL", t)
    bad = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(bad)}/{len(results)} scenarios passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
