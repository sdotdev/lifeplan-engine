import os
import subprocess
import tempfile
import unittest
from helpers import fake_vault
from lp import sync
from lp.model import Vault


def git(root, *a):
    return subprocess.run(["git", "-C", root, *a], capture_output=True, text=True, check=True).stdout.strip()


def make(sync_value="git", engine=True):
    """A fictional vault that is its own git repo, with a bare 'remote' and a fake engine submodule-like folder."""
    v = fake_vault()
    cfg = os.path.join(v, "config.md")
    txt = open(cfg).read() if os.path.exists(cfg) else "---\ntype: config\n---\n"
    txt = txt.replace("---\n", f"---\nsync: {sync_value}\n", 1)
    open(cfg, "w").write(txt)
    remote = tempfile.mkdtemp(prefix="lp-remote-")
    subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", v], check=True)
    for k, val in (("user.email", "t@example.com"), ("user.name", "Tester")):
        git(v, "config", k, val)
    git(v, "config", "commit.gpgsign", "false")
    git(v, "remote", "add", "origin", remote)
    if engine:  # stand-in for the submodule: a gitlink-like folder that must never be staged by sync
        os.makedirs(os.path.join(v, "engine"))
        open(os.path.join(v, "engine", "x.txt"), "w").write("x")
    open(os.path.join(v, ".gitignore"), "w").write("*.ics\nToday.md\n")
    git(v, "add", "-A")
    git(v, "commit", "-qm", "init")
    return v, remote


def run(v, **kw):
    kw.setdefault("run_checks", False)
    return sync.run(Vault(v), **kw)


class SyncTests(unittest.TestCase):
    def test_off_by_default_refuses_and_pushes_nothing(self):
        v, remote = make("off")
        with self.assertRaises(sync.SyncError):
            run(v)
        self.assertEqual(git(remote, "branch", "--list"), "")

    def test_pushes_vault_branch_and_force_adds_generated_files(self):
        v, remote = make()
        os.makedirs(os.path.join(v, "calendar"))
        open(os.path.join(v, "calendar", "lifeplan.ics"), "w").write("BEGIN:VCALENDAR\n")
        open(os.path.join(v, "Today.md"), "w").write("today\n")
        open(os.path.join(v, "notes.md"), "w").write("hello\n")
        run(v)
        files = git(remote, "ls-tree", "-r", "--name-only", "main").split("\n")
        for f in ("notes.md", "calendar/lifeplan.ics", "Today.md"):
            self.assertIn(f, files)

    def test_engine_folder_is_never_staged(self):
        v, remote = make()
        open(os.path.join(v, "engine", "x.txt"), "w").write("changed")
        open(os.path.join(v, "notes.md"), "w").write("hello\n")
        run(v)
        self.assertEqual(git(v, "diff", "--name-only"), "engine/x.txt")   # still an unstaged local change
        self.assertNotIn("engine/x.txt", git(remote, "diff", "--name-only", "main~1", "main"))

    def test_mobile_branch_has_no_engine_or_gitmodules_and_fast_forwards(self):
        v, remote = make()
        open(os.path.join(v, ".gitmodules"), "w").write("[submodule \"engine\"]\n\tpath = engine\n\turl = ../x\n")
        open(os.path.join(v, "notes.md"), "w").write("one\n")
        run(v)
        files = git(remote, "ls-tree", "-r", "--name-only", "mobile").split("\n")
        self.assertIn("notes.md", files)
        self.assertFalse([f for f in files if f.startswith("engine") or f == ".gitmodules"])
        self.assertIn(".gitmodules", git(remote, "ls-tree", "-r", "--name-only", "main"))
        first = git(remote, "rev-parse", "mobile")
        run(v)                                   # nothing new: mobile unchanged
        self.assertEqual(git(remote, "rev-parse", "mobile"), first)
        open(os.path.join(v, "notes.md"), "w").write("two\n")
        run(v)
        git(remote, "merge-base", "--is-ancestor", first, "mobile")   # raises if it was rewritten

    def test_refuses_engine_remote_and_missing_origin(self):
        v, _ = make()
        git(v, "remote", "set-url", "origin", "https://github.com/someone/lifeplan-engine.git")
        with self.assertRaises(sync.SyncError):
            run(v)
        git(v, "remote", "remove", "origin")
        with self.assertRaises(sync.SyncError):
            run(v)

    def test_dry_run_changes_nothing(self):
        v, remote = make()
        open(os.path.join(v, "notes.md"), "w").write("hello\n")
        head = git(v, "rev-parse", "HEAD")
        run(v, dry_run=True)
        self.assertEqual(git(v, "rev-parse", "HEAD"), head)
        self.assertEqual(git(remote, "branch", "--list"), "")

    def test_conflicting_remote_change_aborts_without_force(self):
        v, remote = make()
        run(v)
        other = tempfile.mkdtemp(prefix="lp-other-")
        subprocess.run(["git", "clone", "-q", "-b", "main", remote, other], check=True)
        for k, val in (("user.email", "t@example.com"), ("user.name", "T2")):
            git(other, "config", k, val)
        open(os.path.join(other, "notes.md"), "w").write("phone\n")
        git(other, "add", "-A")
        git(other, "commit", "-qm", "phone")
        git(other, "push", "-q", "origin", "HEAD:main")
        open(os.path.join(v, "notes.md"), "w").write("laptop\n")
        with self.assertRaises(sync.SyncError):
            run(v)
        self.assertEqual(open(os.path.join(v, "notes.md")).read(), "laptop\n")
        self.assertEqual(git(v, "status", "--porcelain=v1", "--branch").split("\n")[0].startswith("## main"), True)


class ReviewFixTests(unittest.TestCase):
    def test_separate_pushurl_to_the_engine_is_refused(self):
        v, remote = make()
        git(v, "remote", "set-url", "--push", "origin", "https://github.com/someone/lifeplan-engine.git")
        with self.assertRaises(sync.SyncError):
            run(v)
        self.assertEqual(git(remote, "branch", "--list"), "")

    def test_already_staged_engine_changes_are_refused_before_commit(self):
        v, remote = make()
        open(os.path.join(v, "engine", "x.txt"), "w").write("changed")
        git(v, "add", "engine/x.txt")
        open(os.path.join(v, "notes.md"), "w").write("hello\n")
        head = git(v, "rev-parse", "HEAD")
        with self.assertRaises(sync.SyncError):
            run(v)
        self.assertEqual(git(v, "rev-parse", "HEAD"), head)
        self.assertEqual(git(remote, "branch", "--list"), "")

    def test_checks_run_again_after_bringing_in_remote_commits(self):
        v, remote = make()
        run(v)
        other = tempfile.mkdtemp(prefix="lp-other-")
        subprocess.run(["git", "clone", "-q", "-b", "main", remote, other], check=True)
        for k, val in (("user.email", "t@example.com"), ("user.name", "T2")):
            git(other, "config", k, val)
        open(os.path.join(other, "remote.md"), "w").write("r\n")
        git(other, "add", "-A")
        git(other, "commit", "-qm", "remote")
        git(other, "push", "-q", "origin", "HEAD:main")
        open(os.path.join(v, "notes.md"), "w").write("local\n")
        calls = []
        orig = sync._checks
        sync._checks = lambda vault, rc: calls.append(rc)
        try:
            sync.run(Vault(v), run_checks=True)
        finally:
            sync._checks = orig
        self.assertEqual(len(calls), 2)


class MigrationTests(unittest.TestCase):
    def test_m9_adds_sync_off_once_and_never_overwrites(self):
        from lp import migrations as M
        import datetime as dt
        v = fake_vault()
        open(os.path.join(v, "config.md"), "w").write("---\ntype: config\nschema_version: 8\nsync: git\n---\n")
        c = M.Ctx(v, dt.date(2026, 12, 6))
        M._m9(c)
        out = c.read("config.md")
        self.assertEqual(out.count("sync: git"), 1)
        self.assertNotIn("sync: off", out)
        self.assertIn("sync_mobile_branch: mobile", out)
        c2 = M.Ctx(v, dt.date(2026, 12, 6))
        c2.edits["config.md"] = out
        M._m9(c2)
        self.assertEqual(c2.read("config.md"), out)


if __name__ == "__main__":
    unittest.main()
