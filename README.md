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
tests/          fake vaults, 19 scenarios, unit tests, runner, REPORT.md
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

## Scripts (all take a vault path)
| script | what it does |
|---|---|
| `validate.py VAULT [--date D] [--previous FILE] [--strict]` | checks notes: overlaps, sleep window, waking hours, travel buffers, tiers/status, anchors unmoved vs previous version (auto-found in `.lifeplan/history/`). Exit 1 on errors. |
| `ics_export.py VAULT [-o out.ics] [--date D]` | RFC 5545 calendar with an alarm per block (lead from `nudge_lead_minutes`) and travel events. Subscribe/import on your phone. |
| `stats.py VAULT [--write] [--weekly MONDAY]` | planned-vs-actual error per category; `--write` updates `stats.md`; `--weekly` writes `weekly/YYYY-Www.md`. |
| `nudges.py VAULT [--date D] [--now HH:MM] [--json]` | prints nudges due *now*: leave-by/starting soon, overdue block, unanswered check-in. Silent in quiet hours. |
| `leak-check [ROOT] [--profile PRIVATE/profile.md]` | fails on emails, phone numbers, street addresses, and any personal value from a private profile. Pre-commit hook in `hooks/`. |
| `lifeplan.py replan\|checkin ...` | reference replanner and check-in picker (the rules as code). |

## Wire a notifier (not built in; by design)
`nudges.py` is stateless and prints one line per due nudge, so any scheduler or always-on agent can call it. Run it every minute or two:
```
# cron: every 2 minutes, send each line to your messaging agent via a script of yours
*/2 * * * * cd /path/to/vault && python3 engine/scripts/nudges.py . --json | /path/to/send-to-my-agent.sh
```
`--json` prints `[{"kind": "start-soon", "message": "..."}]`; plain output is `[kind] message`. The nudge is *due* during a window
(for example "starts in the next 10 minutes"), so a scheduler that runs more often than the window will repeat it: de-duplicate on
`kind + message` in your sender (keep a small cache file). Quiet hours and lead times come from the vault's `config.md`.
For calendar-native alerts use `ics_export.py` instead and subscribe to the file on your phone.

## Development workflow with a private vault
1. Improve the engine here, run `python3 tests/run_all.py`, commit.
2. In the private vault: `git -C engine pull` (or `git submodule update --remote engine`), then `git add engine && git commit`.
3. When a real disruption exposes a bad re-plan: anonymise it, add it as a scenario (see [CONTRIBUTING.md](CONTRIBUTING.md#bring-a-real-disruption-back-as-a-scenario-from-a-private-vault)), fix rules/code until it passes, commit, then step 2.
4. Never copy personal data here. `scripts/leak-check --profile <private>/profile.md` checks that nothing from your profile leaked; the pre-commit hook runs the pattern checks.

## Tests
`python3 tests/run_all.py` runs unit tests, 19 scenarios (meeting overrun, sudden free time, travel, sleep squeeze, deadlines,
sick day, two disruptions, impossible overload, the auto-apply boundary, vague input, ...), leak-check and the example vault, then
rewrites [`tests/REPORT.md`](tests/REPORT.md) including which behaviours were verified by code versus an LLM.

## License
MIT. See [LICENSE](LICENSE).
