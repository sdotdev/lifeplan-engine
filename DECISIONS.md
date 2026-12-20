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

## Rest and recovery (researched, then built)
The ask: protect breaks and downtime so a full plan does not become burnout, but not so much that it nags or blocks a deliberately busy day.

**Researched** (public pages; read for findings, not copied): Microsoft's [brain research on back-to-back meetings](https://www.microsoft.com/en-us/worklab/work-trend-index/brain-research)
(small EEG study, 14 people: 10-minute breaks between meetings kept stress from building up and kept engagement higher; a small sample, so I used it as a reason for a *default*, not a law) and its
[better-breaks guidance](https://www.microsoft.com/en-us/worklab/techniques-for-better-breaks); a study on [boundaryless working hours and recovery](https://pmc.ncbi.nlm.nih.gov/articles/PMC8383256)
(psychological detachment is the mechanism; high-quality leisure did not offset lost recovery time, which is why a downtime floor and an evening stop exist and why overtime-like pattern warnings matter).
That article is about working-hours boundaries, **not** micro-breaks, and I did not find a source in this pass for a specific number of minutes. The ~90-minute ultradian cycle, Pomodoro-style short breaks and
"microbreaks" are from general knowledge; I did not fetch sources for them, so the numbers below are defaults chosen to be moderate and configurable, not scientifically derived.

**Adopted**
- **Breather between demanding blocks** (`break_minutes` 10) and a **cap on continuous demanding work** (`max_continuous_minutes` 120; 90 is the folk-science ideal but a stricter default would nag).
  A free gap after travel, or a meal/gym block, counts; travel does not.
- **Daily downtime floor** (`min_downtime_minutes` 90: rest blocks plus unscheduled gaps) and an **evening hard stop** (default 2h before sleep): detachment from work needs time that is actually free.
- **Heavy-day, overbooked (default 85% booked) and week checks**: no lighter day, three heavy days in a row, weekly total, many crunch days, and a **daily energy rating** (1-5) as the early-warning signal. The overbooked check doubles as the planning-fallacy buffer: slack for things that run over.
- **Goal planning respects it**: goal sessions leave a breather after each and skip an already heavy day (the shortfall is reported rather than hidden).
- **Opt-out per day** (`crunch: true`) and globally (`wellbeing: off`): a busy day is the person's call. After a crunch day the weekly review still flags a pattern.

**Principles kept**: warnings (never validator errors), proposals only (they add blocks, so they ask first), anchors never moved (back-to-back anchors get an honest note, not a pretend fix), bounded (downtime proposals 30-90 min, never on a crunch day).
**Not adopted**: forced breaks, auto-inserting rest into every gap, step/hydration/posture reminders (a different product), scoring "burnout risk" with a made-up formula, mood journaling beyond a 1-5 rating.

## Gap analysis: what a serious life planner has that this lacked
Candidates, with the call I made (sources: the Reclaim/Motion/Sunsama comparisons already cited above and general knowledge; no new fetch):
| candidate | call | why |
|---|---|---|
| Rest/recovery/buffers | **built** (above) | the user's explicit need; direct burnout risk |
| **Undo** of a re-plan | **built** (`lifeplan.py undo --date D`) | the rules promise "reversible, old version in history" but there was no command; undo itself is undoable (current version is snapshotted first) |
| **Plain-text agenda** (`agenda`) | **built** | quick phone/terminal/LLM view of a day or week without opening Obsidian |
| Energy/mood signal over time | **built, minimal** (`energy_rating` 1-5 in a day's frontmatter, shown in the weekly review, feeds `low-energy`) | cheapest honest burnout early-warning; no journaling system |
| Slack/contingency for the planning fallacy | **built** (overbooked %) | complements the learned estimate multipliers |
| Weekly/goal planning | already built (goals section) | |
| Time zones, shared calendars, free/busy sync | **left out** | needs accounts/credentials; breaks "vault is source of truth"; timezones already out of scope |
| Habit streaks/gamification | **left out** | pressure is the opposite of this ask; completion stats and "often skipped" already exist |
| OKR/PARA hierarchies, monthly/quarterly review machinery | **left out** | a different product; goals with milestones cover it |
| Task manager features (subtasks, tags, kanban) | **left out** | the inbox + goals + milestones are enough; Obsidian plugins do this better |
| Finance/bills/health tracking | **left out** | out of scope; an all-day `mode=info` reminder covers "renew passport" |
| Weather/traffic-aware planning | **left out** | live data and credentials; static travel times (off-peak/peak) are the line |
| Notifications | already built (watcher) | |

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

## Versioning and the update command
- **One integer, `schema_version`, in the vault's `config.md`** (absent = 1). Simple and diffable beats semver here: a vault is either behind or not.
- **Migrations are code, one function per version**, applied in order, each additive and idempotent. They never touch days before today, personal prose, or anything the user customised; ambiguous things go to a "Needs your attention" list instead of being guessed.
- **Backup before change, always**: originals go to `.lifeplan/backups/<stamp>/` with a manifest; writes are atomic (`os.replace`). `--rollback` restores them and deletes created files only if still unchanged. `--check` writes nothing.
- **Wrapper refresh policy**: `scripts/lifeplan` is replaced only when its hash is a known older shipped version; a customised one is left alone and reported. Otherwise an engine update could silently clobber local edits.
- **A vault newer than the engine is refused**, so an old checkout can never downgrade data.
- **The wrapper's `update` does the git fetch** (`submodule update --remote`); the Python `upgrade` is pure and testable offline.
- Alternatives rejected: auto-upgrade on every command (surprising writes), rewriting files from templates (loses personal data), semver (no benefit).
- Honest limits: the update trusts the submodule remote; it does not merge your own edits into changed templates, only adds missing pieces.

## Nested blocks (containers) and improvement proposals
- **Containers are indentation**, one level: a child is the same block line indented under its parent. It stays plain markdown, diffs well, and old
  engines simply ignore indented lines. Children are absolute times, so a note reads as written.
- **The parent is the unit the engine reasons about.** The planner, travel, tiers and the protected validator see one block; children ride along
  (they shift by how far the parent moved when the day is written, so no planner code had to learn about them). That keeps every existing invariant intact.
  Children validate separately (inside parent, no overlap, no stronger tier, no place/travel of their own).
- Recovery checks expand containers into leaves, so a Break/Lunch inside school splits a long run and counts as downtime.
- Rejected: children with their own travel (a school day is one place), deeper nesting (no use case, large complexity), a second file format.
- **Improvements are proposals.** The detectors fit a rule to hand-typed repeats: simplest rule that contradicts no existing note (up to a few exceptions,
  written as `except=`), with enough support, ignoring old patterns and demo notes. Approved changes use the same backup as an upgrade and roll back
  automatically if validation gets worse. Existing notes are never rewritten for a recurrence proposal (they would not be regenerated anyway).
- Honest limits: the detectors are heuristics; they only see exact repeats (same title, time, place); a goal that was tracked by hand is not converted to `goals.md`; the
  container detector only wraps same-tier runs at one place that repeat on 2+ future days; a child can be marked done/skipped by editing its `status=`.

## A calmer calendar (research and choices)
The first real calendar was a wall: every block the same blue, a container and its children stacked on top of each other, travel as loud as school,
nothing saying what matters now. Research (Sunsama, Motion, Reclaim, Akiflow, Fantastical, time-blocking writing) agrees on a few things:
colour should mean one thing (type of time, not priority noise), a calendar is for detail and a **separate short daily view** is for orientation (Sunsama's
daily planning, Akiflow's focus/now), the past should recede and the present should be findable, and fewer, shorter labels beat dense ones.
- **Full Calendar colours a whole source, not single events** (docs: categories are colour-by-title-prefix and only via its settings UI; no per-event colour from an `.ics`).
  So the portable lever is *one `.ics` per lane* (fixed / flexible / focus / rest / quiet), each added as a source with its own colour. The five hex colours are suggestions in the README;
  the plugin's settings cannot be seeded safely from here, so the user adds the five sources once.
- **Containers**: children are the events; the parent is one all-day line (name, span, place). Side-by-side overlap in the time grid is gone.
- **Travel and optional things are quiet** (faint lane, one short event "→ School (50m)"); done things get a tick; one icon per category (switch off with `calendar_icons: off`).
- **`Today.md` overview** instead of more calendar detail: now/next, up to three things that matter, the shape of the day by lane, free windows, a morning/afternoon/evening timeline with children, and at most three plain-words heads-ups. It says when it was generated (a static file cannot know the time).
- **CSS snippet** using FullCalendar's stable class names only: more air, softer blocks, `.fc-event-past` fades, a clear now line. Optional; not required for the lanes.
- Rejected: per-event colour hacks via title prefixes (needs a plugin setting per category and mutates notes), a custom Obsidian plugin (too heavy for a markdown-first system), a live clock-based "now" (needs a plugin or a running process).
- Honest limit: colour needs the one-time setup in Obsidian; the phone feed (`lifeplan.ics`) stays uncoloured by design.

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


## 2026-12-06 - The learning and coaching layer (schema 8)
**Ask.** "Collect things about me, not in a weird way: habits, when I work best, if/when/why I keep overrunning, and much more. A self-improving
system, not a gap-filler. It should improve my life too: tell me when I'm procrastinating (keep moving a task back), on a wider scale than that one example."

**What was built.** (1) `learning.py`: a consented, minimal, readable *ledger* derived from the daily notes; ~20 *insights* with evidence and confidence;
approved insights stored as lines in `learning/choices.md` and fed to the planner only as inputs (padding, energy windows, goal windows, a light weekday);
a self-check of approved paddings; overrun forecast. (2) `coach.py`: eight pattern detectors for things that work against the person (slipping task,
important things slipping, goal drift, idle goal, milestone risk, skipped rest, overplanning, due-soon-on-no-day) plus wins, delivered through a
rate-limited ladder. (3) `learning.md` as the single consent surface. (4) Migration 8, an `update --improve` detector that *offers* both, scenarios 26-29,
and ~60 tests. Hard invariants, guardrails.lock and the planner's solve logic are untouched (a test asserts the new modules never reference them).

**Research (what shaped it).**
- *Planning fallacy and the outside view* (Kahneman and Tversky; Flyvbjerg's reference-class forecasting; PMI, Hubstaff and others on estimate error): people
  underestimate their own tasks, and the best correction is the distribution of how similar past tasks went, not more introspection. So estimates come from
  the person's own history per category, use the 70th percentile (a median under-covers half the time), are clamped to 1.1-2.0, and are re-checked after approval.
- *Chronotype / time-of-day performance* (Wharton, APA, PMC review of time-of-day and chronotype effects): peaks differ per person and the generic "mornings are
  best" is often wrong for them. So best time is learned from outcomes (finished share, on-time share, their own `felt`), compared with a margin, and replaces the
  profile's guess only when accepted. Where data matches the profile it says so and changes nothing.
- *Personal-informatics and quantified-self research* (e.g. PoPETs privacy-by-design papers, JMIR mHealth, Li et al.'s stage-based model of personal informatics):
  people abandon trackers that feel invasive or demand effort, and want to see and control their data. So: off by default, per-signal switches, plain-text files,
  categories instead of titles, derived-not-duplicated data, retention, `forget`, nothing collected that needs extra effort (reasons and ratings are optional, never asked for alone).
- *Nudge fatigue and habituation* (notification/alert-fatigue literature, "when a nudge becomes a noodge"): frequent prompts get ignored or resented. So hard weekly caps, a
  7-day gap, a three-step ladder then silence, snooze/dismiss, and wins to balance the critique. Tone: observation + options, about the plan not the person.
- *Goodhart's law and metric gaming* (productivity-theatre writing): any score people see becomes the target. So no scores, grades or streaks anywhere; patterns are
  described with evidence; completion is never shown as a number to beat on the Today page; nothing is rewarded.
- *Statistical honesty*: small-sample and selection bias are the main ways such systems mislead. Minimum samples (5), a recency window (84 days), medians and percentiles
  not means, a confidence label, a "data quality" insight when few finished blocks carry an `actual` (people log actuals mostly when things went wrong), and coaching thresholds that need
  repetition on different days (3 slips, 2 weeks, 4 of 7 days) so one bad day triggers nothing.

**Anti-patterns avoided, concretely.** Silent behaviour change (everything is a proposal; accepted lines are visible and revocable). Surveillance creep (no sensors; only notes the person already keeps;
a test that the leak-check refuses ledger files in the engine). Dark-pattern streaks. Shaming language. Over-fitting to a handful of days. Confusing "not logged" with "not done" (stated as a caveat in the overplanning nudge and the quality insight).
Treating the engine's guess as truth (approved windows replace defaults; unapproved data never does). Hiding the data from the person (ledger and insights are first-class notes in the vault).

**Decisions.**
- *Ledger derived from notes, not an independent log.* Notes stay the source of truth; the ledger can be rebuilt, pruned or deleted. It is git-ignored by the migration (it duplicates notes already versioned and is personal).
- *Default off, one yes each for learning and coaching.* The engine is public and used by others; a person who asked for it (this vault's owner) turns it on in their own vault. `ask` behaves as off.
- *Accepted effects live in `learning/choices.md`, not in profile.md.* The profile is the person's prose; an overlay is reversible by deleting a line and cannot silently rewrite it. An accepted padding or window overrides both the default and the raw `stats.md` multiplier for that category, because the person explicitly chose it.
- *Only planner inputs change.* Padding applies at estimate time to new, non-`exact` items; windows only break ties among otherwise equal placements (as `energy=` always did). So the five hard invariants hold by construction and the fuzz test needs no exemption.
- *Advice that touches profile.md (wake, sleep, heavy_day_minutes) stays advice.* Sleep is protected; the engine will not shorten or shift it on inference.
- *Coaching never writes.* It names the pattern and options; acting on an option goes through the existing rules, so dropping or deferring still needs the person's yes.
- *The check-in stays one question.* The coach question sits after the overrun question and before the generic ones.
- *`weekly_review` evaluates "as of the end of the week reviewed"*, so reviewing an old week describes that period, not today.
Rejected: ML/regression models (opaque, need far more data, cannot explain themselves in a sentence); a numeric "productivity score" (Goodhart); learning from titles by default (privacy; categories are enough); auto-enabling after N days (consent); pushing nudges via the watcher (interruptions; the weekly review, Today.md and the one check-in are enough surfaces);
mood/biometric inference (out of scope and creepy); storing nudges' text (only a counter per nudge key is kept).
Honest limits: heuristics on small personal samples; categories are only as good as the person's labels; `felt`, `why`, `woke`, `slept` exist only if logged; weekday and time-of-day effects can be confounded (a skipped Friday gym may be a standing plan, not avoidance), which is why every insight shows its evidence and is a question, not a verdict.

## 2026-12-06 - Phone sync over git (schema 9)
**What.** `scripts/lifeplan sync`: opt-in (`sync: git`), explicit, vault-only push, plus a submodule-free `mobile` branch for iOS.
**Why.** The owner wants the plan on an iPhone without paying for a sync service and without the laptop being on. Git with a private GitHub repo is free.
The old rule "never push" protected the public engine from personal data; it did not need to forbid pushing the private vault when the owner asks.
**How the safety is kept.** Default off. Only runs git inside the vault; `engine/` is pathspec-excluded from staging. Refuses an engine-looking or identical remote. No force, no history rewrite.
Validate + leak-check run before the commit. The agent runs it once per session and only when the owner opted in. Pinned by `tests/unit/test_sync.py`.
**Why a separate mobile branch.** iOS git (isomorphic-git) does not support submodules, and a gitlink in the tree is the likeliest thing to break a clone. A second, plain fast-forward branch with the same files minus `engine/` and `.gitmodules` avoids it without per-device configuration. It is built with git plumbing (temporary index, `commit-tree`), parented on the previous mobile tip.
**Why force-add `*.ics` and `Today.md`.** They are generated and noisy, so other vaults keep them ignored; the phone calendar and overview need them. Forcing it inside `sync` avoids changing everyone's `.gitignore`.
Rejected: Obsidian Sync (paid), auto-push on every change (surprising, outward-facing), pushing from a watcher, a wrapper change (the existing pass-through already routes `sync` to the engine, so no wrapper migration), a bidirectional merge of phone edits (conflict-prone; the phone is a reader).
**Honest limits.** Pull-based on the phone; obsidian-git on iOS is documented by its author as unstable on large repos; not tested on a real device from the build environment.

**Look-ahead (`Upcoming.md`), same release.** The phone calendar shows future days but only as a grid; the owner also wants to see the next few days at a glance.
Decision: a second derived note beside Today.md, same ingredients (`budget`, `_leaves`, `_heads_up`, coaching peek) rendered compactly per day, default 7 days, clamped 1-31.
It shows only the skeleton (fixed things and goal time) rather than every block, so seven days stay one screen. Unplanned days come from `load_day`'s routine generation and are labelled as such,
and get no wellbeing heads-ups (they are forecasts, not plans). It is refreshed wherever Today.md is, independent of `dashboard: off`. Nothing is stored; the coaching ladder is only peeked at, as in Today.md.
Rejected: one long note per week (too long to scan on a phone), listing every block (duplicates the calendar), warning on routine-generated days (noise about days that will change).


## 2026-12-20: Reset after a slip (`reset`, `min=`, `must=`)
**What:** a `reset` event, plus optional block fields `min=` (shortest worthwhile length) and `must=yes`.
**Why:** a user dropped whole days whenever one block slipped. Research on the what-the-hell effect (a small lapse is read as failure, so the rest of the plan is abandoned) and on if-then plans points the same way: make recovery one step, and make it neutral. The existing re-plan needed the user to explain what happened.
**How:** slipped blocks reuse the existing placement (`solve_day`, including its `min_duration` shortening), so no invariant, auto-apply limit or guardrail changed. Meals and rest are never re-placed.
**Alternatives not taken:** auto-detecting a slip with no user input (needs a watcher deciding for the user); a streak or score (pressure is the opposite of the aim).
