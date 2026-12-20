# Changelog

Each release has a **schema number** (the vault's `schema_version` in `config.md`). `scripts/lifeplan update` reads this file
to tell you what is new since your vault's version and runs the migrations for each step. Newest first.
**Rule for contributors (AGENTS.md):** any change that needs something in a vault (a new file, field, default, setting or wrapper change)
adds a migration in `scripts/lp/migrations.py`, bumps `SCHEMA_VERSION`, and adds a section here.

## 11 - 2026-12-20 - One slip no longer sinks the day: `reset`, `min=`, `must=`
Why: a real vault stopped following its plan whenever one block slipped (the "what-the-hell effect": a small lapse read as failure, so the rest of the day is abandoned). The re-plan existed but you had to explain what happened.
- **`reset` event** (`replan --event '{"type":"reset"}'`; "reset the rest of today", "I'm behind", "start over"): every planned, non-anchor block that was due before now and never started or logged goes back into the rest of today from now, by the normal least-disturbance placement. Meals and rest are not re-placed. The originals are marked `skipped` with the neutral note "slipped; re-planned from now". The usual approval rules apply (shifts over 30 min, cuts, anchors).
- **`min=N`** on a block: the shortest version worth doing. Used when the full length no longer fits after a reset.
- **`must=yes`** on a block: re-placed before other slipped blocks.
- Rules: `skill/rules/replanning.md` section 5d. Scenario 30 pins it. Migration 11 only announces it.

## 10 - 2026-12-07 - Hard deadlines on blocks: do it today, but never later than `due`
- A block in a daily note takes `due=YYYY-MM-DD` or `due=YYYY-MM-DD HH:MM`, like an inbox item always could. The block's own day/time is the soft plan; `due` is the hard limit.
- The deadline travels with the task: evening **rollover**, "carry over" and any move to another day only place it on a day up to and including `due` (before the due time on that day).
  If no slot exists before it, the task goes to the inbox marked **AT RISK** (with its `due`) and the proposal says so, instead of silently landing after the deadline.
- `validate` warns when a planned block sits after its deadline (`deadline`) and when today is its last possible day (`deadline-today`); both show first in Today.md's heads-up.
- Coaching: a task that slips with a deadline within 3 days is raised after 2 slips (not 3), and the nudge names the deadline. Still observation + options only.
- No vault changes and no new setting: it only acts on blocks that carry `due=`. Migration 10 just announces it.

## 9 - 2026-12-06 - Read your plan on your phone (opt-in git sync) and see the next days
- **`Upcoming.md` / `scripts/lifeplan upcoming [--days N]`**: the next 7 days (config.md `upcoming_days`, 1-31; `upcoming: off` disables) in the style of Today.md: per day the shape
  (fixed / flexible / focus / rest / free), the fixed things and goal sessions in order, up to two wellbeing heads-ups, plus what is due in the window and at most one coaching line.
  Days with no note yet are labelled and show what your routine gives. Refreshed with the calendar and Today.md; git-ignored like Today.md, but `sync` publishes it for the phone.
- **`scripts/lifeplan sync`** pushes the private vault to its own git remote so Obsidian on a phone can pull it. Opt-in: `config.md` `sync: off` (default) or `git`.
  It refreshes the calendar and `Today.md`, validates and leak-checks first, commits, rebases onto newer remote commits, and pushes. `--dry-run`, `--no-push`, `-m MSG`.
- Only the vault is ever pushed: `engine/` is never staged, nothing is forced, and a remote that looks like the engine repo is refused.
- **Phone branch** (`sync_mobile_branch`, default `mobile`): the same files without the `engine/` submodule and `.gitmodules`, because iOS git cannot do submodules.
- `calendar/*.ics` and `Today.md` stay git-ignored by default; `sync` force-adds them, since the phone calendar reads them.
- Migration: adds `sync: off`, `sync_mobile_branch: mobile`, `upcoming_days: 7` and `upcoming: Upcoming.md` to config.md and git-ignores `Upcoming.md`. Nothing is pushed until you set `sync: git`.
- Rules: `skill/rules/sync.md`. Limits: the phone pulls (short delay, only while Obsidian is open), obsidian-git on iOS is flaky on large repos, edit on the laptop.

## 8 - 2026-12-06 - The engine learns how you work, and coaches (only ever with your yes)
- **`learning.md`** is the single place that controls it: `learning: on|off|ask`, `coaching: on|off|ask`, a switch per signal and per coaching pattern,
  retention, `titles: off` (categories only, never block titles), `exclude_categories`. Both are OFF for existing vaults until you say yes
  (`scripts/lifeplan learn on`, `coach on`). It also explains in plain words what is collected, why, and what it can change.
- **The ledger** (`learning/ledger/YYYY-MM.md`, rebuilt from your daily notes, git-ignored): one readable line per finished/skipped/moved block and per day:
  planned vs actual, time of day, start drift, gap before, work done earlier that day, done/skipped, your own `felt=1-5` and `why=` tags,
  day load, `energy_rating`, `woke`, `slept`, longest run without a break. Delete any of it, any time (`learn forget`).
- **Insights** (`learning/insights.md`, `scripts/lifeplan learn`): chronic overrun per category with a suggested padding, why you overrun (time of day,
  weekday, length, back-to-back, after 4h of work, first block), the reasons you tag, when you get demanding work done best, skipped blocks by weekday,
  skipped breaks and long runs without one, late starts, overbooked weekdays, wake/bed drift vs the plan, energy after heavy days, when goal sessions
  actually get done, data-quality warnings, and trends. Each has its evidence and a confidence. Nothing changes until `learn accept ID`.
- **Approved insights feed planning** (`learning/choices.md`; delete a line to undo): per-category estimate padding, learned energy windows (and which
  categories count as demanding), a preferred time for goal sessions, a weekday goal sessions avoid. Padding is re-checked against what happened after
  you approved it (raise / lower / "working"). Anchors, sleep, meals and the hard invariants are untouched: only the planner's inputs change.
- **Overrun forecast**: `learn forecast` and Today.md's heads-up warn when history says a block will run over into the next thing.
- **Coaching** (`scripts/lifeplan coach`, weekly review, Today.md, check-in): gentle "what I'm noticing, and what you could do" for a task that keeps
  slipping (`deferred`), important things slipping more than easy ones (`avoid_hard`), a goal well under target two weeks running (`goal_drift`),
  an idle goal (`goal_idle`), an overdue or unreachable milestone (`milestone`), skipped rest (`rest`), planning far more than you finish
  (`overplanning`), something due soon that is on no day (`inbox_due`), plus "going well" wins. Capped (3 a week), each shown at most 3 times
  a week apart, then silent; `coach snooze|dismiss ID`, `coach pattern NAME off`, `coach off`. Coaching never changes anything.
- New block fields (optional): `felt=1-5`, `why=interrupted|underestimated|started-late|tired|scope-grew|waiting|other`. New day fields:
  `woke`, `slept`. `learn log --block T --why X --felt N` / `--energy N --woke HH:MM --slept HH:MM` writes them.
- The one daily check-in question can now also ask what got in the way of the biggest overrun, or what the first small step of a slipping task is.
- `update --improve` detector `learning`: offers (never enables) learning and coaching once you have two weeks of logged days.
- Migration: adds `learning.md` (everything off) and git-ignores the ledger; needs your yes before anything is recorded.

## 7 - 2026-12-06 - A calmer calendar and a Today overview
- **Colour lanes.** `scripts/lifeplan calendar` (and every applied change) now also writes `calendar/lifeplan-fixed|flexible|focus|rest|quiet.ics`.
  Add each as its own Full Calendar source with its own colour: fixed things calm, goal/deep-work time standing out, breaks and meals soft green,
  travel and optional things faint. `lifeplan.ics` (for phones) is unchanged.
- **No more collisions:** a container shows its children as the real events and itself as one all-day line; travel is one short quiet event;
  one icon per title; finished things are ticked.
- **`Today.md`** (`scripts/lifeplan today [--write]`, refreshed with the calendar; `dashboard: off` in config.md disables): now/next, what matters
  (first fixed thing, protected focus time, due soon), the shape of the day, free windows, morning/afternoon/evening timeline, heads-up.
- `calendar_icons: off` in config.md removes the icons.
- Migration: adds `.obsidian/snippets/lifeplan-calendar.css` (softer blocks, past fades, a clear now line), updates `.gitignore`; you switch the
  snippet on and swap to the five sources in Obsidian (needs your attention).

## 6 - 2026-12-06 - Nested blocks and improvement proposals
- **Blocks inside blocks.** Indent a line under a block (daily note) or under a fixed commitment (`commitments.md`) and it becomes a child:
  a `School` block holding classes, breaks and lunch. The parent is what is planned, travelled to and protected; moving it moves its children;
  each child has its own `status` (done/skipped). Breaks inside count as breaks for the recovery checks; children appear as calendar events.
- **`scripts/lifeplan update` now proposes improvements** (nothing is changed until you approve ids with `update --improve --apply`):
  - Detector `recurrence`: entries typed into several daily notes that one rule now expresses (weekly, nth weekday such as 1st and 3rd Sunday,
    every N weeks, alternate weeks, monthly) become a single `commitments.md` line.
  - Detector `container`: the same run of back-to-back blocks at one place on several days can become one block with children.
  - `update --improve` lists them any time; `--dismiss ID` hides one; approved changes are backed up and rolled back if the vault validates worse.
- Migration: none needed (existing notes stay valid).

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
