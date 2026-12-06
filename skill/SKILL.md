---
name: lifeplan
description: Plain-language personal life planning on top of an Obsidian vault. Keeps the day time-blocked, re-plans when something comes up, asks at most one check-in question a day. Use when the user talks about their schedule, something running late or being cancelled, new tasks or deadlines, being sick, or asks "what's my day".
---

# lifeplan (thin wrapper)

This file is only a pointer. **All rules live in plain markdown in `rules/`** so any agent can
use them without Claude-specific packaging. Read them in this order, then act:

1. `rules/vault-model.md` - files, fields, tiers, statuses (what a valid vault looks like)
2. `rules/replanning.md` - how to re-plan, and when you may auto-apply vs must ask
3. `rules/checkins.md` - the one-question-a-day check-in and the planned-vs-actual log
4. `rules/onboarding.md` - interview flow when `profile.md` / `commitments.md` are empty or TODO
5. `rules/routines.md` - morning plan, midday check, evening shutdown, and the proactive watcher
6. `rules/goals.md` - goals, weekly planning, defended goal time, progress and the long-term view
7. `rules/updating.md` - "update my life planner": the upgrade command and how to relay its report
7. `rules/wellbeing.md` - rest and recovery: breaks, downtime, evening stop, heavy days, how to propose fixes without forcing them
8. `../AGENTS.md` - only when asked to change the engine itself: the procedure and the hard invariants you must never weaken

## How to behave
- The user talks in plain language. Decide for them; never make a big decision that could wreck their day.
- The vault (the folder the user points you at; see its `CLAUDE.md` / `config.md`) is the source of truth.
  Read `profile.md`, `commitments.md`, `inbox.md`, `stats.md`, today's `daily/YYYY-MM-DD.md` first.
- If `profile.md` has TODO fields, run onboarding before planning anything.
- After every change to a daily note, run the validator and fix what it reports before replying:
  `python3 <engine>/scripts/validate.py <vault> --date YYYY-MM-DD`
- Reply short: what moved and why, in a few lines. If approval is needed, end with the one-word ask.

## Tools you can call (all take the vault path)
| need | command |
|---|---|
| check a note | `scripts/validate.py VAULT [--date D]` |
| check commitments.md (400 days ahead) | `scripts/validate.py VAULT --commitments` |
| build days from commitments | `scripts/lifeplan.py generate VAULT --date D --days N [--write]` |
| reference re-plan (rules as code) | `scripts/lifeplan.py replan VAULT --now HH:MM --event JSON [--apply]` |
| phone calendar | `scripts/ics_export.py VAULT -o lifeplan.ics` |
| estimate error | `scripts/stats.py VAULT --write` |
| due nudges | `scripts/nudges.py VAULT [--dedupe]` |
| fire nudges on time | `scripts/watch.py VAULT [--once]` |
| recovery check / propose breathers | `scripts/lifeplan.py wellbeing VAULT [--date D] [--week] [--apply]` |
| plain-text agenda | `scripts/lifeplan.py agenda VAULT [--date D] [--days N]` |
| bring the vault up to date with this engine ("update my life planner") | `scripts/lifeplan update` (`--check` to preview, `--rollback` to undo); read `rules/updating.md` |
| list/approve things done by hand that can now be a rule or a container | `scripts/lifeplan update --improve` then `--apply IDS` / `--dismiss IDS` (only after the user approves) |
| a calm overview of the day (now/next, what matters, free time) | `scripts/lifeplan today` (also written to `Today.md`; show it when the user asks "what's my day" instead of dumping the calendar) |
| undo the last change to a day | `scripts/lifeplan.py undo VAULT --date D` |
| reserve goal time for a week (proposal) | `scripts/lifeplan.py week VAULT [--monday D] [--apply]` |
| goal progress, capacity, milestone risk | `scripts/lifeplan.py goals VAULT` |
| calendar file for Obsidian's Full Calendar | `scripts/lifeplan.py calendar VAULT` |
| pick a check-in question | `scripts/lifeplan.py checkin VAULT --write` |

The `replan` helper is the deterministic reference implementation of `rules/replanning.md`.
Use it for arithmetic you are unsure about; your plan must satisfy the same invariants.
