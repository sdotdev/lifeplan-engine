---
type: learning
learning: ask          # on | off | ask.  ask = off until you say yes. Nothing is recorded or applied unless this is `on`.
coaching: ask          # on | off | ask.  Gentle observations about patterns that work against you (see `scripts/lifeplan coach`).
titles: off            # on = also record block titles in the ledger. Default: only the category, never the title.
retention_days: 180    # ledger lines older than this are deleted automatically (0 = keep forever)
window_days: 84        # patterns only look at the most recent N days
min_samples: 5         # a pattern needs at least this many observations before I mention it
proposals_per_week: 2  # at most this many learned proposals are brought up per week
coach_per_week: 3      # at most this many coaching observations per week (each shown at most 3 times, 7+ days apart)
exclude_categories: [] # categories never recorded at all, e.g. [therapy, health]
# Switch any signal off: it stops being recorded and nothing depending on it is learned.
signals:
  durations: on
  timing: on
  outcomes: on
  energy: on
  reasons: on
  rhythm: on
  breaks: on
  goals: on
  load: on
# Which patterns coaching may mention.
coach:
  deferred: on
  avoid_hard: on
  goal_drift: on
  goal_idle: on
  milestone: on
  rest: on
  overplanning: on
  inbox_due: on
---

# Learning and coaching: what I collect, why, and how to stop it

This is the one place that controls it. Everything is plain text in your vault. Nothing leaves it.

**What I record** (only with `learning: on`, only the signals switched on above): for each finished, skipped or moved block, its
*category* (not its title), planned vs actual minutes, time of day, how late it started, whether it was done, and, if you add them, your own
`felt=1-5` and `why=` tags; for each day, how full it was and, if you add them, `energy_rating`, `woke`, `slept`. It lives in
`learning/ledger/YYYY-MM.md`, one readable line each. Run `scripts/lifeplan learn explain` for the live version of this list.

**What I never record:** block titles (unless `titles: on`), the `note=` text, who you are with, places, anything in your profile,
commitments, goals or inbox, your check-in answers, the prose of your notes. There is no app, screen, keyboard, location or sensor tracking:
I only read the notes you already keep.

**Why:** so plans match how you really work: estimates that fit reality, hard things when you are at your best, a warning before something
probably runs over, and, with coaching, a friendly heads-up when a task keeps slipping or a goal keeps falling short.

**What it can change:** nothing, until you say yes to one specific proposal (`learn accept ID`). Even then it only adjusts estimates and
preferred time windows. It never moves anchors, meals or sleep, never cuts or defers anything, and never decides for you. Every approved change is a
line in `learning/choices.md`; delete the line and it is undone. Coaching never changes anything at all: it only tells you what it sees and what you could do.

**Off switches:** `learning: off` / `coaching: off` above (or `scripts/lifeplan learn off`, `coach off`), any single signal or coaching
pattern, `scripts/lifeplan learn forget --signal NAME|--before DATE|--all --yes`, or just delete `learning/`.
