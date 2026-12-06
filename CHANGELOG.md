# Changelog

Each release has a **schema number** (the vault's `schema_version` in `config.md`). `scripts/lifeplan update` reads this file
to tell you what is new since your vault's version and runs the migrations for each step. Newest first.
**Rule for contributors (AGENTS.md):** any change that needs something in a vault (a new file, field, default, setting or wrapper change)
adds a migration in `scripts/lp/migrations.py`, bumps `SCHEMA_VERSION`, and adds a section here.

## 5 - 2026-12-06 - Update command and versioning
- `scripts/lifeplan update` (fetch the latest engine, migrate the vault non-destructively, report what changed and what needs you);
  `--check` previews, `--rollback` undoes the last upgrade. Backups go to `.lifeplan/backups/<timestamp>/`.
- Your vault now records `schema_version` in `config.md`. The vault wrapper `scripts/lifeplan` is refreshed (only if it is a known earlier
  engine-shipped version; a customised wrapper is left alone and reported). Unknown commands are passed to the engine.
- Fix: a new item with `start=` and `after=` now takes the earliest slot after its predecessor.

## 4 - 2026-12-06 - Rest and recovery
- Wellbeing checks (breaks, downtime, evening stop, heavy day/week, `crunch: true`, `energy_rating`), `wellbeing --apply` proposals, `undo`, `agenda`.
- Migration: adds a commented settings block to `profile.md` (defaults apply without it).

## 3 - 2026-12-06 - Goals, week planning and the Obsidian calendar
- `goals.md`, `week`, `goals`, `calendar` (writes `calendar/lifeplan.ics` for Obsidian's Full Calendar plugin).
- Migration: creates `goals.md` (placeholder) if missing and adds `calendar_ics` to `config.md`.
- Needs you: install the Full Calendar Remastered plugin from Obsidian's community store and add the ICS source (see the vault README).

## 2 - 2026-12-06 - Rich recurrence and travel both ways
- Recurrence in `commitments.md` (nth weekday, alternating weeks, every-N, dates, `unless`, ...), all-day events, priorities, energy, duration ranges,
  `after=`, `prep=`, `pause`, `schedule`, hardened lints, guardrails.
- **Behaviour change:** a block with no `location` is now **at home** (before, it inherited the previous place); `location=any` means "wherever I am".
  Travel is enforced both ways, including the trip home before bed.
- Migration: adds `location=any` to location-less blocks in today's and future daily notes, which keeps the old behaviour for them.
- Needs you: commitments without a `location` are treated as at home now; check them if any are away from home.

## 1 - initial
- Vault model, validator, replanner, check-ins, nudges, watcher, `.ics` export.
