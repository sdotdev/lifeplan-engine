import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from helpers import HERE, fake_vault
from lp import migrations as M
from lp.cli import main
from lp.model import Vault

OLD = os.path.join(HERE, "..", "fakevaults", "oldvault")
TODAY = dt.date(2026, 12, 6)
ROOT = M.ROOT


def old_vault():
    tmp = tempfile.mkdtemp(prefix="lp-old-")
    shutil.copytree(OLD, tmp, dirs_exist_ok=True)
    return tmp


def snapshot(root):
    out = {}
    for dp, _, fns in os.walk(root):
        if ".lifeplan" in dp:
            continue
        for fn in fns:
            p = os.path.join(dp, fn)
            out[os.path.relpath(p, root)] = open(p, encoding="utf-8").read()
    return out


def run_cli(*argv):
    buf = io.StringIO()
    import contextlib
    with contextlib.redirect_stdout(buf):
        rc = main(list(argv))
    return rc, buf.getvalue()


class VersionTests(unittest.TestCase):
    def test_unversioned_vault_is_v1_and_current_is_stamped(self):
        self.assertEqual(M.read_version(old_vault()), 1)
        v = old_vault()
        run_cli("upgrade", v, "--today", str(TODAY))
        self.assertEqual(M.read_version(v), M.SCHEMA_VERSION)

    def test_every_version_has_a_migration_and_a_changelog_section(self):
        self.assertEqual(sorted(M.MIGRATIONS), list(range(2, M.SCHEMA_VERSION + 1)))
        text = open(os.path.join(ROOT, "CHANGELOG.md")).read()
        heads = [int(x) for x in re.findall(r"^## (\d+) - ", text, re.M)]
        self.assertEqual(sorted(heads), list(range(1, M.SCHEMA_VERSION + 1)))

    def test_templates_and_example_are_current(self):
        for rel in ("templates/config.md", "vault-example/config.md"):
            v = re.search(r"^schema_version:\s*(\d+)", open(os.path.join(ROOT, rel)).read(), re.M)
            self.assertEqual(int(v.group(1)), M.SCHEMA_VERSION, rel)

    def test_wrapper_template_hash_is_not_in_the_known_old_list_and_is_executable(self):
        h = hashlib.sha256(open(M.WRAPPER_TEMPLATE, "rb").read()).hexdigest()
        self.assertNotIn(h, M.KNOWN_OLD_WRAPPERS)
        self.assertTrue(os.access(M.WRAPPER_TEMPLATE, os.X_OK))


class UpgradeOldVaultTests(unittest.TestCase):
    def test_check_changes_nothing(self):
        v = old_vault()
        before = snapshot(v)
        rc, out = run_cli("upgrade", v, "--check", "--today", str(TODAY))
        self.assertEqual(rc, 0)
        self.assertEqual(snapshot(v), before)
        self.assertFalse(os.path.exists(os.path.join(v, ".lifeplan")))
        self.assertIn("Would change", out)
        self.assertIn("v2:", out)

    def test_upgrade_is_additive_and_keeps_every_original_line(self):
        v = old_vault()
        before = snapshot(v)
        rc, out = run_cli("upgrade", v, "--today", str(TODAY))
        self.assertEqual(rc, 0, out)
        after = snapshot(v)
        for rel, text in before.items():
            old_lines = [l for l in text.split("\n") if l.strip()]
            new_lines = after[rel].split("\n")
            for l in old_lines:
                # every old line survives (a block line may only gain ` | location=any`)
                self.assertTrue(l in new_lines or (l + " | location=any") in new_lines, (rel, l))
        self.assertIn("my own change note", after["daily/2099-01-05.md"])
        self.assertIn("My own notes in the config file.", after["config.md"])
        self.assertIn("Hand-written notes that an upgrade must never lose.", after["profile.md"])

    def test_what_changed(self):
        v = old_vault()
        run_cli("upgrade", v, "--today", str(TODAY))
        a = snapshot(v)
        self.assertEqual(a["daily/2020-01-06.md"], open(os.path.join(OLD, "daily", "2020-01-06.md")).read())   # the past is untouched
        fut = a["daily/2099-01-05.md"]
        self.assertIn("Homework | tier=FLEXIBLE | travel_buffer=0 | status=planned | category=study | location=any", fut)
        self.assertIn("Dinner | tier=FLEXIBLE | travel_buffer=0 | status=planned | category=meal | location=any", fut)
        self.assertNotIn("Lecture | tier=ANCHOR | travel_buffer=25 | status=planned | location=Campus | category=class | location=any", fut)
        self.assertIn("goals.md", a)
        self.assertIn("calendar_ics:", a["config.md"])
        self.assertIn(f"schema_version: {M.SCHEMA_VERSION}", a["config.md"])
        self.assertIn("# wellbeing: on", a["profile.md"])
        self.assertEqual(Vault(v).goals, [])        # placeholder goal is ignored

    def test_backup_and_rollback_restore_the_exact_originals(self):
        v = old_vault()
        before = snapshot(v)
        run_cli("upgrade", v, "--today", str(TODAY))
        bdir = os.path.join(v, ".lifeplan", "backups")
        (stamp,) = os.listdir(bdir)
        man = json.load(open(os.path.join(bdir, stamp, "manifest.json")))
        self.assertEqual((man["from"], man["to"]), (1, M.SCHEMA_VERSION))
        self.assertIn("goals.md", man["created"])
        rc, out = run_cli("upgrade", v, "--rollback")
        self.assertEqual(rc, 0, out)
        self.assertEqual(snapshot(v), before)

    def test_rollback_never_deletes_a_file_you_edited_since(self):
        v = old_vault()
        run_cli("upgrade", v, "--today", str(TODAY))
        with open(os.path.join(v, "goals.md"), "a") as f:
            f.write("\n- Business | weekly=10h\n")
        rc, out = run_cli("upgrade", v, "--rollback")
        self.assertTrue(os.path.exists(os.path.join(v, "goals.md")))
        self.assertIn("kept goals.md", out)

    def test_second_run_is_a_noop(self):
        v = old_vault()
        run_cli("upgrade", v, "--today", str(TODAY))
        after = snapshot(v)
        rc, out = run_cli("upgrade", v, "--today", str(TODAY))
        self.assertEqual(rc, 0)
        self.assertEqual(snapshot(v), after)
        self.assertIn("Already up to date", out)
        self.assertEqual(len(os.listdir(os.path.join(v, ".lifeplan", "backups"))), 1)

    def test_report_lists_whats_new_and_what_needs_attention(self):
        v = old_vault()
        rc, out = run_cli("upgrade", v, "--today", str(TODAY))
        self.assertIn("What's new since your version", out)
        self.assertIn("Needs your attention", out)
        self.assertIn("Book club", out)                  # location-less commitment
        self.assertIn("Full Calendar Remastered", out)
        self.assertIn("Checks after upgrading: all clean", out)

    def test_upgraded_vault_validates_and_plans(self):
        from lp import goals as G
        from lp.validate import has_errors, validate_commitments, validate_vault
        v = old_vault()
        run_cli("upgrade", v, "--today", str(TODAY))
        for path, issues in validate_vault(v).items():
            self.assertFalse(has_errors(issues), (path, issues))
        self.assertEqual([i for i in validate_commitments(v, TODAY, 60) if i.level == "error"], [])

    def test_only_a_stamp_for_a_current_vault(self):
        v = fake_vault()
        rc, out = run_cli("upgrade", v, "--today", str(TODAY))
        self.assertEqual(M.read_version(v), M.SCHEMA_VERSION)

    def test_vault_newer_than_engine_is_refused(self):
        v = old_vault()
        p = os.path.join(v, "config.md")
        t = open(p).read().replace("type: config\n", "type: config\nschema_version: 99\n")
        open(p, "w").write(t)
        rc, out = run_cli("upgrade", v)
        self.assertEqual(rc, 2)
        self.assertIn("update the engine first", out)

    def test_not_a_vault(self):
        d = tempfile.mkdtemp()
        rc, out = run_cli("upgrade", d)
        self.assertEqual(rc, 2)

    def test_crlf_files_are_left_in_their_line_endings(self):
        v = old_vault()
        p = os.path.join(v, "config.md")
        t = open(p, newline="").read().replace("\n", "\r\n")
        open(p, "w", newline="").write(t)
        run_cli("upgrade", v, "--today", str(TODAY))
        self.assertNotIn("\r\r", open(os.path.join(v, "config.md"), newline="").read())
        self.assertIn("calendar_ics:", open(os.path.join(v, "config.md"), newline="").read())


class WrapperTests(unittest.TestCase):
    def wrapper_vault(self, content_or_path):
        v = old_vault()
        os.makedirs(os.path.join(v, "scripts"))
        shutil.copy(content_or_path, os.path.join(v, "scripts", "lifeplan")) if os.path.exists(str(content_or_path)) else \
            open(os.path.join(v, "scripts", "lifeplan"), "w").write(content_or_path)
        return v

    def test_known_old_wrapper_is_replaced_atomically_and_backed_up(self):
        old = "#!/usr/bin/env bash\necho old wrapper\n"
        v = self.wrapper_vault(old)
        M.KNOWN_OLD_WRAPPERS.add(hashlib.sha256(old.encode()).hexdigest())
        try:
            run_cli("upgrade", v, "--today", str(TODAY))
        finally:
            M.KNOWN_OLD_WRAPPERS.discard(hashlib.sha256(old.encode()).hexdigest())
        self.assertEqual(open(os.path.join(v, "scripts", "lifeplan")).read(), open(M.WRAPPER_TEMPLATE).read())
        self.assertTrue(os.access(os.path.join(v, "scripts", "lifeplan"), os.X_OK))
        bdir = os.path.join(v, ".lifeplan", "backups")
        (stamp,) = os.listdir(bdir)
        self.assertEqual(open(os.path.join(bdir, stamp, "files", "scripts", "lifeplan")).read(), old)

    def test_customised_wrapper_is_left_alone_and_reported(self):
        custom = "#!/usr/bin/env bash\n# my own tweaks\n"
        v = self.wrapper_vault(custom)
        rc, out = run_cli("upgrade", v, "--today", str(TODAY))
        self.assertEqual(open(os.path.join(v, "scripts", "lifeplan")).read(), custom)
        self.assertIn("customised", out)

    def test_template_wrapper_passes_unknown_commands_to_the_engine_and_updates(self):
        import subprocess
        v = fake_vault()
        os.makedirs(os.path.join(v, "scripts"))
        shutil.copy(M.WRAPPER_TEMPLATE, os.path.join(v, "scripts", "lifeplan"))
        env = dict(os.environ, LIFEPLAN_ENGINE=ROOT)
        r = subprocess.run([os.path.join(v, "scripts", "lifeplan"), "agenda", "--date", "2026-03-11"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("2026-03-11", r.stdout)
        r = subprocess.run([os.path.join(v, "scripts", "lifeplan"), "update", "--check"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("Vault schema v1", r.stdout)


if __name__ == "__main__":
    unittest.main()


class LearningMigrationTests(unittest.TestCase):
    def test_v8_adds_learning_md_off_and_records_nothing(self):
        v = old_vault()
        open(os.path.join(v, ".gitignore"), "w").write("Today.md\n")
        before = snapshot(v)
        rc, out = run_cli("upgrade", v, "--today", str(TODAY))
        self.assertEqual(rc, 0, out)
        text = open(os.path.join(v, "learning.md")).read()
        self.assertIn("learning: ask", text)
        self.assertIn("coaching: ask", text)
        self.assertFalse(os.path.exists(os.path.join(v, "learning", "ledger")))     # nothing recorded without a yes
        self.assertIn("learning/ledger/", open(os.path.join(v, ".gitignore")).read())
        self.assertIn("OFF", out)
        for rel, content in before.items():                                         # personal files untouched
            if rel.startswith("daily/") and rel < "daily/2026":     # past days are never touched by any migration
                self.assertEqual(open(os.path.join(v, rel)).read(), content, rel)

    def test_v8_is_idempotent_keeps_an_edited_learning_md_and_rolls_back(self):
        v = old_vault()
        run_cli("upgrade", v, "--today", str(TODAY))
        p = os.path.join(v, "learning.md")
        open(p, "a").write("\nmy own note\n")
        snap = snapshot(v)
        run_cli("upgrade", v, "--today", str(TODAY))
        self.assertEqual(snapshot(v), snap)
        rc, out = run_cli("upgrade", v, "--rollback")
        self.assertIn("kept learning.md", out)                                       # edited since: never deleted
