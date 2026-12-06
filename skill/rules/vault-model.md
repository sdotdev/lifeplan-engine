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
One recurring commitment per line. Only lines starting with `- ` count; prose, headings and code fences are ignored.
```
- <days> <windows> | <Title> | key=value | key=value ...
```
- **days**: `Mon,Wed` · `Mon-Fri` (wraps: `Fri-Mon`) · `Weekdays` · `Weekends` · `Daily`. Omit it when you use `on=`, `every=` or `monthday=`.
- **windows**: `08:15-09:45`, or several for the same commitment: `08:00-09:00,18:00-19:00` (one block each), or `any` for a flexible habit (below).
- Default tier is ANCHOR. Other keys: `tier`, `location`, `travel`, `travel_buffer`, `category`, `with`, `note`.

### Schedule keys (every key present must hold)
| key | meaning | example |
|---|---|---|
| `nth` | which occurrence of that weekday in the month; `-1` = last | `Sun ... nth=1,3` |
| `weeks` | ISO week parity | `weeks=odd` |
| `every` + `anchor` | every N weeks (`2w`) or days (`3d`) counted from the anchor date | `every=2w anchor=2026-03-05` |
| `monthday` | day(s) of the month, `last` allowed | `monthday=1,15` |
| `on` | specific dates or ranges (`A..B`) | `on=2026-03-14,2026-04-01..2026-04-03` |
| `from` / `until` | active period, inclusive | `from=2026-03-02 until=2026-06-30` |
| `except` | skip dates or ranges | `except=2026-04-07,2026-05-01..2026-05-05` |
| `unless` | does not apply on days when the named commitment applies (`;` for several) | `unless=Training` |

`unless` is how one commitment *replaces* another: "training on the 1st and 3rd Sundays, otherwise church" is
```
- Sun 08:15-09:45 | Training | nth=1,3 | location=Training | travel=10
- Sun 09:00-10:00 | Church | unless=Training | location=Church | travel=5
```
### Travel
`travel=10` means 10 minutes each way between `home_location` and the commitment's `location` (learned for the whole
vault, unless `profile.md` lists that pair). A generated block's `travel_buffer` comes from `travel_buffer=`, else from the
travel time from the previous located block, so it never has to be typed.
### Closed periods
`- off 2026-12-20..2027-01-05 | Winter break | applies=Lecture;Seminar` cancels the named commitments (all of them if
`applies=` is left out) for those dates. Use it for holidays, reading weeks, travel, leave.
### Habits (flexible recurring things)
`- Mon,Wed,Fri any | Gym | duration=60 | window=16:00-20:00 | location=Gym | tier=FLEXIBLE` is placed in free time inside
the window on the days it applies, around anchors and with travel. It is a normal FLEXIBLE block afterwards.
### Recipes
- **Move one occurrence**: `except=DATE` on the recurring line, plus a one-off `- 10:00-11:30 | Lecture | on=DATE`.
- **Term dates**: `from=` / `until=` on each course; `off` lines for breaks.
- **Alternating weeks**: two lines, `weeks=odd` and `weeks=even`, or `every=2w` with an anchor.
- **Something I can't express**: never hand-copy it into each daily note. Say so, use `on=` lines for the dates you know, and tell the
  user an engine feature is missing so they can request it.

### Check it
`python3 engine/scripts/validate.py VAULT --commitments` reads the file and generates every day for the next 400 days, reporting syntax
errors, `unless` typos/loops, rules that never apply, overlaps (with the dates they happen on), travel gaps, and hours outside waking time.
`python3 engine/scripts/lifeplan.py generate VAULT --date D --days N [--write]` shows (or writes, never overwriting) the generated days.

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
