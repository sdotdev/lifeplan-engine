# Replanning rules

Trigger: the user says something happened or changed ("meeting ran long", "I'm sick",
"need to call the bank", "dentist moved to 3"). Produce the new plan for the rest of
today (and later days if needed) plus a short **what moved and why**.

Everything is measured in minutes. "Now" is the current local time. Blocks that already
started, finished, or are `done`/`skipped`/`moved` are **frozen**; only future `planned`
blocks may change.

## Hard invariants (never relax these)
<!-- HARD-INVARIANTS:BEGIN -->
1. **Anchors never move.** Their times, tier and location are changed only by the person, never by a re-plan.
2. **Sleep is preserved.** Nothing is scheduled before `wake` or after `sleep`, and no override trades sleep for work.
3. **Nothing overlaps**, and every change of place leaves enough travel time, including the trip home before bed.
4. **Ask before big changes.** Auto-apply only when reversible, no shift over 30 minutes, no anchor touched and no other people involved; cutting, deferring, sending to the inbox, sick days and anything with other people are proposals that wait for a yes.
5. **Frozen blocks stay frozen.** Anything started, `done`, `skipped` or `moved` is never rewritten.
<!-- HARD-INVARIANTS:END -->
A change to this section, to the validator checks marked `PROTECTED`, or to `AUTO_MAX_SHIFT` needs the person's
explicit approval (see `AGENTS.md`).

## 0. Understand
Map the message to one event: `extend` (a block ran/runs long), `add` (new item),
`cancel`, `free_time`, `sick`, `pause` (stopped part-way: record what was done, reschedule the rest), or `unclear`.
**Vague input** ("something came up", "things changed"): change nothing, ask exactly one short
question ("What changed: did something run long, get cancelled, or is something new?"). Never guess a big change.
If the user names a block you cannot find, ask which one.

## 1. Facts first
Record reality without moving anything: an overrun sets `actual=` on that block (planned
start/end stay); a cancellation sets `status=skipped` with `note=cancelled`. Recording a
fact is not "touching an anchor".

## 2. Placement order (always this order)
1. **Never touch ANCHORs.** Not their times, tier, or location.
2. **Place the new item first.** Among all slots that fit, pick the one that disturbs the day
   least: fewest blocks that cannot be re-placed, then smallest total shift, then earliest.
   If the user gave a time, take the nearest feasible slot to it. Use the learned estimate
   multiplier from `stats.md` for the item's category (round up to 5 min) unless the user said "exactly".
   An item with a later due date that would disturb today is scheduled on a later day instead
   (earliest slot after `wake + morning_buffer_minutes`, never after the due time).
3. **Shift FLEXIBLE blocks** later (never earlier) into the first slot that fits, in their original order.
4. **Drop DROPPABLE blocks** only if that is the only way everything else fits - latest first.
   A droppable that merely collides is moved if it can be; otherwise it is cut (`status=skipped`, `note=dropped to make room`).
5. **Always preserve sleep**: nothing after `sleep` or before `wake`. Never trade sleep for work.
6. **Always add travel time** between blocks at different locations (profile `travel_minutes`;
   `default_travel_minutes` if unlisted) and set `travel_buffer` on the block that follows.
7. Frozen blocks (started, done) are never moved.
8. **Within a tier, priority decides** (1 most important, default 3): lower-priority DROPPABLEs are cut first (then latest first).
   An `energy=high` item prefers the person's high-energy window when two slots disturb the day equally.
   `after=<title>` blocks and items never start before that block ends. A duration range (`45-90`) takes the
   longest that fits and never less than the low end.
9. **Travel is both ways.** Place things so that the trip to the next block *and* the trip home before bed fit.
   `return_buffer` and `buffer_after` count as time that is not free.
10. **An overrun cannot eat what cannot move.** A FLEXIBLE block that overruns is recorded only up to the next anchor and
    never past bedtime (say so); blocks that were due to have started and are swallowed by an overrun are `skipped`.
    Extending a block that has not started just makes it longer.

## 3. Auto-apply vs ask
Apply immediately and tell the user only if **ALL** are true:
- reversible: nothing is cut, deferred to another day, or sent to the inbox (the old version is also saved in `.lifeplan/history/`);
- no block shifted by more than **30 minutes**;
- no anchor touched (times, tier, location; or skipped by you);
- nothing involving other people (a moved or new block with `with=`).

Otherwise **propose and wait for a one-word approval** ("ok"). Say exactly why approval is
needed. A proposal is written to the note only after approval.
Always ask for: sick days, cutting any block, deferring to another day, shifts over 30 min,
rescheduling anything that involves other people, skipping an anchor.

## 3b. Hard deadlines on blocks (`due=`)
A block's day is the soft plan; `due=YYYY-MM-DD[ HH:MM]` on the block is the hard limit. "Do it today, but it must be done by Friday" is
`- 10:00-11:00 | Renew passport | due=<Friday>` on today's note. Reschedule it freely (rollover, carry-over, "something came up") but only to a day
up to and including `due` (before the due time on that day). If nothing fits before it, do NOT place it later: send it to the inbox as AT RISK,
say so plainly, and offer to make room, split it, or let it slip (the user's call). On its last day it cannot be moved on:
`validate` warns `deadline-today`; a planned block after its deadline is `deadline`. Never invent a `due` the user did not give.

## 4. If it can't fit
Triggers: a block or new item has no slot before bedtime (or before its due time), or an overrun
collides with another anchor. Never squeeze sleep; never move an anchor. Say plainly what has to
give and offer **exactly 2 options, recommended first**, each as a complete valid plan:
- *Defer to a later day* (nothing lost; recommended when a slot exists before any due time)
- *Do a partial block now* and park the rest in the inbox (for deadline work with no room)
- *Make room by cutting* the latest flexible block(s) to the inbox
- *Keep it in the inbox* and leave today untouched
- For an anchor-vs-anchor collision: *Wrap up on time* (nothing changes; recommended) or *Skip the later anchor*
  (the user must tell the people involved).
Reply "1" or "2" applies that option. Not answering changes nothing.

## 5. Sick day
Approval required. Anchors stay put but are listed as "tell the people involved or tell me to skip it".
Meals stay. Gym and DROPPABLE blocks are skipped. Other FLEXIBLE blocks are deferred to the next days
with room (or the inbox). Offer rest, not a pep talk.

## 5a0. Recovery
Breather and Downtime blocks are FLEXIBLE (never DROPPABLE): re-plans slide them, they are not cut automatically to make
room, and cutting one by choice needs the same approval as any cut. See `wellbeing.md`.

## 5a. Goal blocks
Blocks with `goal=` (category `goal`) are defended time: FLEXIBLE, never cut as droppables, slid later before other flexible work of
equal or lower priority is disturbed, and carried over at shutdown. Missing goal time is a shortfall that rolls forward (`goals.md`
rules), not something to silently drop.

## 5b. Pause
`pause` (stopped part-way, or interrupted): mark the running block `done` with `actual` ending now, and schedule the
remainder as a new item "<Title> (rest)" by the normal placement order.

## 5d. Reset (a slip is not a failure)
`reset` ("I'm behind", "reset the rest of today", "start over"): a planned, non-anchor block that was due before now and never started or logged
has slipped. Meals, breaks and rest are ignored. Each slipped block is put back into the rest of today from now by the normal placement order
(blocks with `must=yes` first). If the full length no longer fits, `min=N` is used. Originals become `skipped` with the note "slipped; re-planned from now".
The first reply says what the rest of today looks like now, never a list of what was missed. Cuts, shifts over 30 minutes and anchors follow section 3 unchanged.
If nothing slipped, change nothing and say so.

## 5c. Scheduling the inbox against deadlines
`lifeplan.py schedule` places open inbox items earliest-due first (then priority), each whole on the first day it fits,
or split into chunks of at least `min_chunk` over several days when no single day has room. `after=` items wait for their
predecessor. What cannot fit before its `due` stays in the inbox and is reported as **at risk**. Always a proposal.

## 6. Free time / cancellations
Fill the gap from `inbox.md` (soonest `due` first, then shortest), respecting travel. If nothing fits, leave the
gap: "take the break".

## 7. After applying
1. Write the new blocks (sorted by start), save the previous version to `.lifeplan/history/`.
2. Append the "what moved and why" lines to `## Changes`.
3. Mark used inbox items `[x]`; append parked items to the inbox.
4. Run the validator. If it fails, fix the plan, not the validator.
5. Reply with at most 5 lines: what moved, why, and the one-word ask if approval is needed.

## Reference implementation
`scripts/lp/planner.py` implements sections 1-6. `tests/scenarios/` pins the behaviour.
