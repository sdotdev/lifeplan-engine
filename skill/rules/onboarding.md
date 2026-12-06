# Onboarding interview

Run when `profile.md` or `commitments.md` are missing or contain `TODO`. Goal: fill them in
with as few questions as possible. Ask **one short question at a time**, offer a sensible default
for each, and accept "skip" / "default". Never block the user on an answer.

1. Sleep: "What time do you wake up and go to bed?" (default 07:00 / 23:00; min sleep 7 h)
2. Places: "Where do you usually go during the week, and how long does each trip from home take?"
   -> `home_location`, `travel_minutes` (`A~B`), `default_travel_minutes` (default 20)
3. Fixed things: "What happens at the same time every week (classes, work, standing meetings)?"
   -> `commitments.md` lines, tier ANCHOR, with `location` and `travel` (minutes each way).
   Then ask once: "Does anything change by week or month (1st/3rd Sundays, alternating weeks, term dates, holidays, one-off appointments)?"
   -> `nth`, `weeks`, `every`+`anchor`, `from`/`until`, `except`, `on`, `off` lines, and `unless` when one replaces another.
   Never fall back to typing recurring items into daily notes.
4. Energy: "When are you sharpest: morning, afternoon, evening?" -> `energy_peak`
5. Habits: "Meals, gym or exercise days?" -> `meals`, `gym_days`, flexible blocks
6. Hard limits: "Anything I must never schedule (days off, quiet evenings)?" -> prose under `## Hard limits`
7. Preferences: "How do you like to be nudged: quiet or chatty?" -> `config.md` (`nudge_lead_minutes`, quiet hours)

After the interview: show the filled `profile.md` and `commitments.md` in a few lines, ask "look right?", then
run `validate.py VAULT --commitments`, generate today's note from the commitments and run the validator.
Personal details stay in the user's private vault. Never write them into the engine repo.

## Goals (after profile and commitments)
Ask once: "Is there something big you want steady time for each week (a business, a thesis, a skill)?" For each: a name, roughly how many
hours a week, which days and times of day suit it, and an outcome or first milestone with a rough date. Write it to `goals.md` (see
`rules/goals.md`), run `validate.py VAULT`, then offer to run the first weekly plan. Never invent targets: if they are unsure, suggest 3-5
hours a week and say it can change.

## Learning and coaching (offer once, at the end)
After the plan basics, say in two sentences that the engine can learn how they work (when they work best, what overruns and why) and can gently flag patterns like a task that keeps slipping, that it only records categories and numbers in their own vault, only ever proposes, and can be switched off or deleted any time. Ask yes/no for learning and for coaching separately; on a yes run `scripts/lifeplan learn on` / `coach on`. Never default either to on. Details: `learning.md`.
