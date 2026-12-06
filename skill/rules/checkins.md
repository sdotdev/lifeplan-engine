# Check-ins, logging and weekly review

## One question a day, skippable
- Ask **at most one** question per day. Never two, never a follow-up. Silence or "skip" is a valid answer.
- Choose in this order: (1) the finished block yesterday that overran the most (>= 15 min):
  "'X' took N min longer than planned. Is that the new normal?" (2) a non-anchor block still `planned` from yesterday:
  "Did 'X' happen yesterday?" (3) "How did yesterday go?" if nothing else applies.
- With learning on the overrun question may add "what got in the way?" (interrupted / underestimated / started late / tired / other); with coaching on, after the overrun and before the generic questions, a task that keeps slipping may get "what is the smallest first step, or should it come off the list?" Still one question. If they answer a reason, record it as `why=` on that block. See `learning.md`.
- Store it in today's note under `## Check-in` as `- Q: ...` and an empty `- A: ` line. If a `- Q:` is
  already there, do not add another. `skip` or an empty answer closes it.
- Nudges only remind about an unanswered question after `checkin_time` and never in quiet hours.

## Log planned vs actual
- When the user says a block is done, set `status=done`. If it took a different time, set `actual=HH:MM-HH:MM`.
- When a block is skipped or moved, set that status. Never delete blocks.

## Stats
`scripts/stats.py VAULT --write` computes per category: samples, mean error (minutes), actual/planned ratio,
and a multiplier (ratio clamped to 0.5-2.0, **only after 3+ samples**). They are stored in `stats.md` frontmatter
(`estimate_multiplier`). Planning new items uses the multiplier for the item's category.

## Weekly review
`scripts/stats.py VAULT --weekly YYYY-MM-DD` (a Monday) writes `weekly/YYYY-Www.md` from the daily logs:
scorecard, planned vs actual by category, biggest overruns, re-plans, check-ins. Add one reflection line only if the user wants.
