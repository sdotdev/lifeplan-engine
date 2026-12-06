# lifeplan-engine

A reusable, **public** engine for plain-language personal planning on top of an [Obsidian](https://obsidian.md) vault.
You tell an assistant what happened ("meeting ran long", "I'm sick", "need to call the bank"); it keeps your day
time-blocked in markdown files, re-plans automatically, and only asks when a decision could wreck your day.

- **Vault = source of truth.** Plain markdown + YAML frontmatter. No database.
- **Portable core.** All rules are plain markdown in [`skill/rules/`](skill/rules). The Claude skill is a thin wrapper; any agent can read the same rules.
- **Real code, no installs.** Validator, `.ics` export, stats, nudges and leak-check are Python 3 standard library only, each taking a vault path.
- **Zero personal data.** This repo holds rules, templates, scripts and tests. Your data lives in your own private vault repo.

```
skill/          SKILL.md + rules/*.md (vault model, replanning, check-ins, onboarding)
templates/      profile, commitments, inbox, daily note, weekly review, stats, config
scripts/        validate.py, ics_export.py, stats.py, nudges.py, leak-check, lifeplan.py (replan/checkin helpers)
tests/          fake vaults, scenarios, unit tests, runner, REPORT.md
AGENTS.md       how an AI agent may safely change the engine (procedure + hard invariants + tripwire)
vault-example/  a realistic fictional week with one messy re-planned day (Wed 2026-03-11)
```

## Quick start (try it on the example)
```
python3 scripts/validate.py vault-example
python3 scripts/ics_export.py vault-example -o /tmp/example.ics
python3 scripts/nudges.py vault-example --date 2026-03-12 --now 15:45
python3 scripts/stats.py vault-example
python3 scripts/lifeplan.py replan vault-example --date 2026-03-12 --now 10:00 --message "my seminar got cancelled"
python3 tests/run_all.py
```
Open `vault-example/` in Obsidian to see the notes. Look at `daily/2026-03-11.md` and its `## Changes` log for a re-planned day;
`.lifeplan/history/` holds the versions before each re-plan.

## Install as a Claude skill
Copy or symlink the `skill/` folder into your skills directory under the name `lifeplan`:
```
mkdir -p ~/.claude/skills && ln -s "$(pwd)/skill" ~/.claude/skills/lifeplan
```
(or per-project: `<project>/.claude/skills/lifeplan`). `SKILL.md` points at `rules/*.md` and the scripts by relative path, so keep
the repo checked out next to it (or as a submodule; see below). Other agents: point them at `skill/SKILL.md` and `skill/rules/`.

## Point it at your own vault
1. Create a private repo/folder for your vault. Add this repo as a submodule: `git submodule add <engine-url> engine`.
2. Copy the files from `templates/` into the vault root: `profile.md`, `commitments.md`, `inbox.md`, `stats.md`, `config.md`; create `daily/` and `weekly/`.
3. Add a `CLAUDE.md` in the vault telling the agent to load `engine/skill/SKILL.md` and use that folder as the vault.
4. Run the onboarding interview (the agent does it when `profile.md` has `TODO`s; see `skill/rules/onboarding.md`).
5. In Obsidian, exclude `engine/` (Settings -> Files and links -> Excluded files) so rules and tests do not clutter your vault.
6. Validate any time: `python3 engine/scripts/validate.py .`

## Recurring commitments
`commitments.md` understands weekdays, `nth` weekday of the month (1st/3rd Sunday, last Friday), alternating weeks, every N days/weeks
from an anchor, month days, specific dates and ranges, active periods, exceptions, several time windows, "unless" (one commitment
replaces another), closed periods (holidays), flexible habits, and travel time each way. Example, one line each:
```
- Sun 08:15-09:45 | Training | nth=1,3 | location=Training | travel=10
- Sun 09:00-10:00 | Church | unless=Training | location=Church | travel=5
```
Also: all-day/multi-day events (`allday ... mode=away`), `prep=`, `return_buffer=`, `buffer_after=`, past-midnight windows (`22:00-25:00`),
variable travel (`25/40` with `peak_hours`), and per-day overrides in a daily note (`wake`, `sleep`, `blocked`). Travel is enforced **both ways**,
including the trip home before bed. Inbox items take `priority`, `energy`, `after`, duration ranges and `min_chunk`;
`lifeplan.py schedule` plans the inbox against deadlines. Timezones are out of scope (see `DECISIONS.md`).
`validate.py VAULT --commitments` lints the file by generating the next 400 days. Syntax: `skill/rules/vault-model.md`.

## Goals and weekly planning
`goals.md` holds the big things (a business, a thesis) with a weekly time target, session sizes, days/window and milestones.
`lifeplan.py week VAULT` proposes protected goal blocks around your commitments; `lifeplan.py goals VAULT` shows progress, the free time
actually available in coming weeks, and whether milestone dates are realistic. Shortfalls roll forward (capped). See `skill/rules/goals.md`.
`lifeplan.py calendar VAULT` writes `calendar/lifeplan.ics` (for phones) plus five colour **lanes**
(`lifeplan-fixed|flexible|focus|rest|quiet.ics`) for Obsidian's Full Calendar: add each as its own source and colour it, so fixed things are calm,
goal/deep-work time stands out, breaks are soft green and travel is faint. Containers show their children as the events; one icon per title.
`lifeplan.py today VAULT [--write]` writes `Today.md`, a one-screen overview (now/next, what matters, shape of the day, free windows, heads-up).
A CSS snippet (`templates/obsidian/lifeplan-calendar.css`) softens the blocks, fades the past and sharpens the now line.

## Rest and recovery
The validator warns (never errors) about long runs of demanding work without a break, work after an evening stop, too little downtime, overbooked or
heavy days; `lifeplan.py wellbeing VAULT --week` adds week checks (no lighter day, runs of heavy days, low energy ratings). `wellbeing --apply` proposes
breathers and a bounded downtime block; goal sessions leave breathers too. `crunch: true` opts a day out. Settings and rationale: `skill/rules/wellbeing.md`.
Also: `lifeplan.py undo --date D` restores the previous version of a day, `agenda` prints a day as plain text.

## It learns how you work, and coaches (opt-in, transparent)
The engine can learn *you*, not just fill gaps: when you do demanding work best, which kinds of blocks overrun and why, which breaks you skip, how your
real wake/bed times drift from the plan, when goal sessions actually get done, and more. It can also coach: a gentle "here is what I'm noticing, and
what you could do" when a task keeps slipping, a goal keeps falling short, a milestone is out of reach, rest keeps getting skipped, or you plan far more
than you finish, plus "going well" notes. **`learning.md` is the one place that controls it** and explains it in plain words.
- Off until you say yes (`scripts/lifeplan learn on`, `coach on`); a switch per signal and per coaching pattern; retention; `learn forget ... --yes`.
- Everything is plain text in your vault: `learning/ledger/` (one line per block/day: categories and numbers, never titles/notes/people/places),
  `learning/insights.md` (patterns with evidence and confidence), `learning/choices.md` (the only thing that changes planning; delete a line to undo).
- Proposals only. Approved insights adjust estimates and preferred time windows; they never move anchors, meals or sleep, and never decide for you.
  Coaching never changes anything at all and is rate-limited (3 a week, each shown at most 3 times, then silent).
- It never leaves the vault: the public engine contains no personal data (the leak-check refuses ledger files).
Rules for agents: `skill/rules/learning.md`. Rationale and the research behind it: `DECISIONS.md`.

## Keeping a vault up to date
Every engine version has a schema number (`SCHEMA_VERSION`, listed with what changed in `CHANGELOG.md`). A vault
records its own in `config.md` (`schema_version`; absent means 1). In a vault, `scripts/lifeplan update` pulls the
latest engine, backs up what it will touch to `.lifeplan/backups/`, runs the additive migrations in
`scripts/lp/migrations.py` (new files, new settings, location fix-ups on today and future days only), re-runs all
validators and prints what changed and what needs your attention. `--check` previews, `--rollback` restores.
Directly: `python3 scripts/lifeplan.py upgrade VAULT [--check] [--rollback [STAMP]]`. Template wrapper:
`templates/vault/lifeplan`.

Beyond migrating, `update` **proposes improvements**: entries typed by hand into several daily notes that one `commitments.md` rule can now
express (nth weekday such as the 1st and 3rd Sunday, every N weeks, alternate weeks, monthly) and repeated back-to-back blocks that can become
one block with children. Nothing is changed until you approve ids: `update --improve` lists, `--apply IDS|all` applies (backed up, auto-rolled
back if the vault validates worse), `--dismiss IDS` hides.

## Blocks inside blocks
Indent a block under another and it is a child: `School` holding `Maths`, `Break`, `Lunch`. The parent is planned, travelled to and protected; children move
with it, have their own status, and breaks inside count as breaks. Works in daily notes and under fixed commitments in `commitments.md`
(see `skill/rules/vault-model.md`).

## Scripts (all take a vault path)
| script | what it does |
|---|---|
| `validate.py VAULT [--date D] [--previous FILE] [--strict] [--commitments]` | checks notes: overlaps, sleep window, waking hours, travel buffers, tiers/status, anchors unmoved vs previous version (auto-found in `.lifeplan/history/`). Exit 1 on errors. |
| `ics_export.py VAULT [-o out.ics] [--date D]` | RFC 5545 calendar with an alarm per block (lead from `nudge_lead_minutes`) and travel events. Subscribe/import on your phone. |
| `stats.py VAULT [--write] [--weekly MONDAY]` | planned-vs-actual error per category; `--write` updates `stats.md`; `--weekly` writes `weekly/YYYY-Www.md`. |
| `nudges.py VAULT [--date D] [--now HH:MM] [--json] [--dedupe]` | prints nudges due *now*: leave-by/starting soon, overdue block, unanswered check-in. Silent in quiet hours. `--dedupe` prints each only once. |
| `watch.py VAULT [--interval S] [--once]` | fires nudges on time, once each, through the configured notifier. |
| `leak-check [ROOT] [--profile PRIVATE/profile.md]` | fails on emails, phone numbers, street addresses, and any personal value from a private profile. Pre-commit hook in `hooks/`. |
| `lifeplan.py learn\|coach` | the learning ledger and insights (`learn`), approving/declining them, forecasts, and gentle coaching (`coach`); see above. |
| `lifeplan.py generate\|replan\|schedule\|week\|goals\|wellbeing\|agenda\|undo\|calendar\|checkin\|guardrails ...` | reference replanner, deadline scheduler, week planner for goals, goal report, calendar file, check-in picker, and the invariant tripwire check (the rules as code). |

## Proactive layer: the watcher and notifiers
`scripts/watch.py VAULT` is a small standard-library watcher (idea borrowed from file-watcher planners: the filesystem is the API).
Every 30 seconds it re-reads today's note, so edits by you, Claude or the replanner take effect immediately, and fires each nudge
**once** (state in `.lifeplan/state/`, safe across restarts): leave-by / starting soon, overdue, an unanswered check-in, and, if you start
it mid-block, "Now: X until HH:MM". Quiet hours and lead times come from `config.md`.
```
python3 engine/scripts/watch.py .          # run in a terminal / login item
python3 engine/scripts/watch.py . --once   # one tick, for cron, launchd or a systemd timer
```
Choose where nudges go in `config.md`:
| `notifier` | effect |
|---|---|
| `stdout` (default; `none` is the same) | prints `[kind] message` |
| `desktop` | `notify-send` (Linux) or `osascript` (macOS) if present, else stdout |
| `command` | runs `notifier_command` through the shell; the nudge arrives on stdin as `{"kind": ..., "message": ...}` and in `$LIFEPLAN_KIND` / `$LIFEPLAN_MESSAGE`. Point it at a script that talks to your messaging agent. |

No messaging integration is built in. Without the watcher, any scheduler can call `nudges.py VAULT --dedupe` (prints each nudge once).
For a closed loop, schedule an agent run at wake time ("plan my day", see `skill/rules/routines.md`) plus the watcher.
For calendar-native alerts use `ics_export.py` and subscribe to the file on your phone.

## Development workflow with a private vault
1. Improve the engine here, run `python3 tests/run_all.py`, commit.
2. In the private vault: `git -C engine pull` (or `git submodule update --remote engine`), then `git add engine && git commit`.
3. When a real disruption exposes a bad re-plan: anonymise it, add it as a scenario (see [CONTRIBUTING.md](CONTRIBUTING.md#bring-a-real-disruption-back-as-a-scenario-from-a-private-vault)), fix rules/code until it passes, commit, then step 2.
4. Never copy personal data here. `scripts/leak-check --profile <private>/profile.md` checks that nothing from your profile leaked; the pre-commit hook runs the pattern checks.

## Tests
`python3 tests/run_all.py` runs unit tests (including a seeded fuzzer that checks the hard invariants), the scenarios (meeting overrun, sudden free time, travel, sleep squeeze, deadlines,
sick day, evening shutdown, two disruptions, impossible overload, the auto-apply boundary, vague input, ...), leak-check and the example vault, then
rewrites [`tests/REPORT.md`](tests/REPORT.md) including which behaviours were verified by code versus an LLM.

## Letting an AI change the engine
See [AGENTS.md](AGENTS.md): failing test first, rules and code together, full suite green, no personal data, and a hash tripwire
(`guardrails.lock`) so the hard invariants can only change with a human's explicit yes.

## License
MIT. See [LICENSE](LICENSE).
