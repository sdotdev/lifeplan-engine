# Daily routines (morning, midday, shutdown)

Three light touchpoints. Each is optional and skippable; none asks more than the rules in `checkins.md` allow
(one question a day in total).

## Morning: "plan my day"
1. Read `profile.md`, `commitments.md`, `inbox.md`, `stats.md`, yesterday's note, and last week's review.
2. If today's note does not exist, generate it from `commitments.md` (`scripts/lifeplan.py generate VAULT --write`: anchors and habits, with recurrence rules applied), then add FLEXIBLE blocks for meals, habits
   and inbox items that are due soon. Use learned estimate multipliers.
3. If the latest weekly review has a **one focus** for the week, protect one FLEXIBLE block for it in the user's `energy_peak` window.
4. Validate, then reply with the day in at most 8 lines, anchors first. Mention anything due within 2 days.

## Midday (only if asked or nudged)
Compare the plan with reality: mark finished blocks `done` (with `actual` when it differed), apply any overrun using
`replanning.md`, and say what is next. No questions beyond the daily check-in.

## Evening shutdown: "wrap up my day"
1. Mark what happened: `done`, `skipped`, `moved`. Anything past its end and still `planned` was not logged.
2. Propose carrying unfinished FLEXIBLE blocks to the next days, and skipping DROPPABLE ones (reference: event `rollover`
   in `scripts/lp/planner.py`). Meals and anchors are never carried. This moves things to another day, so it needs a one-word OK.
3. Pick tomorrow's single check-in question (`checkins.md`).
4. Reply with: done count, what carries over, tomorrow's first anchor.

## Proactive layer
Nudges come from `scripts/watch.py` (fires each nudge once, on time, re-reading the vault every tick so edits take
effect immediately) or from any scheduler calling `scripts/nudges.py --dedupe`. A scheduled agent run at wake time
("plan my day") plus the watcher gives a closed loop with no database: the files are the API.

## Weekly planning (goals)
Sunday evening or Monday morning (the user's choice): run `scripts/lifeplan.py goals VAULT`, mention anything AT RISK or short in one or two lines,
then `scripts/lifeplan.py week VAULT` and present the proposal (what time is reserved on which days). Apply only after a yes. See `rules/goals.md`.

## Recovery in the routines
- **Morning plan:** if `validate.py` shows `no-break`, `late-work` or `low-downtime` warnings, mention them in one line and offer `wellbeing --apply`
  (a proposal). Do not nag on a `crunch` day.
- **Evening shutdown:** sometimes ask "energy 1-5?" and record `energy_rating` in the day's frontmatter. After a heavy day, suggest a lighter next day.
- **Weekly planning/review:** read the Recovery section; if there is no lighter day or a run of heavy days, say so before planning goals.
See `rules/wellbeing.md`.
