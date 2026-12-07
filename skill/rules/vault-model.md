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
# optional
energy_high: "09:00-12:00"      # when hard/deep work belongs (else derived from energy_peak)
energy_low: "14:00-15:30"
peak_hours: "07:30-09:30,16:30-18:30"   # rush hours: a travel pair can be `Home~Campus: 25/40` (off-peak/peak)
```
After-midnight bedtimes are written past 24:00 (`sleep: "24:30"`). Times are always **local wall-clock time**: there are
no timezones (see "Out of scope" in DECISIONS.md). A trip is an all-day `mode=away` entry; write that day's times where you are.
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
### All-day and multi-day events
`- allday | Conference | on=2026-03-14..2026-03-16 | mode=away` goes into each day's `## All day` section (and the `.ics` as an
all-day event). `mode=away` also stops habits being placed on those days; `mode=info` (default) is only a label (a public holiday).
Use `off` (below) to cancel recurring commitments for the same dates.
### Prep, buffers, overnight
`prep=30` adds a FLEXIBLE `Prep: <Title>` block right before the commitment. `buffer_after=10` keeps 10 minutes free after it.
`return_buffer=15` is extra time needed before anything else at a different place (parking, changing). Windows may run past
midnight: `Wed 22:00-25:00 | Night shift`; the small hours of the next day are then occupied.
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
Mark `[x]` when it has been placed on a day. Never delete lines. Optional fields:
| field | meaning |
|---|---|
| `duration` | minutes, or a range `45-90`: the longest that fits is used, never less than the low end |
| `due` | `YYYY-MM-DD` or `YYYY-MM-DD HH:MM`; scheduled before it, flagged **at risk** if it cannot be |
| `priority` | 1 (most important) to 5; default 3. Decides what is cut first and what is scheduled first |
| `energy` | `high` or `low`: placed in a matching window of the day when there is a choice |
| `after` | title of an item that must finish first |
| `due` (on a daily-note block too) | hard deadline; the block's day is only the plan, see replanning.md 3b |
| `min_chunk` | smallest piece (minutes, default 30) a big item may be split into across days |
| `location` | where; **omitted = anywhere** (`any`); `location=` (empty) means at home |

`python3 engine/scripts/lifeplan.py schedule VAULT [--from D] [--apply]` schedules the whole inbox against deadlines (it proposes first).

## daily note
Frontmatter: `date`, `type: daily`, optional `sample: true` (demo data).
Body sections the engine reads: `## Blocks`, `## Changes`, `## Check-in`.

Frontmatter may also override the profile **for that day only**: `wake: "09:00"`, `sleep: "22:00"` (partial days, late
nights) and `blocked: 13:00-17:00,19:00-20:00` (time you are unavailable; nothing is placed there).
An optional `## All day` section lists all-day entries (`- Title | mode=away`).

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
| `location` | where. **No location = at home** (`home_location`). `location=any` = portable: happens wherever you already are, so it never needs travel. Travel is needed whenever the effective place changes, **and back home before bedtime** |
| `priority` / `energy` | 1-5 (1 most important) / `high` or `low`; used for cutting and placing |
| `after` | title of a block that must end before this one starts |
| `return_buffer` / `buffer_after` | minutes needed before leaving for somewhere else / kept free right after this block |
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

### Blocks inside blocks (containers)
Indent a block line under another block and it is a **child**: `School` holding classes, breaks and lunch.

```
- 08:30-15:30 | School | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus | category=class
  - 08:30-09:30 | Maths | category=class
  - 09:30-09:45 | Break | category=break
  - 09:45-11:30 | Physics | category=class | status=done
```
- The **parent** is what the engine plans, travels to and protects: tier, location, travel and moving all belong to it.
  Moving or extending the parent shifts its children with it; cancelling it cancels the day.
- A child gives absolute times **inside** the parent, may set `category`, `status` (planned/done/skipped/moved), `note`, `with`,
  `priority`, `energy`, optionally a `tier` no stronger than the parent's. It must not set `location`, `travel_buffer`,
  `return_buffer`, `buffer_after` or `actual` (they come from the parent). Children must not overlap each other.
  A skipped child leaves its slot empty; the rest of the parent stays.
- One level only (no children of children). An indented block line with no parent above it is an error.
- Recovery checks look inside: a child with `category=break|rest|lunch|meal` is a real break; children count as demanding work by their
  own category (else the parent's). The calendar export lists parent and children as separate events.
- In `commitments.md` the same indentation under a fixed commitment (with times) makes children of every generated day.
- Validator codes: `child-outside`, `child-overlap`, `child-tier`, `child-field`.

### Changes log
`## Changes` holds one line per re-plan: what moved and why. Newest last.

## Invariants (the validator checks these)
1. Every block line parses; tier and status are valid; start < end.
2. No two active (planned/done) blocks overlap, using `actual` when present.
3. Nothing outside waking hours; the sleep window is always empty.
4. Travel is complete in **both directions**: a block at a different place than the one before it has `travel_buffer > 0` and a gap of at least the travel time (and `return_buffer`); after the last block of the day the trip **home** must fit before bedtime (`return-home` error). `buffer_after` time is kept free; `after=` order is respected; blocked time is empty.
5. ANCHOR blocks are unchanged (title, start, end, tier, location) compared with the previous version in `.lifeplan/history/` (or `--previous`).
