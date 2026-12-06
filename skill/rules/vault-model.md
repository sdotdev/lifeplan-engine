# Vault model

A vault is a folder of plain markdown. No database. Obsidian is the calendar view.

```
profile.md       who the plan is for: sleep, travel times, habits, hard limits
commitments.md   recurring fixed things (generate anchors from these)
inbox.md         things mentioned that still need scheduling
stats.md         planned-vs-actual estimate error (generated)
config.md        paths, quiet hours, nudge settings, notifier
daily/YYYY-MM-DD.md   one note per day: the time blocks
weekly/YYYY-Www.md    weekly review (generated from the log)
.lifeplan/history/    previous versions of daily notes (written before every re-plan)
```

## profile.md (YAML frontmatter, then free prose)
```yaml
wake: "07:00"                 # waking window starts
sleep: "23:00"                # bedtime; the window between sleep and wake is protected
min_sleep_hours: 7
home_location: Home
default_travel_minutes: 20    # used when a pair is not listed
morning_buffer_minutes: 60    # nothing is scheduled for a later day before wake + this
travel_minutes:               # symmetric pairs: A~B
  Home~Campus: 25
energy_peak: [morning]
meals: breakfast, lunch, dinner
```
Values starting with `TODO` mean "not filled in yet": use defaults and run onboarding.

## commitments.md
One recurring item per line: `- <days> <HH:MM>-<HH:MM> | <title> | key=value ...`
`<days>` = `Mon,Wed,Fri`, `Weekdays`, `Weekends` or `Daily`. Default tier is ANCHOR.

## inbox.md
`- [ ] Title | duration=45 | category=errand | location=Shop | due=2026-03-12`
Mark `[x]` when it has been placed on a day. Never delete lines.

## daily note
Frontmatter: `date`, `type: daily`, optional `sample: true` (demo data).
Body sections the engine reads: `## Blocks`, `## Changes`, `## Check-in`.

### Block line (one per line, the only machine-parsed syntax)
```
- 09:00-10:30 | Lecture | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus | category=class | with=Prof | actual=09:00-10:40 | note=...
```
| field | meaning |
|---|---|
| `start-end` | planned time, 24h `HH:MM` |
| `tier` | `ANCHOR`, `FLEXIBLE`, `DROPPABLE` |
| `travel_buffer` | minutes of travel needed immediately before this block (0 if same place) |
| `status` | `planned`, `done`, `skipped`, `moved` |
| `location` | where; travel is needed when it differs from the previous located block (start of day: `home_location`) |
| `category` | free label used for stats (`class`, `study`, `gym`, `meal`, ...) |
| `with` | other people involved (matters for the auto-apply boundary) |
| `actual` | `HH:MM-HH:MM` what really happened (or the running overrun). Planned times never change when something overruns; `actual` records it. |
| `note` | free text, no `|` characters |

`skipped` and `moved` blocks stay in the note as a record but occupy no time.
`moved` means "went to another day or was deferred". Never delete a block; change its status.

### Tiers
- **ANCHOR**: sleep, fixed travel, fixed commitments. Never moved by you. Only the user can skip one.
- **FLEXIBLE**: homework, gym, errands, meals. May slide later (or to another day).
- **DROPPABLE**: nice-to-haves. Cut first.

### Changes log
`## Changes` holds one line per re-plan: what moved and why. Newest last.

## Invariants (the validator checks these)
1. Every block line parses; tier and status are valid; start < end.
2. No two active (planned/done) blocks overlap, using `actual` when present.
3. Nothing outside waking hours; the sleep window is always empty.
4. A block at a different location than the previous located block has `travel_buffer > 0` and a gap before it of at least the travel time.
5. ANCHOR blocks are unchanged (title, start, end, tier, location) compared with the previous version in `.lifeplan/history/` (or `--previous`).
