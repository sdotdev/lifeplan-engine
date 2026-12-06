# Goals and week planning

For the big things that are not "fill the gaps": a business, a thesis, a skill, a health goal. They get **protected,
scheduled time** every week around the person's fixed commitments, and a long-term view. Everything below uses the same
tiers, invariants and ask-before-big-changes rule as the rest of the system (see `replanning.md`).

## goals.md
One goal per line, milestones indented under it. Only `- ` lines count; prose, headings and code fences are ignored.
```
- Business | weekly=10h | min_session=90m | max_session=3h | per_day=4h | days=Mon-Sat | window=09:00-13:00 | energy=high | priority=1
  - [ ] Launch landing page | due=2026-04-30 | est=30h
  - [x] Register the company | est=4h
```
| field | meaning |
|---|---|
| `weekly` | the target time per week. **Needs a unit**: `10h`, `90m`, `1h30m` (a bare number is an error: hours or minutes?) |
| `min_session` / `max_session` / `per_day` | smallest and longest single session (defaults 45m / 3h) and the most per day (default = max_session) |
| `days` | days it may be scheduled (default Mon-Fri), same syntax as commitments |
| `window` | times of day it may be scheduled, e.g. `09:00-13:00` (default: the whole waking day after the morning buffer) |
| `energy` | `high`/`low`: try the person's matching energy window first, fall back to the whole window |
| `priority` | 1 (most important) to 5 (default 2): scarce time goes to lower numbers first |
| `from` / `until` | the period the goal is active; `status=paused|done` switches it off |
| `catchup` | the most shortfall that may be carried into one week (default: half of `weekly`) |
| `location` | default `any` |
Milestones: `due=YYYY-MM-DD` and `est=<time>` (both optional).

## The weekly plan (`lifeplan.py week VAULT [--monday D] [--apply]`)
1. Facts: this week's **target** (scaled down if the person is away for part of it: all-day `mode=away` days do not count),
   plus **carry-in**, minus time already **done** (actual time when logged) and already **planned**.
2. Reserve the rest as sessions of `min_session`..`max_session`, goals in priority order, each session on the allowed day with the
   least goal time so far, in the earliest slot that fits its window (energy window first), **around every commitment, with
   travel both ways**. Only the final session may be shorter than `min_session` (down to 30 min). Nothing is placed in the past.
3. Each session is a normal block: `tier=FLEXIBLE | category=goal | goal=<Title> | priority=<n>`. They are the defended time:
   - re-plans slide them later or to another day before touching anything else of the same tier, and **never drop them**
     (they are FLEXIBLE, not DROPPABLE); moving one to another day is a deferral and needs approval like any other;
   - shutdown carries unfinished ones forward like other flexible work.
4. If the target does not fit, say so plainly ("Business: 3h short ... lower the target, widen days/window, or free time") and
   offer exactly those choices. Never squeeze sleep, anchors or travel to make it fit.
5. **A week plan is always a proposal**: it adds blocks on several days. Apply only after a one-word yes. Re-running only tops up
   what is still missing (idempotent).

## Progress and shortfall
Done time per goal per week comes from the daily notes (`status=done`, `actual` when logged). A shortfall rolls into the next
week as carry-in, **capped by `catchup`** so one bad week does not create an impossible one. A previous week with no notes
carries nothing (no data is not failure).

## The long-term view (`lifeplan.py goals VAULT`)
Per goal: progress this week, the next weeks' target versus the **free time that actually exists** inside the goal's days and
window (flags weeks that cannot fit), and for each open milestone the hours per week it needs to hit its date, with **AT RISK**
when that is more than the weekly target. The weekly review (`stats.py --weekly`) includes a Goals section.

## Routines
- **Weekly planning (Sunday evening or Monday morning):** read the goals report, ask the one question that matters ("anything
  this week that should change the targets?"), run `week`, show the proposal, apply on yes.
- **Daily:** goal blocks appear in the morning plan like anything else. After a session, log it done (with `actual`).
- **Weekly review:** look at done vs target per goal, drop or reshape goals that keep missing, and re-plan.
