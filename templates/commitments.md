# Commitments

Recurring things, one per line. Lines that do not start with `- ` (and anything inside code fences) are ignored.
Check your file any time: `python3 engine/scripts/validate.py . --commitments`.

    - <days> <windows> | <Title> | key=value | key=value

Fill in the placeholder below, then add your own lines. Full syntax and recipes: `engine/skill/rules/vault-model.md`.

```
Examples (inside a fence, so they are not active):
- Mon,Wed,Fri 09:00-10:30 | Lecture | location=Campus | travel=25
- Sun 08:15-09:45 | Training | nth=1,3 | location=Training | travel=10
- Mon-Fri 08:30-15:30 | School | location=School | travel=20 | category=class
  - 08:30-09:30 | Maths | category=class
  - 09:30-09:45 | Break | category=break
  - 09:45-11:30 | Physics | category=class
  - 11:30-12:15 | Lunch | category=meal
- Sun 09:00-10:00 | Church | unless=Training | location=Church | travel=5
- Tue 19:00-20:30 | Choir | weeks=odd
- Thu 07:30-07:45 | Bins | every=2w | anchor=2026-03-05
- 10:00-11:00 | Dentist | on=2026-03-14 | location=Dentist | travel=20
- Mon 07:30-08:30,12:30-13:30 | Practice | except=2026-03-09
- Fri 16:00-17:00 | Month-end review | nth=-1
- Mon,Thu any | Gym | duration=60 | window=17:00-20:00 | tier=FLEXIBLE
- off 2026-12-20..2027-01-05 | Winter break | applies=Lecture
- allday | Conference | on=2026-03-14..2026-03-16 | mode=away
- Wed 14:00-15:00 | Exam | location=Campus | travel=25 | prep=30 | return_buffer=10
- Wed 22:00-25:00 | Night shift | location=Work | travel=20
- Fri 17:00-18:00 | Training | location=Gym | travel=10 | return_buffer=15 | buffer_after=10
```

- Mon,Wed 09:00-10:00 | TODO title | tier=ANCHOR | location=TODO | travel=0 | category=TODO
