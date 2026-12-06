# Updating the life planner

Trigger phrases: "update my life planner", "get up to date", "upgrade", "what's new".

## What to do
1. Run `scripts/lifeplan update --check` first and show the user the short plan (version from -> to, what would change).
2. If they have not said otherwise, run `scripts/lifeplan update`. It pulls the latest engine (submodule), backs up
   every file it will touch to `.lifeplan/backups/<stamp>/`, applies additive migrations, then re-runs the validator,
   the commitments/goals lints and the wellbeing check.
3. Relay the report in a few lines: new features (from `CHANGELOG.md`), files changed, and every item under
   "Needs your attention" (these are things only the person can decide, for example commitments without a
   location, installing the Obsidian plugin, filling in `goals.md`).
4. Offer to commit. Suggest `git diff` first. Never push.
5. If anything looks wrong: `scripts/lifeplan update --rollback` restores the previous state (files created by the
   upgrade are removed only if the user has not edited them since).

## Rules
- Migrations never touch past days, never delete or rewrite personal prose, never overwrite a customised
  `scripts/lifeplan` (they report it instead).
- A vault newer than the engine is refused: update the engine first.
- Never edit `engine/` from the vault; a failed fetch means work offline with `--no-fetch`.
- If the vault's wrapper predates `update`: update the submodule, then run
  `python3 engine/scripts/lifeplan.py upgrade .`; that refreshes the wrapper too.
