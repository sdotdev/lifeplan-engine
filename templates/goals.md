# Goals

Big things that need steady time each week (a business, a thesis, a skill). One goal per line; milestones indented under it.
Lines that do not start with `- ` (and anything inside code fences) are ignored. Full syntax: `engine/skill/rules/goals.md`.

    - <Title> | weekly=10h | min_session=90m | max_session=3h | per_day=4h | days=Mon-Sat | window=09:00-13:00 | energy=high | priority=1
      - [ ] <Milestone> | due=YYYY-MM-DD | est=30h

Then run `scripts/lifeplan week` to reserve the time around your commitments, and `scripts/lifeplan goals` for progress and risk.

```
Examples (inside a fence, so they are not active):
- Business | weekly=10h | min_session=90m | max_session=3h | per_day=4h | days=Mon-Sat | window=09:00-13:00 | energy=high | priority=1
  - [ ] Launch landing page | due=2026-04-30 | est=30h
  - [x] Register the company | est=4h
- Learn piano | weekly=3h | min_session=30m | max_session=1h | days=Mon-Fri | priority=3
```

- TODO goal | weekly=0h
