---
type: config
schema_version: 10   # managed by `scripts/lifeplan update`; do not lower
engine_path: engine            # where the engine lives relative to this vault
quiet_hours_start: "22:30"     # no nudges between these times
quiet_hours_end: "07:30"
nudge_lead_minutes: 10         # "starting soon" lead time; also the .ics alarm
overdue_grace_minutes: 10
checkin_time: "20:00"          # earliest time an unanswered check-in is nudged
calendar_ics: calendar/lifeplan.ics   # refreshed after every applied change; Obsidian's Full Calendar reads it
upcoming_days: 7               # how many days ahead Upcoming.md shows (1-31)
upcoming: Upcoming.md          # the look-ahead note, refreshed with Today.md; `upcoming: off` disables
sync: off                      # off | git. `scripts/lifeplan sync` pushes this private vault to its own git remote (never the engine)
sync_mobile_branch: mobile     # branch the phone follows: same files without the engine submodule (empty = none)
notifier: stdout               # stdout | desktop | command (see README: proactive layer)
notifier_command: ""           # for notifier: command. Receives {"kind","message"} JSON on stdin
---

# Config
