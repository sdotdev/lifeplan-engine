# Learning and coaching: how the engine learns about the person (and how you, the agent, handle it)

The engine can learn how the person works and can coach them when a pattern works against them. It is **opt-in, transparent, and
proposal-only**. Code: `scripts/lp/learning.py`, `scripts/lp/coach.py`. Controls: `learning.md` in the vault (the one place).

## Consent (read first)
- `learning.md` has `learning: on|off|ask` and `coaching: on|off|ask`. **`ask` and `off` mean: record nothing, analyse nothing, apply nothing.**
  Missing file = off. Never switch either on yourself. Offer it once (onboarding, or the `update` report), explain it in two sentences, and
  wait for a yes; then run `scripts/lifeplan learn on` / `coach on`. A yes to one is not a yes to the other.
- Per-signal switches (`signals:`) and per-pattern switches (`coach:`) exist; honour a request like "stop tracking my energy" with
  `scripts/lifeplan learn signal energy off` (and offer `learn forget --signal energy --yes`; run it only after they say yes).
- "What do you know about me?" -> `scripts/lifeplan learn explain`, then point at `learning/ledger/` and `learning/insights.md`: it is all plain text.
  "Forget it" -> `learn forget --all --yes` (confirm first: it deletes the whole `learning/` folder).
- Never record or repeat anything outside the vault. Never copy ledger lines, insights or coaching text into the engine, tests or scenarios
  (the leak-check refuses ledger/insights/choices files in the engine).

## What is recorded (only with learning on, only the signals left on)
Categories (never titles unless `titles: on`), planned vs actual minutes, time of day, start drift, gap before, work done earlier that day,
done/skipped/moved, the person's own `felt=1-5` and `why=` tags, day load, `energy_rating`, `woke`, `slept`, longest run without a break.
Never: titles, `note=`, `with=`, places, profile/commitments/goals/inbox text, check-in answers, note prose.
Run `scripts/lifeplan learn` to rebuild the ledger and list patterns; it also writes `learning/insights.md`.

## Insights are proposals
- Each insight has an id, its evidence (n and date range) and a confidence. Patterns need `min_samples` (default 5) observations over the last
  `window_days`; a data-quality insight says when too few finished blocks carry an `actual`.
- Bring up **at most `proposals_per_week` (2)** and never one that was dismissed. Say it plainly and give the one-word choice:
  "Study blocks usually run about 40% over (11 blocks). Plan new study items 1.4x longer? (yes / no)". Then
  `learn accept ID` or `learn dismiss ID`. A non-answer is a no, not a yes.
- Accepting writes one line to `learning/choices.md`. It changes only planner **inputs**: per-category padding, the learned high/low energy window
  (and which categories count as demanding), a preferred time for goal sessions, a weekday goal sessions avoid. It never moves anchors, meals or
  sleep, never cuts or defers anything, never loosens an invariant, and does not make big changes without asking. Padding applies to new items
  only (not `exact`), never to blocks already placed. Tell the person how to undo: delete the line (or `learn revoke ID`).
- Approved paddings are reviewed against what happened after approval (`review:` / `working:` insights): propose raising or lowering, or say it is working.
- Insights that need the person's own hands (changing `wake`/`sleep`/`heavy_day_minutes` in profile.md, moving a habit) are advice: never edit profile.md for them.
- `scripts/lifeplan learn forecast` (and Today.md's heads-up) says when history predicts a block will run into the next thing. It only warns.

## Helping the data be true (without nagging)
- When the person says a block took a different time, set `actual=`. If they volunteer a reason or how it felt, add `why=` / `felt=`
  (`learn log --block "Title" --why interrupted --felt 2`; or `--energy 4 --woke 07:40 --slept 23:30` for the day). Never ask for these on their own.
- The daily check-in is still one skippable question. With learning on it may add "what got in the way?" to the overrun question; with coaching on
  it may ask about a slipping task's first small step. Never two questions.

## Coaching (separate switch)
Patterns: `deferred` (same task slipped on 3+ different days and not done since), `avoid_hard` (priority 1-2 slips far more than 4-5),
`goal_drift` (under half the weekly target two weeks running), `goal_idle`, `milestone` (overdue or unreachable), `rest` (downtime/breaks/evening stop
missed most of the last 7 days, or no light day two weeks), `overplanning` (finishing under half of what is planned), `inbox_due` (due within 3 days
and on no day). Also wins ("you finally did X", "goal hit its target").
- The wording is an observation plus options ("You could: (a) ... (b) ..."), never an order and never about the person's character.
  Relay it in that spirit; do not add pressure, streak talk or scores.
- Anti-nag rules are in the code and you must not work around them: at most `coach_per_week` (3) a week, each nudge shown at most 3 times at least 7 days
  apart (gentle -> concrete -> a clear decision -> silence), `coach snooze ID [days]`, `coach dismiss ID`, `coach pattern NAME off`, `coach off`.
  If the person says "not now" or "stop", do it with one of those commands and drop the subject.
- Coaching never changes a plan. When the person picks an option ("(a) first step"), do it through the normal rules (a small block, a fixed slot you
  propose, a proposal to drop it). Dropping or deferring things is still a big change and still needs their yes.
- Surfaces: the weekly review ("What I'm noticing", "Going well"), one calm line in Today.md, the single daily check-in question, `scripts/lifeplan coach`.

## Why these guardrails
See DECISIONS.md ("The learning and coaching layer"): data minimisation, estimates from the outside view, honest statistics, no scores (Goodhart),
rate-limited and balanced nudges, and the hard invariants being untouched.
