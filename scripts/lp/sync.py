"""`scripts/lifeplan sync`: an explicit, opt-in push of the PRIVATE VAULT repo (so a phone can pull it).

Safety rules (each pinned by tests/unit/test_sync.py):
- Does nothing unless config.md says `sync: git`. The default is `off`.
- Only ever runs git inside the vault. It never pushes, commits or stages the engine submodule (pathspec-excluded).
- Refuses to push to a remote that looks like the engine, and never forces (no --force, no history rewrite).
- Validates the notes and runs the leak-check first; a failure stops before anything is committed.
- Publishes a second branch (`sync_mobile_branch`, default `mobile`) holding the same files minus the engine submodule,
  because git on iOS (isomorphic-git) cannot handle submodules. It is a plain fast-forward branch.
"""
import argparse
import datetime as dt
import os
import subprocess
import sys
import tempfile

from .model import Vault

FORCE_ADD = ("calendar/*.ics", "Today.md", "Upcoming.md")   # generated, git-ignored by default, but the phone reads them


class SyncError(RuntimeError):
    pass


def _git(root, *args, check=True, env=None, input=None):
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, env=env, input=input)
    if check and r.returncode != 0:
        raise SyncError(f"git {' '.join(args)} failed: {(r.stderr or r.stdout).strip()}")
    return r


def _out(root, *args, **kw):
    return _git(root, *args, **kw).stdout.strip()


def _opted_in(v):
    return str(v.config.get("sync", "off")).strip().lower() == "git"


def preflight(v):
    """Return (branch, remote_url). Raises SyncError with a plain-language reason."""
    root = v.root
    if not _opted_in(v):
        raise SyncError("sync is off. To turn it on (pushes this vault to its own private git remote when you run `sync`), "
                        "set `sync: git` in config.md.")
    top = _git(root, "rev-parse", "--show-toplevel", check=False)
    if top.returncode != 0 or os.path.realpath(top.stdout.strip()) != os.path.realpath(root):
        raise SyncError("this vault folder is not the root of its own git repository, so there is nothing to sync.")
    branch = _out(root, "symbolic-ref", "--short", "-q", "HEAD", check=False)
    if not branch:
        raise SyncError("git is on a detached HEAD; check out a branch first.")
    url = _out(root, "remote", "get-url", "origin", check=False)
    if not url:
        raise SyncError("no `origin` remote. Create a PRIVATE repo for the vault and run: git remote add origin <url>")
    # every URL a push can actually go to (a separate pushurl, or several), not just the fetch URL
    urls = [url] + [u for u in _out(root, "remote", "get-url", "--push", "--all", "origin", check=False).splitlines() if u.strip()]
    for u in urls:
        if "lifeplan-engine" in u.lower():
            raise SyncError(f"origin ({u}) looks like the public engine repo. The vault must never be pushed there.")
    eng = v.config.get("engine_path", "engine")
    eng_dir = os.path.join(root, eng if isinstance(eng, str) else "engine")
    if os.path.isdir(os.path.join(eng_dir, ".git")) or os.path.isfile(os.path.join(eng_dir, ".git")):
        eurl = _out(eng_dir, "remote", "get-url", "origin", check=False)
        norm = lambda x: x.rstrip("/").removesuffix(".git")
        if eurl and any(norm(eurl) == norm(u) for u in urls):
            raise SyncError("origin is the same repository as the engine's remote. Refusing.")
    return branch, url


def _checks(v, run_checks):
    if not run_checks:
        return
    from . import cli
    if cli.cmd_validate([v.root, "--commitments"]) != 0:
        raise SyncError("the notes do not validate; fix them first (nothing was committed or pushed).")
    engine_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    args = [engine_root]
    prof = os.path.join(v.root, "profile.md")
    if os.path.exists(prof):
        args += ["--profile", prof]
    if cli.cmd_leak(args) != 0:
        raise SyncError("the leak-check failed; nothing was committed or pushed.")


def _stage(v):
    root = v.root
    eng = v.config.get("engine_path", "engine")
    eng = eng if isinstance(eng, str) and eng else "engine"
    _git(root, "add", "-A", "--", ".", f":(exclude){eng}")
    if _out(root, "diff", "--cached", "--name-only", "--", eng):
        raise SyncError(f"changes under `{eng}/` are already staged (an engine update?). Commit that separately and deliberately, "
                        f"or unstage it (git restore --staged {eng}); sync never commits the engine.")
    extra = [x for x in (v.config.get("dashboard", "Today.md"), v.config.get("upcoming", "Upcoming.md"))
             if isinstance(x, str) and x.lower() not in ("off", "false", "no") and not x.startswith("TODO")]
    for pat in dict.fromkeys(FORCE_ADD + tuple(extra)):
        # -f because they are git-ignored by default; harmless when nothing matches
        _git(root, "add", "-f", "--ignore-errors", "--", pat, check=False)


def _rebase_if_behind(root, branch, remote_ref):
    _git(root, "fetch", "origin", branch, check=False)
    if _git(root, "rev-parse", "--verify", "-q", remote_ref, check=False).returncode != 0:
        return False
    if _git(root, "merge-base", "--is-ancestor", remote_ref, "HEAD", check=False).returncode == 0:
        return False
    r = _git(root, "rebase", remote_ref, check=False)
    if r.returncode != 0:
        _git(root, "rebase", "--abort", check=False)
        raise SyncError("the remote has changes that conflict with yours (probably an edit made on the phone). "
                        "Nothing was pushed and your files are untouched; resolve with git by hand.")
    return True


def _mobile_commit(v, branch):
    """Commit (or reuse) a tree identical to HEAD minus the engine submodule and .gitmodules. Returns the sha to push, or None."""
    root = v.root
    mb = str(v.config.get("sync_mobile_branch", "mobile") or "").strip()
    if not mb or mb.lower() in ("off", "false", "no", branch):
        return None, None
    eng = v.config.get("engine_path", "engine")
    eng = eng if isinstance(eng, str) and eng else "engine"
    idx = os.path.join(tempfile.mkdtemp(prefix="lp-sync-"), "index")
    env = dict(os.environ, GIT_INDEX_FILE=idx)
    _git(root, "read-tree", "HEAD", env=env)
    _git(root, "rm", "--cached", "-r", "-q", "--ignore-unmatch", "--", eng, ".gitmodules", env=env)
    tree = _out(root, "write-tree", env=env)
    parent = None
    _git(root, "fetch", "origin", mb, check=False)
    if _git(root, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{mb}", check=False).returncode == 0:
        parent = _out(root, "rev-parse", f"refs/remotes/origin/{mb}")
        if _out(root, "rev-parse", f"{parent}^{{tree}}") == tree:
            return mb, None                                   # already identical
    head = _out(root, "rev-parse", "--short", "HEAD")
    args = ["commit-tree", tree, "-m", f"mobile copy of {branch} @ {head} (no engine submodule)"]
    if parent:
        args[2:2] = ["-p", parent]
    return mb, _out(root, *args)


def run(v, dry_run=False, message=None, run_checks=True, push=True):
    branch, url = preflight(v)
    root = v.root
    print(f"sync: vault -> {url} (branch {branch})")
    if not dry_run:
        from . import cli
        cli._refresh_calendar(v)
    _checks(v, run_checks)
    if dry_run:
        pend = _out(root, "status", "--porcelain", "--", ".", f":(exclude){v.config.get('engine_path', 'engine')}")
        print("dry run. Uncommitted changes that would be committed:\n" + (pend or "  (none)"))
        print("Nothing was committed or pushed.")
        return 0
    _stage(v)
    if _git(root, "diff", "--cached", "--quiet", check=False).returncode != 0:
        msg = message or f"Sync {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}"
        _git(root, "commit", "-m", msg)
        print("committed:", msg)
    else:
        print("nothing new to commit")
    if _rebase_if_behind(root, branch, f"refs/remotes/origin/{branch}"):
        print("brought in newer remote commits first; checking the combined result")
        _checks(v, run_checks)           # two valid plans can merge into an invalid one
    mb, sha = _mobile_commit(v, branch)
    if not push:
        print("pushing skipped (--no-push).")
        return 0
    nosub = ["-c", "push.recurseSubmodules=no"]
    r = _git(root, *nosub, "push", "-u", "origin", f"HEAD:refs/heads/{branch}", check=False)
    if r.returncode != 0:
        raise SyncError("push failed (no force is ever used): " + (r.stderr or r.stdout).strip())
    print(f"pushed {branch}")
    if sha:
        r = _git(root, *nosub, "push", "origin", f"{sha}:refs/heads/{mb}", check=False)
        if r.returncode != 0:
            raise SyncError(f"pushed {branch}, but the phone branch `{mb}` failed: " + (r.stderr or r.stdout).strip())
        print(f"pushed {mb} (the branch the phone follows: same files, no engine submodule)")
    elif mb:
        print(f"{mb} already up to date")
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="sync", description="Push this private vault to its git remote so your phone can pull it (opt-in: config.md `sync: git`).")
    ap.add_argument("vault")
    ap.add_argument("--dry-run", action="store_true", help="show what would be committed; change nothing")
    ap.add_argument("-m", "--message", help="commit message")
    ap.add_argument("--no-push", action="store_true", help="commit and build the phone branch locally only")
    ap.add_argument("--skip-checks", action="store_true", help="skip validate + leak-check (not recommended)")
    a = ap.parse_args(argv)
    try:
        return run(Vault(a.vault), a.dry_run, a.message, not a.skip_checks, not a.no_push)
    except SyncError as e:
        print(f"sync: {e}", file=sys.stderr)
        return 1
