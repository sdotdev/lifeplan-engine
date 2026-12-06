# Rest and recovery (anti-burnout)

The plan must leave room to breathe. This file says how the engine checks for it and how it proposes fixes.
**Everything here warns or proposes. It never silently forces a change, never touches an anchor, and the person can
opt a day out** (`crunch: true`). It is deliberately light: a busy day is allowed, an exhausting pattern is flagged.

## What counts
- **Demanding** blocks: categories `class, study, work, meeting, goal, admin, deep, exam` (add more with `demanding_categories:` in the profile).
- **Restful** blocks: `rest, relax, break, leisure, social, walk, downtime, hobby` (add with `rest_categories:`).
- Meals, gym, travel and blocks with no category are neither: a meal or gym block of at least `break_minutes` counts as a break between demanding blocks; travel never does.

## Profile settings (all optional; sensible defaults)
```yaml
wellbeing: on                  # off disables every check below
max_continuous_minutes: 120    # longest stretch of demanding work without a break
break_minutes: 10              # a breather (or a free gap, after travel) of at least this resets the stretch
min_downtime_minutes: 90       # rest blocks + unscheduled gaps of 15+ min per day
evening_hard_stop: "21:00"     # demanding work after this is flagged (default: 2h before sleep)
heavy_day_minutes: 480         # more demanding work than this is a heavy day
max_week_minutes: 3000         # weekly demanding total
max_booked_percent: 85         # share of the waking day that may be booked (slack for overruns)
```

## Day checks (validator warnings, never errors)
`no-break` (a run of back-to-back demanding blocks longer than `max_continuous_minutes`, including a single long block),
`late-work` (demanding work after the hard stop), `heavy-day`, `overbooked`, `low-downtime`.
`crunch: true` in a day's frontmatter switches them off for a day the person chose to make busy; say it was noted, and be
glad to plan recovery afterwards.

## Week checks (`lifeplan.py wellbeing VAULT --week`, and the weekly review's Recovery section)
`no-light-day` (five or more working days and none at half load or less), `heavy-run` (three heavy days in a row), `heavy-week`,
`crunch-days` (more than two in a week), `low-energy` (a daily `energy_rating: 1-5` of 2 or lower on three or more days).
Ask for the energy rating in the one daily check-in sometimes ("how's your energy, 1-5?") and write it to the day's frontmatter.

## Proposing fixes (`lifeplan.py wellbeing VAULT --date D --apply`)
- Insert a **Breather** (`category=rest`, FLEXIBLE) inside each over-long run, as late as the limit allows, in a free gap if there is one,
  otherwise by sliding FLEXIBLE blocks later (the usual placement rules). Anchors never move. If the run is anchors back to back, say
  so honestly and suggest asking to shorten or move one; do not pretend.
- If downtime is short, add one **Downtime** block (30 to 90 minutes, the shortfall rounded up), preferring the evening.
- Always a proposal (it adds blocks): apply on a yes. Nothing is added on a `crunch` day or when `wellbeing: off`.

## With goals
Goal sessions leave a `break_minutes` breather after each, and a day that is already heavy gets no extra goal time (the shortfall is
reported instead). Rest is protected, not squeezed to hit a target.

## Not too much
Defaults are moderate (120 min stretches, not 90; 10 min breaks, not 15). The engine will not schedule rest across a full day
of anchors, never adds more than 90 minutes of downtime, and stays quiet when the person has deliberately switched it off.
