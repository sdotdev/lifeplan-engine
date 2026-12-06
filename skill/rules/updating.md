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
4. Offer to commit. Suggest `git diff` first. Never push, except through `scripts/lifeplan sync` when the vault has `sync: git` (see `sync.md`).
5. If anything looks wrong: `scripts/lifeplan update --rollback` restores the previous state (files created by the
   upgrade are removed only if the user has not edited them since).

## Improvements (proposals)
After an upgrade the report may end with **Improvements you can approve**: things the vault does by hand that the engine can now do
properly, each with a before and an after. `scripts/lifeplan update --improve` lists them any time.
1. Show them to the person in plain words (what is typed by hand now, what one line replaces it). **Never apply on your own.**
2. When they approve some: `scripts/lifeplan update --improve --apply ID[,ID]` (or `--apply all`). It backs up first and rolls itself back if the
   vault would validate worse. `scripts/lifeplan update --rollback` undoes it afterwards.
3. When they decline: `scripts/lifeplan update --improve --dismiss ID` so it is not proposed again.
Detectors: `recurrence` (hand-typed repeats -> one rule: weekly, nth weekday, every N weeks, alternate weeks, monthly; existing notes are
left as they are, new days get it automatically) and `container` (the same back-to-back run at one place on several days -> one block with children).
Each detector is listed in the CHANGELOG section of the version that ships it, and a vault is only offered detectors newer than its own version
during `update`; `--improve` always runs them all.

## Rules
- Migrations never touch past days, never delete or rewrite personal prose, never overwrite a customised
  `scripts/lifeplan` (they report it instead).
- A vault newer than the engine is refused: update the engine first.
- Never edit `engine/` from the vault; a failed fetch means work offline with `--no-fetch`.
- If the vault's wrapper predates `update`: update the submodule, then run
  `python3 engine/scripts/lifeplan.py upgrade .`; that refreshes the wrapper too.

When the report says learning and coaching are available but OFF, relay it in one line and offer them (see `learning.md`); do not enable them without a yes. `update --improve` may list a `learning` proposal once there are two weeks of logged days: present it, apply only on approval.
