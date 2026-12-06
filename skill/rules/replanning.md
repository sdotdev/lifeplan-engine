# Replanning rules

Trigger: the user says something happened or changed ("meeting ran long", "I'm sick",
"need to call the bank", "dentist moved to 3"). Produce the new plan for the rest of
today (and later days if needed) plus a short **what moved and why**.

Everything is measured in minutes. "Now" is the current local time. Blocks that already
started, finished, or are `done`/`skipped`/`moved` are **frozen**; only future `planned`
blocks may change.

## 0. Understand
Map the message to one event: `extend` (a block ran/runs long), `add` (new item),
`cancel`, `free_time`, `sick`, or `unclear`.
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
