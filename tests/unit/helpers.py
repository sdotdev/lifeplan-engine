import os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts"))
BASE = os.path.join(HERE, "..", "fakevaults", "base")


def fake_vault(day_text=None, date="2026-03-11"):
    tmp = tempfile.mkdtemp(prefix="lp-unit-")
    shutil.copytree(BASE, tmp, dirs_exist_ok=True)
    os.makedirs(os.path.join(tmp, "daily"), exist_ok=True)  # git does not track the empty dir
    if day_text is not None:
        with open(os.path.join(tmp, "daily", f"{date}.md"), "w") as f:
            f.write(day_text)
    return tmp


def note(*lines, date="2026-03-11"):
    return "---\ndate: %s\ntype: daily\n---\n\n## Blocks\n\n" % date + "\n".join(lines) + "\n"
