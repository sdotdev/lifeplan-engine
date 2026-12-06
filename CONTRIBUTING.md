# Contributing

Thanks for helping. **If you are an AI agent changing the engine, follow `AGENTS.md` (procedure + hard invariants).** Three rules:

1. **No personal data, ever.** This repo is public. Use fictional names, `example.com` addresses, invented places.
   `scripts/leak-check` scans for emails, phone numbers, street addresses and (optionally) literal terms from a private
   profile. Install the hook once: `scripts/install-hooks.sh`.
2. **Rules are markdown first.** Behaviour changes go in `skill/rules/*.md`. If the reference implementation
   (`scripts/lp/planner.py`) disagrees with the rules, one of them is a bug; fix both in the same commit.
3. **Every behaviour change has a test.** Python 3 standard library only; no network installs.

## Run the tests
```
python3 tests/run_all.py          # unit tests + all scenarios + leak-check + vault-example; rewrites tests/REPORT.md
python3 tests/run_scenarios.py -v # scenarios only, verbose
python3 -m unittest discover -s tests/unit
```

## Change something vaults depend on
Add a migration, bump `SCHEMA_VERSION`, add a CHANGELOG section (see AGENTS.md rule 5). `tests/fakevaults/oldvault/`
is a pre-versioning fictional vault used to prove upgrades are additive.

## Add a scenario
A scenario is a directory `tests/scenarios/NN-short-name/` with:
- `scenario.json`: `description`, `date`, `steps` (each: `now`, `message`, structured `event`, `expect`, optional `approve`), optional `final` checks.
- `vault/`: files overlaid on `tests/fakevaults/base/` (usually `daily/YYYY-MM-DD.md`; may also override `profile.md`, `inbox.md`, `stats.md`).

Events: `extend`, `add`, `free_time`, `cancel`, `sick` (see `planner.replan` docstring). Expectation keys: `kind`, `auto_apply`,
`fits`, `moved` (exact title -> new start), `dropped`, `deferred`, `scheduled`, `added`, `duration`, `inbox_done`,
`options`, `recommended_first`, `label_contains`, `reasons_contain`, `attention_count`, `question_count`, `unchanged`.
Derive expectations from the **rules**, not from what the code currently prints. The runner also validates every resulting plan
(and every option), including that anchors did not move.

Scenario kinds: `replan` (default), `checkin`, `nudges`, `commitments` (steps are `{date, expect: {blocks: {title: "HH:MM-HH:MM"}, travel_buffer}}`; the runner generates each day from `commitments.md`, validates it, and lints the file).

## Bring a real disruption back as a scenario (from a private vault)
1. Copy the day note from before the bad re-plan; replace every title, place and person with fictional ones; keep the times and tiers.
2. Put it in a new `tests/scenarios/NN-name/vault/daily/<date>.md`; override `profile.md` only if the travel times matter (fictional places).
3. Write the message as the user said it (anonymised), the structured event, and the expectation of what *should* have happened.
4. `python3 tests/run_scenarios.py --filter NN-name` should fail first; fix the rules/code until it passes; run `tests/run_all.py`.
5. Commit. The pre-commit hook runs leak-check.
