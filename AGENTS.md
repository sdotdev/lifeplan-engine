# AGENTS.md: changing the engine safely

For any AI agent (or person) asked to change this repo's behaviour: a new recurrence pattern, a new event
type, a planner bug, a new validator check. It is portable: no tool-specific commands beyond Python 3.

The engine is rules (markdown in `skill/rules/`) plus a reference implementation (`scripts/lp/`) plus tests.
They must always agree. A change is only finished when all three move together and the whole suite is green.

## The procedure (do these in order)

1. **Reproduce first.** Write the failing test before touching any code.
   - Behaviour of a day or an event: a scenario in `tests/scenarios/NN-name/` (see `CONTRIBUTING.md`).
   - A function or parser: a unit test in `tests/unit/`.
   - Use fictional data only. Never copy anything from a private vault; anonymise first.
   Run it and watch it fail for the right reason.
2. **Decide which rule changes.** Open the matching file in `skill/rules/`. Change the *rule* in plain words first
   (what should happen), then change the code to match. Derive test expectations from the rule, not from what
   the code currently prints.
3. **Make the smallest change that makes the test pass.** Python standard library only. No new dependencies,
   no network, no clever rewrites.
4. **Run everything**, not just your test:
   ```
   python3 tests/run_all.py                          # unit + scenarios + leak-check + vault-example + lints
   python3 scripts/validate.py vault-example --commitments
   python3 scripts/leak-check
   python3 scripts/lp/guardrails.py
   ```
   Do not commit unless **all** are green. Never skip, delete, loosen or `xfail` a test to get green; fix the
   cause. If the same command fails five times, stop and report instead of looping.
5. **Versioning:** if a change needs anything in an existing vault to change (a new file, a new setting, a renamed
   field, a behaviour change users must know about), add a migration in `scripts/lp/migrations.py`, bump
   `SCHEMA_VERSION`, add a `## N - date - title` section to `CHANGELOG.md`, and bump `schema_version` in
   `templates/config.md` and `vault-example/config.md`. Migrations must be additive, idempotent and never touch
   past days or personal prose. `tests/unit/test_update.py` enforces the contiguity.
   If a new feature makes something expressible that older vaults had to fake by hand, also add a detector in
   `scripts/lp/improve.py` (proposal only; never silent) and name it in that CHANGELOG section.
   **Update the docs that describe the behaviour:** the rule file, `templates/*` if a field was added,
   `vault-example/` if it should demonstrate it, and a dated entry in `DECISIONS.md` (what, why, alternatives).
6. **No personal data.** The leak-check must pass; do not weaken its patterns.
7. **Commit** with a message that says what behaviour changed and which test pins it.
8. **Private vault owners:** the vault pins this repo as a git submodule. After the engine change is merged,
   update the submodule pointer in the vault in its own commit and run the vault's `scripts/lifeplan check`.
   Never edit the engine from inside the vault.

## Hard invariants: never weaken, ever

These protect the person using the system. They are written in `skill/rules/replanning.md` (section "Hard
invariants") and enforced by the validator.

- Anchors never move (time, tier, location).
- Sleep is preserved (nothing before `wake` / after `sleep`).
- Nothing overlaps, and travel time is always respected, including the trip home.
- Big changes (cutting, deferring, shifts over 30 minutes, anything with other people, sick days) are asked
  about before they are applied.
- Frozen blocks (started, done, skipped, moved) are never rewritten.

A **tripwire** guards them: `guardrails.lock` holds hashes of the invariant text, the validator checks marked
`PROTECTED`, and constants marked `PROTECTED` (like `AUTO_MAX_SHIFT`). If your change makes
`python3 scripts/lp/guardrails.py` fail, or you believe an invariant is wrong or in your way, **stop**:

> Do not run `--accept`, do not edit the lock, do not reword the invariant. Explain to the human what you
> wanted to change and why, and wait for an explicit yes.

Only after the human says yes may `python3 scripts/lp/guardrails.py --accept` be run, with the approval
recorded in `DECISIONS.md`. `tests/unit/test_invariants.py` also fuzzes random events (seeded) and asserts the
invariants on every result; a failure there is a real planner bug, never a test to relax.

## Good changes vs. changes that need a human

| fine to do on your own | stop and ask |
|---|---|
| new commitment syntax, new event type, new lint | anything in the "Hard invariants" list or the tripwire |
| fixing a planner bug a test exposes | changing what is auto-applied vs. asked |
| better wording of a question or summary | removing or loosening a test or lint |
| new fields that default to the old behaviour | deleting a feature, or changing existing file formats incompatibly |
