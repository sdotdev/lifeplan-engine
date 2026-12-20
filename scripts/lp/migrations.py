"""Versioned, non-destructive upgrades of a vault's files, plus the report that `scripts/lifeplan update` prints.

A vault records `schema_version: N` in config.md (absent = a vault from before versioning = 1). Each migration N moves a
vault from N-1 to N by *adding* fields/files/defaults; it never deletes or rewrites personal content. Before anything is
written, the files about to change are copied to `.lifeplan/backups/<stamp>/` with a manifest, so `--rollback` can undo it.

To add a migration (AGENTS.md): write `_mN`, register it in MIGRATIONS, bump SCHEMA_VERSION, add a CHANGELOG.md section.
"""
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys

from .util import split_frontmatter

SCHEMA_VERSION = 11
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
WRAPPER_TEMPLATE = os.path.join(ROOT, "templates", "vault", "lifeplan")
# sha256 of every wrapper this engine has ever shipped to vaults (safe to replace automatically)
KNOWN_OLD_WRAPPERS = {
    "9b3b2c523ed39ded7c093a3612ee5915576de7c9e2f01af093ce185ed06ad8a6",
    "593c123094e61314b731bedbb3caf04f29a12d9feeab8d892771139075ee2ed7",
    "293ffadb2a3d63001ec94ece7f974fdd8653102daff1dae318d1021b263b782b",
    "69ed31639770c9c8611baaaea8ce7d35bafa6a65ead35b54c3fd7d3e8b26c8b2",
    "91db2d444539d375a43615acb3c5bb246ad4a17112cfdf046702113ef84ef21f",
}


class UpgradeError(RuntimeError):
    pass


class Ctx:
    """A vault with an in-memory overlay so later migrations see earlier ones' edits."""

    def __init__(self, root, today):
        self.root, self.today = root, today
        self.edits, self.created, self.notes = {}, {}, []

    def path(self, rel):
        return os.path.join(self.root, rel)

    def exists(self, rel):
        return rel in self.edits or rel in self.created or os.path.exists(self.path(rel))

    def read(self, rel):
        if rel in self.edits:
            return self.edits[rel]
        if rel in self.created:
            return self.created[rel]
        with open(self.path(rel), encoding="utf-8", newline="") as f:
            return f.read()

    def write(self, rel, text):
        if rel in self.created or not os.path.exists(self.path(rel)):
            self.created[rel] = text
        else:
            self.edits[rel] = text

    def note(self, msg):
        self.notes.append(msg)


class Step:
    def __init__(self, version, title, actions, attention):
        self.version, self.title, self.actions, self.attention = version, title, actions, attention


def set_frontmatter_line(text, key, line):
    """Insert `line` (a full `key: value  # comment` line) into the frontmatter if `key` is absent. Text is otherwise untouched."""
    m = re.match(r"^---\r?\n(.*?\r?\n)---(\r?\n|$)", text, re.S)
    nl = "\r\n" if "\r\n" in text[:200] else "\n"
    if not m:
        return f"---{nl}{line}{nl}---{nl}{nl}" + text
    body = m.group(1)
    if re.search(rf"^{re.escape(key)}\s*:", body, re.M):
        return text
    return text[:m.end(1)] + line + nl + text[m.end(1):]


# ------------------------------------------------------------------ migrations
def _m2(c):
    """Recurrence/travel release. No location now means 'at home'; keep the old meaning for notes still to come."""
    changed = 0
    ddir = c.path("daily")
    if os.path.isdir(ddir):
        for fn in sorted(os.listdir(ddir)):
            mm = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\.md", fn)
            if not mm or dt.date.fromisoformat(mm.group(1)) < c.today:
                continue
            rel = f"daily/{fn}"
            text, out, touched = c.read(rel), [], False
            for ln in text.split("\n"):
                if re.match(r"^- \d{1,2}:\d{2}-\d{1,2}:\d{2} \| ", ln) and " location=" not in ln and "category=sleep" not in ln:
                    ln = ln.rstrip("\r") + " | location=any" + ("\r" if ln.endswith("\r") else "")
                    touched, changed = True, changed + 1
                out.append(ln)
            if touched:
                c.write(rel, "\n".join(out))
    attention = []
    if changed:
        c.note(f"added location=any to {changed} location-less block(s) in today's and future daily notes (keeps their old behaviour)")
    if c.exists("commitments.md"):
        from .recurrence import parse_commitments
        commits, _, _ = parse_commitments(c.read("commitments.md"))
        nol = sorted({x.title for x in commits if x.kind == "fixed" and not x.kv.get("location") and not x.title.upper().startswith("TODO")})
        if nol:
            attention.append("These commitments have no `location`, so they now count as at home (no travel): " + ", ".join(nol[:8]) +
                             (" ..." if len(nol) > 8 else "") + ". Add `location=...` (and `travel=N`) to any that are away from home.")
    return attention


def _m3(c):
    attention = []
    if not c.exists("goals.md"):
        with open(os.path.join(ROOT, "templates", "goals.md"), encoding="utf-8") as f:
            c.write("goals.md", f.read())
        c.note("created goals.md (placeholder; add your goals or tell Claude about them)")
    if c.exists("config.md"):
        new = set_frontmatter_line(c.read("config.md"), "calendar_ics",
                                   "calendar_ics: calendar/lifeplan.ics   # rewritten after every applied change; Obsidian's Full Calendar plugin reads it")
        if new != c.read("config.md"):
            c.write("config.md", new)
            c.note("added calendar_ics to config.md")
    attention.append("For the visual calendar in Obsidian: install the community plugin 'Full Calendar Remastered' and add an ICS (local) source "
                     "pointing at calendar/lifeplan.ics (steps in the vault README). Then run `scripts/lifeplan calendar` once.")
    return attention


def _m4(c):
    if c.exists("profile.md"):
        text = c.read("profile.md")
        if "wellbeing" not in text and "max_continuous_minutes" not in text:
            block = ("# rest and recovery (defaults shown, all optional; see engine/skill/rules/wellbeing.md)\n"
                     "# wellbeing: on   max_continuous_minutes: 120   break_minutes: 10   min_downtime_minutes: 90\n"
                     "# evening_hard_stop: \"21:00\"   heavy_day_minutes: 480   max_week_minutes: 3000   max_booked_percent: 85")
            m = re.match(r"^---\r?\n(.*?\r?\n)---(\r?\n|$)", text, re.S)
            if m:
                c.write("profile.md", text[:m.end(1)] + block + "\n" + text[m.end(1):])
                c.note("added commented rest-and-recovery settings to profile.md (defaults already apply)")
    return ["Rest and recovery checks are now on with moderate defaults (warnings and proposals only). "
            "Put `crunch: true` in a day's frontmatter for a day you deliberately want busy, or set `wellbeing: off` in profile.md."]


def _m5(c):
    """Versioning + update command: refresh the vault wrapper when it is a known earlier engine-shipped version."""
    attention = []
    rel = "scripts/lifeplan"
    if os.path.exists(c.path(rel)) and os.path.exists(WRAPPER_TEMPLATE):
        with open(c.path(rel), "rb") as f:
            cur = f.read()
        with open(WRAPPER_TEMPLATE, "rb") as f:
            new = f.read()
        h = hashlib.sha256(cur).hexdigest()
        if cur == new:
            pass
        elif h in KNOWN_OLD_WRAPPERS:
            c.write(rel, new.decode("utf-8"))
            c.note("refreshed scripts/lifeplan (the vault wrapper) to the current engine version")
        else:
            attention.append("scripts/lifeplan was customised, so I left it alone. Compare it with engine/templates/vault/lifeplan "
                             "and copy it over to get new commands directly (engine commands still work via `python3 engine/scripts/lifeplan.py <command> .`).")
    return attention


def _m6(c):
    """Nesting and improvement proposals add no files: existing notes stay valid. (The stamp is written by plan().)"""
    return []


SNIPPET_REL = ".obsidian/snippets/lifeplan-calendar.css"


def _m7(c):
    """A calmer calendar: the CSS snippet, git-ignoring the generated Today.md, and what to click in Obsidian."""
    att = []
    if not c.exists(SNIPPET_REL):
        with open(os.path.join(ROOT, "templates", "obsidian", "lifeplan-calendar.css"), encoding="utf-8") as f:
            c.write(SNIPPET_REL, f.read())
        c.note("added the calmer-calendar CSS snippet (.obsidian/snippets/lifeplan-calendar.css)")
    if c.exists(".gitignore"):
        gi = c.read(".gitignore")
        add = [l for l in ("Today.md", "!.obsidian/snippets/", "!.obsidian/snippets/lifeplan-calendar.css") if l not in gi.split("\n")]
        if add:
            nl = "\r\n" if "\r\n" in gi else "\n"
            c.write(".gitignore", gi.rstrip("\r\n") + nl + "# lifeplan: generated overview note; keep the calendar snippet" + nl + nl.join(add) + nl)
            c.note("updated .gitignore (Today.md is generated; the calendar snippet is kept)")
    att.append("Calmer calendar: in Obsidian > Full Calendar, replace the single lifeplan.ics source with the five lanes "
               "calendar/lifeplan-fixed.ics, -flexible.ics, -focus.ics, -rest.ics, -quiet.ics, each with its own colour "
               "(suggested: slate #6B7A90, blue #6FA8DC, violet #8B5CF6, green #7BC8A4, grey #B0B5BC). Run `scripts/lifeplan calendar` first. "
               "Then Settings > Appearance > CSS snippets > switch on 'lifeplan-calendar'. `Today.md` is the one-screen overview (now/next, what matters).")
    return att


def _m8(c):
    """The learning and coaching layer: adds learning.md (OFF until the person says yes) and keeps generated data out of git."""
    att = []
    if not c.exists("learning.md"):
        with open(os.path.join(ROOT, "templates", "learning.md"), encoding="utf-8") as f:
            c.write("learning.md", f.read())
        c.note("created learning.md: the one place that controls learning and coaching (both are OFF until you say yes)")
    if c.exists(".gitignore"):
        gi = c.read(".gitignore")
        add = [l for l in ("learning/ledger/", ".lifeplan/learning-state.json") if l not in gi.split("\n")]
        if add:
            nl = "\r\n" if "\r\n" in gi else "\n"
            c.write(".gitignore", gi.rstrip("\r\n") + nl + "# lifeplan: the learning ledger is derived from your notes and personal; keep it out of git" + nl + nl.join(add) + nl)
            c.note("updated .gitignore (the learning ledger and its state stay local)")
    att.append("Learning and coaching are available but OFF. Read learning.md (what is collected and why), then say yes with "
               "`scripts/lifeplan learn on` and/or `scripts/lifeplan coach on`. Nothing is recorded before that, and nothing ever changes your plan "
               "without you approving a specific proposal.")
    return att


def _m9(c):
    """Phone sync over git: adds `sync: off` and `sync_mobile_branch` to config.md. Nothing is pushed until the person sets `sync: git`."""
    if not c.exists("config.md"):
        return []
    text = c.read("config.md")
    nl = "\r\n" if "\r\n" in text[:300] else "\n"
    new = set_frontmatter_line(text, "sync", "sync: off                    # off | git. `scripts/lifeplan sync` pushes this private vault to its own git remote (never the engine)")
    new = set_frontmatter_line(new, "sync_mobile_branch", "sync_mobile_branch: mobile   # branch for the phone: same files without the engine submodule (empty = none)")
    new = set_frontmatter_line(new, "upcoming_days", "upcoming_days: 7            # how many days ahead Upcoming.md shows (1-31)")
    new = set_frontmatter_line(new, "upcoming", "upcoming: Upcoming.md       # the look-ahead note, refreshed with Today.md; `upcoming: off` disables")
    if new != text:
        c.write("config.md", new)
        c.note("added `sync: off`, `sync_mobile_branch: mobile`, `upcoming_days: 7` and `upcoming: Upcoming.md` to config.md (nothing is pushed until you set `sync: git`)")
    if c.exists(".gitignore"):
        gi = c.read(".gitignore")
        if "Upcoming.md" not in gi.split("\n"):
            gnl = "\r\n" if "\r\n" in gi else "\n"
            c.write(".gitignore", gi.rstrip("\r\n") + gnl + "# lifeplan: generated look-ahead note" + gnl + "Upcoming.md" + gnl)
            c.note("updated .gitignore (Upcoming.md is generated)")
    return ["New: `Upcoming.md` (or `scripts/lifeplan upcoming --days N`) shows the next 7 days at a glance; change `upcoming_days` in config.md.",
            "Phone sync is available but OFF. To read your vault in Obsidian on a phone through git, create a PRIVATE git remote for the vault, "
            "set `sync: git` in config.md, then run `scripts/lifeplan sync` after planning. See engine/skill/rules/sync.md and the vault's MOBILE.md."]


def _m10(c):
    """Hard deadlines on blocks (`due=`). Nothing to change in the vault: it only acts on blocks that carry `due=`."""
    return ["New: a planned block can carry a hard deadline, e.g. `- 10:00-11:00 | Renew passport | due=2026-12-12`. "
            "Its day is only the plan: rescheduling and carry-over move it freely but never past `due`, "
            "a block planned after its deadline is flagged, and a task that keeps slipping toward its deadline is raised sooner. Nothing changes unless you add `due=`."]


def _m11(c):
    """`reset` event and `min=` / `must=` on blocks. Nothing to change in the vault: they only act where used."""
    return ["New: say \"reset the rest of today\" (or \"I'm behind\") and a block that was due but never started goes back into the rest of today from now, "
            "with no failure marked and no approval needed when the shifts are small. A block can carry `min=20` (the shortest version worth doing, used when the full length no longer fits) "
            "and `must=yes` (re-placed first). Nothing changes unless you use them."]


MIGRATIONS = {
    2: ("Rich recurrence and travel both ways", _m2),
    3: ("Goals, week planning and the Obsidian calendar", _m3),
    4: ("Rest and recovery", _m4),
    5: ("Update command and versioning", _m5),
    6: ("Nested blocks and improvement proposals", _m6),
    7: ("A calmer calendar and a Today overview", _m7),
    8: ("Learning and coaching", _m8),
    9: ("Phone sync over git", _m9),
    10: ("Hard deadlines on blocks", _m10),
    11: ("Reset the rest of today; minimum versions", _m11),
}


# ------------------------------------------------------------------ versions and changelog
def read_version(root):
    p = os.path.join(root, "config.md")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            v = split_frontmatter(f.read())[0].get("schema_version")
        if str(v).isdigit():
            return int(v)
    return 1


def changelog_since(version):
    """[(n, heading, [lines])] for CHANGELOG.md sections newer than `version`, oldest first."""
    path = os.path.join(ROOT, "CHANGELOG.md")
    if not os.path.exists(path):
        return []
    out, cur = [], None
    for ln in open(path, encoding="utf-8").read().split("\n"):
        m = re.match(r"^## (\d+) - (.*)$", ln)
        if m:
            cur = (int(m.group(1)), m.group(2), [])
            out.append(cur)
        elif cur and ln.strip():
            cur[2].append(ln)
    return sorted((x for x in out if x[0] > version), key=lambda x: x[0])


def is_vault(root):
    return os.path.isfile(os.path.join(root, "profile.md"))


# ------------------------------------------------------------------ plan / apply / rollback
def plan(root, today=None):
    if not is_vault(root):
        raise UpgradeError(f"{root} does not look like a lifeplan vault (no profile.md)")
    today = today or dt.date.today()
    cur = read_version(root)
    if cur > SCHEMA_VERSION:
        raise UpgradeError(f"this vault is schema v{cur} but the engine only knows v{SCHEMA_VERSION}: update the engine first "
                           "(`scripts/lifeplan update`), do not downgrade the engine")
    c = Ctx(root, today)
    steps = []
    for n in range(cur + 1, SCHEMA_VERSION + 1):
        title, fn = MIGRATIONS[n]
        before = (set(c.edits) | set(c.created), len(c.notes))
        attention = fn(c) or []
        steps.append(Step(n, title, c.notes[before[1]:], attention))
    stamp = f"schema_version: {SCHEMA_VERSION}   # managed by `scripts/lifeplan update`; do not lower"
    base = c.read("config.md") if c.exists("config.md") else "---\ntype: config\n---\n"
    new = (re.sub(r"^schema_version\s*:.*$", stamp, base, flags=re.M) if re.search(r"^schema_version\s*:", base, re.M)
           else set_frontmatter_line(base, "schema_version", stamp))
    if new != base or not c.exists("config.md"):
        c.write("config.md", new)
    return cur, steps, c


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def apply(root, c, cur, stamp=None):
    """Back up what will change, then write. Returns the backup dir (or None if nothing changes)."""
    if not c.edits and not c.created:
        return None
    stamp = stamp or dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    bdir = os.path.join(root, ".lifeplan", "backups", stamp)
    n = 2
    while os.path.exists(bdir):
        bdir = os.path.join(root, ".lifeplan", "backups", f"{stamp}-{n}")
        n += 1
    os.makedirs(bdir)
    for rel in c.edits:
        dest = os.path.join(bdir, "files", rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(c.path(rel), dest)
    manifest = {"stamp": os.path.basename(bdir), "from": cur, "to": SCHEMA_VERSION, "modified": sorted(c.edits),
                "created": {rel: _sha(t) for rel, t in c.created.items()}}
    with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)
    for rel, text in list(c.edits.items()) + list(c.created.items()):
        p = c.path(rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        mode = os.stat(p).st_mode if os.path.exists(p) else None
        tmp = p + ".lp-tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if mode is not None:
            os.chmod(tmp, mode | (0o111 if rel.startswith("scripts/") else 0))
        elif rel.startswith("scripts/"):
            os.chmod(tmp, 0o755)
        os.replace(tmp, p)           # atomic: a running shell script keeps its old inode
    return bdir


def backups(root):
    d = os.path.join(root, ".lifeplan", "backups")
    return sorted(x for x in os.listdir(d)) if os.path.isdir(d) else []


def rollback(root, stamp=None):
    names = backups(root)
    if not names:
        raise UpgradeError("no upgrade backups found in .lifeplan/backups/")
    stamp = stamp or names[-1]
    bdir = os.path.join(root, ".lifeplan", "backups", stamp)
    if not os.path.isdir(bdir):
        raise UpgradeError(f"no backup named {stamp} (have: {', '.join(names)})")
    with open(os.path.join(bdir, "manifest.json"), encoding="utf-8") as f:
        m = json.load(f)
    restored, removed, kept = [], [], []
    for rel in m["modified"]:
        src = os.path.join(bdir, "files", rel)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(root, rel))
            restored.append(rel)
    for rel, sha in m["created"].items():
        p = os.path.join(root, rel)
        if os.path.exists(p):
            with open(p, encoding="utf-8", newline="") as f:
                if _sha(f.read()) == sha:
                    os.remove(p)
                    removed.append(rel)
                else:
                    kept.append(rel)       # you edited it since: never delete your work
    return stamp, restored, removed, kept


# ------------------------------------------------------------------ the report
def run(root, check=False, today=None, out=print):
    """Plan (and unless `check`, apply) the upgrade; run the validator and wellbeing check; print a short report. Returns 0/1."""
    cur, steps, c = plan(root, today)
    out(f"Vault schema v{cur}; engine supports v{SCHEMA_VERSION}.")
    from . import improve as I
    news = changelog_since(cur)
    if not news:
        out("Already up to date: nothing new since your version.")
    else:
        out("What's new since your version:")
        for n, head, lines in news:
            out(f"  v{n}: {head}")
            for ln in lines:
                out("    " + ln.strip())
    changes = [(s.version, note) for s in steps for note in s.actions]
    if not check:
        bdir = apply(root, c, cur)
    if changes or c.edits or c.created:
        out(("Would change" if check else "Changed") + (":" if changes else ": (version stamp only)"))
        for v, note in changes:
            out(f"  * v{v}: {note}")
        if not check and bdir:
            out(f"  backup of the original files: {os.path.relpath(bdir, root)}  (undo with `scripts/lifeplan update --rollback`)")
    attention = [(s.version, a) for s in steps for a in s.attention]
    if attention:
        out("Needs your attention:")
        for v, a in attention:
            out(f"  - (v{v}) {a}")
    if check:
        out("Nothing was changed (--check).")
        _proposals(root, today, cur, out)
        return 0
    # checks on the upgraded vault
    from .validate import has_errors, validate_commitments, validate_vault
    from .lint import lint_vault
    from .model import Vault
    from . import goals as G
    from . import wellbeing as W
    errs = []
    for path, issues in validate_vault(root).items():
        errs += [f"{os.path.relpath(path, root)}: {i}" for i in issues if i.level == "error"]
    errs += [str(i) for i in lint_vault(root) if i.level == "error"]
    errs += [str(i) for i in validate_commitments(root, today or dt.date.today(), 120) if i.level == "error"]
    v = Vault(root)
    errs += [f"goals.md: {m}" for l, _, m in G.lint_goals(v) if l == "error"]
    out("Checks after upgrading: " + ("all clean." if not errs else f"{len(errs)} problem(s):"))
    for e in errs[:10]:
        out("  - " + e)
    day = v.load_day(today or dt.date.today())
    warns = W.check_day(day, v.profile_for(today or dt.date.today(), day))
    if warns:
        out("Recovery warnings for today (just information):")
        for w in warns[:5]:
            out(f"  - {w.msg}")
    _proposals(root, today, cur, out)
    return 1 if errs else 0


def _proposals(root, today, cur, out):
    from . import improve as I
    try:
        I.run(root, today, out=out, since=cur)
    except Exception as e:      # proposals are a bonus: never let a detector break an upgrade
        out(f"(could not scan for improvements: {e})")
