# Phone sync over git (opt-in)

Trigger phrases: "sync my vault", "push my plan", "get it on my phone", "why is my phone out of date".

The vault is a private git repo. A phone running Obsidian (with the obsidian-git community plugin) can pull it, so the plan is readable
there even when the laptop is off. Sync is **pull-based on the phone** (a short delay, not instant) and **one-way in practice**: plan on the
laptop, read on the phone.

## Rules for you
1. Only act when `config.md` has `sync: git`. If it says `off`, never push; explain how to turn it on and let the person decide.
2. Run `scripts/lifeplan sync` (add `--dry-run` to preview). It refreshes the calendar and `Today.md`, validates the notes, runs the leak-check, commits
   the vault, rebases onto newer remote commits if any, and pushes the vault branch plus the phone branch. Never push any other way.
3. Never push, commit or stage `engine/`, never force-push, never rewrite history, never add a remote that is the public engine repo.
   The command refuses all of these; do not work around a refusal, report it.
4. Run it once at the end of a planning/re-planning/update session, not after every edit. If it fails, say why in one line and leave the files alone.
5. Generated files the phone needs (`calendar/*.ics`, `Today.md`, `Upcoming.md`) are git-ignored by default; `sync` force-adds them. That is intended.

## The phone branch
iOS git (isomorphic-git) cannot handle submodules. `sync` therefore also publishes `sync_mobile_branch` (default `mobile`): the same files as the
vault branch minus the `engine/` submodule and `.gitmodules`, as a plain fast-forward branch. The phone clones and pulls that branch.

## Conflicts
If someone edited on the phone and the laptop also changed the same file, `sync` stops with nothing pushed and nothing lost; resolve with git by hand.
Edit on the laptop (through the planner), not on the phone.
