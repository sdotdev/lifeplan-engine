#!/usr/bin/env python3
"""Run replan scenarios with a real LLM through the `claude` CLI (headless), then check invariants.

NOT RUN during the initial build: the build container's `claude` CLI was not signed in.
Needs: `claude` on PATH and signed in. Costs tokens. Usage:
    tests/run_scenarios_llm.py [--filter SUBSTR]

For each replan scenario the model is told to follow skill/rules, given the fake vault and the user's
message, and may edit files in a temp copy. Then we check: validator passes on all notes (incl. anchors
unmoved vs history), and approval behaviour matches the scenario: scenarios expecting auto_apply=False
must leave today's note unchanged (proposal only), and auto_apply=True must change it.
Exact slots are NOT asserted (an LLM may choose a different valid slot).
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import run_scenarios as rs  # noqa: E402


def main():
    if not shutil.which("claude"):
        print("claude CLI not found")
        return 2
    filt = sys.argv[sys.argv.index("--filter") + 1] if "--filter" in sys.argv else None
    bad = 0
    for name in sorted(os.listdir(rs.SCEN)):
        d = os.path.join(rs.SCEN, name)
        spec = json.load(open(os.path.join(d, "scenario.json")))
        if spec.get("kind", "replan") != "replan" or (filt and filt not in name):
            continue
        tmp = rs.make_vault(d)
        try:
            shutil.copytree(os.path.join(ROOT, "skill"), os.path.join(tmp, "engine", "skill"))
            shutil.copytree(os.path.join(ROOT, "scripts"), os.path.join(tmp, "engine", "scripts"))
            note = os.path.join(tmp, "daily", spec["date"] + ".md")
            for step in spec["steps"]:
                before = open(note).read()
                prompt = (f"You are the lifeplan assistant. Read engine/skill/SKILL.md and the rules it points to. Vault: current directory. "
                          f"Today is {spec['date']}, local time {step['now']}. The user says: \"{step['message']}\". "
                          "Follow the rules exactly: apply the change to the daily note ONLY if the auto-apply conditions are all met; "
                          "otherwise do not edit any file and just propose. If approval needed and the user's next message is 'ok', stop here.")
                subprocess.run(["claude", "-p", prompt, "--permission-mode", "acceptEdits"], cwd=tmp, timeout=600,
                               capture_output=True, text=True)
                after = open(note).read()
                exp = step.get("expect", {})
                changed = before != after
                errs, _ = rs.validate_all(tmp)
                ok = not errs
                if exp.get("kind") == "clarify":
                    ok = ok and not changed
                elif "auto_apply" in exp and exp.get("fits", True):
                    ok = ok and (changed == exp["auto_apply"])
                print(("PASS " if ok else "FAIL ") + name, "; ".join(errs[:2]))
                bad += not ok
                if not ok:
                    break
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
