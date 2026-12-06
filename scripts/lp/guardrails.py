"""Tripwire for the engine's hard invariants.

The text of the invariants (skill/rules/replanning.md between HARD-INVARIANTS markers), the validator checks
between `PROTECTED:BEGIN/END` in validate.py, and the `PROTECTED` constant lines are hashed into
`guardrails.lock`. The test suite fails when they no longer match, so an agent (or a person) cannot weaken
them as a side effect of an unrelated change. If the change is intended AND the human approved it:
    python3 scripts/guardrails.py --accept
and record the decision in DECISIONS.md.
"""
import hashlib
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LOCK = os.path.join(ROOT, "guardrails.lock")


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def protected_text():
    parts = []
    m = re.search(r"<!-- HARD-INVARIANTS:BEGIN -->(.*?)<!-- HARD-INVARIANTS:END -->", _read("skill/rules/replanning.md"), re.S)
    parts.append(("invariants", m.group(1) if m else ""))
    m = re.search(r"# PROTECTED:BEGIN.*?\n(.*?)# PROTECTED:END", _read("scripts/lp/validate.py"), re.S)
    parts.append(("validator", m.group(1) if m else ""))
    consts = [l.strip() for l in _read("scripts/lp/planner.py").splitlines() if "# PROTECTED" in l]
    parts.append(("constants", "\n".join(consts)))
    return parts


def normalise(t):
    return "\n".join(l.rstrip() for l in t.strip().splitlines() if l.strip())


def current():
    return {name: hashlib.sha256(normalise(t).encode()).hexdigest() for name, t in protected_text()}


def stored():
    if not os.path.exists(LOCK):
        return {}
    out = {}
    for line in open(LOCK, encoding="utf-8"):
        if line.strip() and not line.startswith("#"):
            k, _, v = line.partition(" ")
            out[k] = v.strip()
    return out


def check():
    """Return a list of problems (empty = intact)."""
    cur, old = current(), stored()
    probs = []
    for name, text in protected_text():
        if not normalise(text):
            probs.append(f"protected section '{name}' is missing or empty (markers removed?)")
    for k in cur:
        if old.get(k) != cur[k]:
            probs.append(f"protected section '{k}' changed")
    return probs


def accept():
    with open(LOCK, "w", encoding="utf-8") as f:
        f.write("# Hashes of the hard invariants. Do not edit by hand; see scripts/lp/guardrails.py and AGENTS.md.\n")
        for k, v in sorted(current().items()):
            f.write(f"{k} {v}\n")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--accept" in argv:
        accept()
        print("guardrails.lock updated: record the human's approval in DECISIONS.md")
        return 0
    probs = check()
    for p in probs:
        print("GUARDRAIL:", p)
    if probs:
        print("Stop. Hard invariants may only change with the human's explicit approval (AGENTS.md).")
    else:
        print("guardrails: intact")
    return 1 if probs else 0


if __name__ == "__main__":
    sys.exit(main())
