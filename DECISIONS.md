# Decisions, assumptions and open questions (engine)

## Decisions
- **Python 3, standard library only.** Installed here: Python 3.13 and Node 22; Python chosen because `unittest`, `datetime` and `subprocess` cover everything. Works on 3.9+ in principle (not tested below 3.13).
- **Block syntax** is one pipe-separated line: `- 09:00-10:30 | Title | tier=... | travel_buffer=... | status=... | key=value`. Required fields from the spec are all present; extras (`location`, `category`, `with`, `actual`, `note`) are optional key=values. Titles must not contain ` | `.
- **Mini YAML parser** (scalars, inline lists, block lists, one level of nested maps, inline comments) instead of a dependency. Keep frontmatter to that subset.
- **Overruns are recorded in `actual`, planned times never change.** This is how an anchor can "run long" without being "moved": the anchors-unmoved check compares planned times; overlap checks use effective (actual) times.
- **Previous versions** live in `<vault>/.lifeplan/history/DATE.NNN.md`, written before every applied re-plan. The validator compares anchors with the newest one (or `--previous`). Obsidian hides dot-folders.
- **Dropped / deferred blocks are never deleted**: `status=skipped` (dropped, or back to inbox) or `status=moved` (went to another day), with a `note`.
- **Sleep model**: `wake` and `sleep` define the waking window; any active block outside it is an error. Sleep length must be at least `min_sleep_hours`. Sleep is not written as a block.
- **Travel model**: symmetric pair times `A~B` in the profile, `default_travel_minutes` otherwise. The first located block of the day is measured from `home_location` at `wake`. Return travel at day end is not enforced.
- **Auto-apply boundary** (rules and code identical): reversible (nothing cut, deferred, or parked), no shift > 30 min, no anchor touched, nothing with `with=`. Facts such as an overrun or an external cancellation do not count as touching an anchor.
- **New-item placement** minimises disturbance (failed re-placements, then total shift, then earliest) instead of "earliest slot", because earliest-slot displaced meals by hours in testing. A requested time takes the nearest feasible slot.
- **Items with a later due date** that would disturb today go to the first free slot on a later day (after `wake + morning_buffer_minutes`) instead of triggering options.
- **Sick day**: meals stay, gym and droppables are skipped, flexible work is deferred, anchors are listed for the user. Always needs approval.
- **Can't-fit options**: exactly two, recommended first, chosen from: defer to a later day, do a partial block, cut the latest flexible block(s), keep in inbox. Anchor-vs-anchor collisions: wrap up on time (recommended) or skip the later anchor.
- **Estimate multiplier** needs 3+ samples, is clamped to 0.5-2.0, and applies to new items unless `exact` is set.
- **ICS** uses floating local times (no timezone) so the phone shows them at the same wall-clock time. Travel is exported as a separate transparent event.
- **Nudges** are stateless: they print what is due in a window. De-duplication is the notifier's job (documented in the README).
- **Leak-check** flags real-looking emails (allow-list: example.com/org/net, anthropic noreply, GitHub noreply), phone numbers, street addresses, and literal values from a private `profile.md` (`--profile`). It skips `leakcheck.py` and `test_leakcheck.py`, which necessarily contain the patterns. Heuristic, not a guarantee. The profile denylist is the strong check.
- **Pre-commit hook** is in `hooks/`; install with `scripts/install-hooks.sh` (sets `core.hooksPath`, which is local config and so is not versioned).
- **Remotes**: both repos were handed over with GitHub remotes already attached. Nothing was pushed.
- **No git history rewrite** of the attached initial commits; work is committed on the branch the environment created.

## Recurrence model (commitments.md)
Triggered by a real failure: a vault could not say "training on the 1st and 3rd Sundays, otherwise church" and the assistant had to type Sunday items into each daily note by hand.
- **Same line format, backward compatible.** `- Mon,Wed 09:00-10:30 | Title | ...` still works unchanged; new behaviour is extra `key=value` fields. All keys on a line are ANDed. No YAML anchors, no database.
- **Selectors**: `nth` (incl. -1 = last), ISO-week `weeks=even|odd`, `every=Nd|Nw` + required `anchor`, `monthday` (incl. `last`), `on` dates/ranges, `from`/`until`, `except`. Day ranges (`Mon-Fri`, wrapping `Fri-Mon`).
- **`unless=Title`** instead of priorities or explicit "replaces" lists: a commitment is dropped on days when the named one applies. Chains work; loops and unknown titles are lint errors. Chosen because it reads like the sentence a person says and needs no ordering.
- **`off` lines** for closed periods (optionally targeted with `applies=`), so a holiday is one line, not an `except` on every commitment.
- **Several windows** for one commitment generate one block per window (same title, different start).
- **`travel=N` means N minutes each way** between home and the location; it is merged into the vault's travel table (explicit `profile.md` pairs win). A generated anchor with no explicit `travel_buffer` gets one from the previous located block, so the validator's travel rule cannot fail on omission.
- **Habits** (`any` + `duration` + `window`) are generated as FLEXIBLE blocks into free time. Weekly quotas ("3x a week, any day") are not modelled; use preferred days.
- **Lint** (`validate.py --commitments`) generates 400 days and reports syntax errors, unknown keys (typos like `frm=`), `unless` problems, rules that never apply, overlaps (with dates and an `unless` hint), travel gaps and out-of-hours blocks, each with example dates. Habits that find no slot are warnings.
- **Unknown keys are errors**, not ignored, so a typo cannot silently drop a rule.
- **Not modelled (yet)**: timezones/DST (out of scope), "Nth weekday from the end other than last", weekly quotas, public-holiday calendars (use `off` lines), per-occurrence overrides other than `except` + a one-off `on=` line.
- **Safety net in the rules**: the skill is told never to work around a missing recurrence feature by hand-copying items into daily notes.

## Goals and week planning (researched, then built)
The ask: manage big goals (a business) as first-class things with deliberate weekly time **around** fixed commitments, not just filling gaps. This
moves "whole-week planning" from out of scope into scope (the one-day-at-a-time replanner stays; the week planner sits on top of it).

**Researched** (public pages only; no code or text copied): Reclaim.ai's help on [Habits vs Tasks vs Focus Time](https://help.reclaim.ai/en/articles/11325700-habits-vs-tasks-vs-focus-time-when-to-use-each-in-reclaim)
and [Focus Time](https://help.reclaim.ai/en/articles/6332766-how-to-use-reclaim-habits-to-create-focus-time); Motion/Sunsama comparisons ([Reclaim vs Motion](https://reclaim.ai/blog/motion-vs-reclaim),
[Sunsama vs Reclaim](https://reclaim.ai/blog/sunsama-vs-reclaim)); the 12 Week Year weekly execution routine and scorecard ([overview](https://monday.com/blog/12-week-year-time-management-system));
the GTD weekly review ([Todoist summary](https://todoist.com/productivity-methods/weekly-review)). I know OKRs, PARA and "ideal week" templates from general knowledge and did not fetch sources for them.

**Adopted**
- **A weekly target per goal that the scheduler defends** (Reclaim "proactive" Focus: a weekly goal, min/max session, ideal hours per day). Here: `weekly`, `min_session`, `max_session`, `per_day`.
  Chosen over "reactive" (only reserve when at risk) because the user wants the time protected up front.
- **Ideal-week constraints as data**, not a template you must keep copying: `days` and `window` say when a goal may happen; `energy` prefers the high-energy window.
- **Habits vs tasks vs focus** distinction: our inbox (deadline tasks) and habits (commitments) already exist; goals are the third kind, "general protection of deep work toward an outcome".
- **Scorecard and weekly review** (12 Week Year, GTD): done vs target per goal is in the weekly review; the weekly planning routine is a ritual (`rules/routines.md`).
- **Milestones with an hours estimate** to answer "is the date realistic?": hours needed per week to hit the due date versus the weekly target, flagged AT RISK. This is the long-term view without a goal cascade.
- **Shortfall rolls forward, capped** (`catchup`, default half of `weekly`): a missed week raises the next one a little, never into an impossible week. A week with no notes carries nothing.
- **Away days scale the target** (all-day `mode=away` days do not count), so a holiday does not create a phantom shortfall.

**Not adopted (and why)**
- Motion-style continuous auto-rescheduling of everything: against ask-before-big-changes. The week plan is **always a proposal**; applying needs a yes.
- Reclaim's "move a block and it locks": our blocks are already frozen once started/done, and anchors never move. Goal blocks are FLEXIBLE (they slide, are never dropped).
- 12-week cycles/OKR trees/PARA folders: a different product; `from`/`until` and milestones cover the need without a hierarchy.
- Auto-raising targets from history: surfaced in the report and weekly review, changed only by the person.

**Design choices**
- `goals.md` uses the same one-line `key=value` style as commitments, with indented milestones; unknown fields and bare numbers (`weekly=10`) are errors, because a silently ignored target is the worst failure here.
- Goal sessions are ordinary blocks (`category=goal | goal=<Title>`), so the validator, replanner, travel rules, ICS and stats all apply unchanged; the invariants are untouched.
- Session placement: goals by priority; each session goes to the allowed day with the least goal time so far (spreads work), earliest feasible slot in the window; only the last session may be shorter than `min_session` (floor 30 min).
- Capacity honesty: if the target cannot fit, the plan says how short it is and offers lowering the target, widening days/window, or freeing time.

## Obsidian calendar (Full Calendar Remastered)
Researched the plugin's [docs](https://obsidian-full-calendar-remastered.github.io/plugin-full-calendar/): its **Full Note** source wants one note per event with `title/date/startTime/endTime/allDay` frontmatter,
its **Daily Note** source wants checklist lines under a heading (`- 09:00 - 10:30 Title` or inline `[startTime:: ]` fields), and it can read a **local ICS file by vault-relative path**, read-only.
Our daily note is one file with many pipe-separated block lines, which neither note-based source can read without rewriting our format (and a rewrite would break the validator's single parsed syntax).
**Chosen: the local ICS source.** The engine writes `calendar/lifeplan.ics` into the vault (config `calendar_ics`) and refreshes it after every applied change (`replan`, `schedule`, `week`) and on `lifeplan.py calendar`.
It carries timed blocks, travel events, goal sessions (with `goal=` in the description) and all-day entries, so Obsidian shows exactly what the phone calendar shows. Read-only inside Obsidian by design: edits go through the planner.
I did not hand-write the plugin's `data.json` because its schema is not documented; the vault README gives the two-step setup instead.

## Return travel, locations and the "does everything work" upgrade
Prompted by a real miss: the engine checked the trip *out* to a commitment but not the trip *home*, so a 20 minute
drive back from training was never accounted for. Decisions:
- **No `location` means at home** (`home_location`); `location=any` means portable (happens wherever you are, no travel); items the
  planner creates default to `any`. Before, blocks without a location silently inherited the previous place, which hid trips.
- **Both directions are enforced.** The validator now fails on a missing/too-short trip out *and* on `return-home` (the trip to
  `home_location` must fit before bedtime after the last away block). The planner reserves that room when placing anything
  (`occupancy` has a virtual "at home from bedtime" entry) and when sliding blocks, and keeps it through replans.
- **`return_buffer`** (extra time before leaving a place: parking, changing) and **`buffer_after`** (free time kept after a block) are
  per-block fields; both are honoured by the validator and the planner. A commitment's own `travel_buffer` stays a floor.
- **Variable travel**: a pair may be `25/40` (off-peak/peak) with `peak_hours` in the profile; the time at departure decides.
- **Travel never overlaps other blocks**; anchors keep (or grow) their `travel_buffer` when the block before them changes. Their time,
  tier and location are never touched.
- **Priorities** (1-5, default 3) decide which droppable is cut first and what the inbox scheduler places first; **energy** (`high`/`low`)
  is a tie-breaker between equally disruptive slots; **`after=`** orders blocks/items; **duration ranges** `45-90` take the longest that fits;
  **`prep=`** adds a prep block; **`pause`** records the done part and reschedules the rest; **`lifeplan.py schedule`** places the inbox against
  deadlines and splits big items into chunks (`min_chunk`), flagging anything **at risk**.
- **Day-level overrides** in a daily note's frontmatter: `wake`, `sleep`, `blocked`. Blocks can run past midnight (`22:00-25:00`) and then occupy
  the next day's small hours; `sleep: "24:30"` allows a bedtime after midnight. All-day/multi-day events live in `## All day` and in the `.ics`.
- **Hardening**: profile, inbox, config and daily-note fields are linted with sentences that say what to fix (`validate.py` runs it).
- The fuzzer found real bugs, now fixed and pinned: an overrun running into an anchor or past bedtime (now recorded only up to it), a retroactive
  overrun swallowing blocks that were due earlier (they become `skipped`), droppables overlapping each other, extending a block that had not
  started (now simply longer), stale travel buffers on anchors.

## Guardrails for letting an AI change the engine
`AGENTS.md` is the procedure (failing test first, rules and code together, full suite, no personal data, bump the vault pin, record here). The
hard invariants (anchors never move, sleep preserved, no overlap/travel, ask before big changes, frozen blocks frozen) are written in
`skill/rules/replanning.md` and guarded by a tripwire: `guardrails.lock` holds hashes of that text, of the validator checks marked `PROTECTED`
and of `AUTO_MAX_SHIFT`; a test fails if they change. `tests/unit/test_invariants.py` also fuzzes random events (seeded) and asserts every result
satisfies the validator and the auto-apply boundary. Changing a protected piece needs the human's explicit yes, then `guardrails.py --accept` and a
note here. Honest limit: this stops accidental weakening and makes deliberate weakening visible; it cannot stop a person from approving a bad change.

## Out of scope (by design) and what to do instead
- **Timezones / DST**: all times are local wall-clock. A `tz=` key is refused with an explanation. For a trip, add an all-day `mode=away` entry and write that
  day's times where you will be. A real timezone model would touch every comparison and is not worth it for a personal planner.
- **Other people's calendars / availability** (no sync, no free-busy): `with=` only controls the ask-before-changing boundary.
- **Travel from live traffic**: travel times are static numbers (optionally off-peak/peak), not looked up.
- **Global whole-week optimisation**: the week planner reserves goal time greedily by priority and does not re-shuffle fixed work or search for the mathematically best week.
- **Recurring tasks with completion-based schedules** ("every 2 weeks after I last did it"): use `every=2w` with an anchor date and re-anchor by hand.
- **Events longer than 24 hours as a timed block**: use an all-day entry.
- **Natural-language parsing**: the LLM's job; `interpret()` is only a regex fallback.

## Borrowed from other projects (reviewed from public pages and READMEs; no code copied)
Reviewed: a closed-loop Obsidian planner write-up (scheduled Claude run + "DayWatch" file watcher), `obsidian-claude-pkm`, `work-buddy`.
Not reviewed in depth: the "Daily Planner" skill, Iantha, and the paid planners (Motion, Reclaim, Morgen), which are not open source or were only seen in summaries.

**Taken**
- **A real watcher** (`scripts/watch.py`, from the DayWatch idea): re-reads the vault each tick so edits take effect at once, fires "leave by / starting soon", and tells you what you should be doing if started mid-block. Plus what the write-up did not describe: persistent once-only state, quiet hours, and pluggable notifiers (stdout, desktop, command). This closes the gap of the notifier being only documented. Stdlib polling, no dependencies, no tray UI.
- **Evening shutdown with carry-over** (from the pkm daily routines): new `rollover` event. Unfinished flexible blocks are proposed for the next days, droppables skipped, meals and anchors untouched; always needs approval.
- **Morning / midday / shutdown routines** as plain markdown in `skill/rules/routines.md`, tied to the existing rules instead of a separate command set.
- **One focus per week** (pkm's "ONE Big Thing", reduced): a line in the weekly review; the morning routine protects a block for it. Markdown only.
- **"Often skipped" in the weekly review** (the write-up's "move the block you keep skipping"): titles skipped or moved 2+ times are listed with a reschedule-or-drop prompt. Surfaced, never auto-changed.
- **Approval gate** (work-buddy): already how we work, so only reinforced: shutdown carry-over and sick day require a one-word OK.

**Deliberately left out**
- Goal cascade (3-year to daily), monthly reviews, agent teams, and the "productivity coach" style (pkm): a different product; would bloat the portable core.
- SQLite stores, MCP gateway, dashboard, tray icon, PWA, Telegram approvals (work-buddy): breaks "vault is the source of truth, no database".
- Google Calendar sync and a bundled Cowork schedule (write-up): needs credentials and accounts; the `.ics` export and a documented scheduled "plan my day" run cover it.
- Git auto-commit on every write (pkm): `.lifeplan/history/` already keeps previous versions; auto-committing a private vault is the user's call.
- Auto-rescheduling skipped blocks: against "never a big decision without approval".
- Copying any code or text: only ideas, to keep the MIT licence clean (work-buddy is GPL-3.0).

## What was verified by what
See `tests/REPORT.md`. Short version: all rules are verified through the code reference implementation. **No LLM was run**: the `claude` CLI in the build container was not signed in. `tests/run_scenarios_llm.py` is written for that but has never been executed, so treat it as untested.

## Known limitations
- The replanner works on one day at a time plus spill to later days; it does not re-optimise a whole week.
- Droppables are cut lowest-priority first, then latest first (priority is 1-5, default 3).
- A block with no `location` is at home; use `location=any` for portable tasks (see the return-travel section).
- `interpret()` is a handful of regexes; real language understanding is the LLM's job.
- Past-midnight blocks work (`22:00-25:00`); a block cannot be longer than 24 hours.
- Recurrence is rich (see above) but is not completion-based; timezones are out of scope (see above).

## Open questions for you
1. Should meals ever be auto-dropped on an overload day, or stay protected as now?
2. Is 30 minutes the right auto-apply limit, and should it differ by tier?
3. Is priority 1-5 (default 3) the right granularity for droppables and the inbox?
4. Should unanswered check-ins carry over to the next day, or expire?
5. Which messaging agent will you wire the notifier to? That decides whether the nudge output format needs changing.
