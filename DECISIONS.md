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
- Droppables are cut latest-first; there is no per-item priority.
- Location carry-over for blocks without `location` is approximate (they inherit the previous located block's place).
- `interpret()` is a handful of regexes; real language understanding is the LLM's job.
- Midnight-crossing blocks are not supported; bedtime after midnight is capped at 24:00.
- Recurring commitments cannot yet express exceptions (holidays) or biweekly patterns.

## Open questions for you
1. Should meals ever be auto-dropped on an overload day, or stay protected as now?
2. Is 30 minutes the right auto-apply limit, and should it differ by tier?
3. Do you want a priority field so droppables are cut by importance, not just by lateness?
4. Should unanswered check-ins carry over to the next day, or expire?
5. Which messaging agent will you wire the notifier to? That decides whether the nudge output format needs changing.
