---
type: profile
name: TODO
wake: TODO              # e.g. "07:00"
sleep: TODO             # e.g. "23:00"
min_sleep_hours: 7
home_location: Home
default_travel_minutes: 20
morning_buffer_minutes: 60
travel_minutes:         # symmetric pairs, minutes. Example: Home~Campus: 25
  Home~TODO: 0
energy_peak: TODO       # e.g. [morning]
# optional: energy_high: "09:00-12:00"   energy_low: "14:00-15:30"   peak_hours: "07:30-09:30" (then `Home~Campus: 25/40`)
meals: TODO             # e.g. breakfast, lunch, dinner
# optional rest and recovery settings (defaults shown; see skill/rules/wellbeing.md)
# wellbeing: on   max_continuous_minutes: 120   break_minutes: 10   min_downtime_minutes: 90
# evening_hard_stop: "21:00"   heavy_day_minutes: 480   max_week_minutes: 3000   max_booked_percent: 85
gym_days: TODO          # e.g. [Mon, Wed, Fri]
---

# Profile

Fill this in by talking to the assistant (see skill/rules/onboarding.md) or edit by hand.

## Hard limits
- TODO (things that must never be scheduled)

## Preferences
- TODO
