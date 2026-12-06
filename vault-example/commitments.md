# Commitments (example vault)

A fictional person. Shows the recurrence rules; see `skill/rules/vault-model.md` for the syntax.

- Mon,Wed,Fri 09:00-10:30 | Lecture | tier=ANCHOR | location=Campus | travel_buffer=25 | category=class
- Wed 13:00-14:00 | Team meeting | tier=ANCHOR | location=Campus | with=Project team | category=meeting
- Tue,Thu 14:00-15:30 | Seminar | tier=ANCHOR | location=Campus | travel_buffer=25 | category=class
- Sat 10:00-11:00 | Farmers market run | tier=FLEXIBLE | location=Shop | category=errand
- Sun 08:15-09:45 | Sunday training | tier=ANCHOR | location=Gym | nth=1,3 | travel=10 | category=sport
- Sun 09:00-10:00 | Choir | tier=ANCHOR | location=Hall | unless=Sunday training | travel=5 | category=social
- Thu 07:30-07:45 | Put the bins out | tier=ANCHOR | every=2w | anchor=2026-03-05 | category=chores
- Fri 16:00-17:00 | Month-end review | nth=-1 | location=Home | category=admin
- off 2026-04-03..2026-04-10 | Spring break | applies=Lecture;Seminar
