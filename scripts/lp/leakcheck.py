"""Scan a repo for personal-data patterns so the public engine stays clean."""
import os
import re
import subprocess

from .model import split_frontmatter
from .util import is_todo

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".lifeplan"}
SKIP_FILES = {"leakcheck.py", "test_leakcheck.py"}   # contains the patterns themselves
ALLOWED_EMAIL_DOMAINS = {"example.com", "example.org", "example.net", "users.noreply.github.com",
                         "anthropic.com", "localhost"}
ALLOWED_EMAILS = {"noreply@anthropic.com"}
PERSONAL_KEYS = ("name", "full_name", "email", "phone", "address", "home_address", "work_address",
                 "employer", "school", "city", "partner", "location_home")

# Ordinary place words identify nobody and occur all over the engine. Distinctive place names are still checked.
GENERIC_PLACES = {"home", "school", "college", "university", "campus", "work", "office", "training", "gym",
                  "church", "library", "shop", "shops", "town", "club", "class", "station", "park"}

LEARNED = re.compile(r"\A---\s*\n(?:[^\n]*\n){0,4}?type:\s*(ledger|insights|learning-choices)\s*\n")
LEARNED_OK = ("tests" + os.sep, "vault-example" + os.sep)   # fictional fixtures only
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
PHONE = re.compile(r"(?<![\w:.-])(?:\+?\d{1,3}[ .-])?(?:\(\d{3}\)\s?|\d{3}[ .-])\d{3}[ .-]\d{4}(?![\w])")
INTL_PHONE = re.compile(r"(?<![\w])\+\d{8,15}(?![\w])")
STREET = re.compile(r"\b\d{1,5}\s+(?:[A-Z][a-z]+\s+){1,3}(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Dr|Boulevard|Blvd|Court|Ct|Way)\b\.?")
FAKE_OK = re.compile(r"\b(?:555[ .-]01\d\d|123 Example (?:Street|St)|Example)\b")


class Finding:
    def __init__(self, path, line, kind, text):
        self.path, self.line, self.kind, self.text = path, line, kind, text

    def __repr__(self):
        return f"{self.path}:{self.line}: [{self.kind}] {self.text}"


def denylist_from_profile(profile_path):
    """Literal personal values from a (private) profile.md, skipping TODO placeholders."""
    with open(profile_path, encoding="utf-8") as f:
        fm, _ = split_frontmatter(f.read())
    terms = set()

    def add(v):
        if isinstance(v, str) and len(v.strip()) >= 3 and not is_todo(v):
            terms.add(v.strip())
    for k, v in fm.items():
        if k in PERSONAL_KEYS or any(k.endswith("_" + p) for p in PERSONAL_KEYS):
            add(v)
        if k == "travel_minutes" and isinstance(v, dict):
            for kk in v:
                for part in kk.split("~"):
                    if part.strip().lower() not in GENERIC_PLACES:
                        add(part)
    return terms


def tracked_files(root):
    try:
        out = subprocess.run(["git", "-C", root, "ls-files", "-co", "--exclude-standard"],
                             capture_output=True, text=True, check=True).stdout.split("\n")
        files = [os.path.join(root, f) for f in out if f]
        return [f for f in files if os.path.isfile(f)]
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        files = []
        for d, dirs, fs in os.walk(root):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            files += [os.path.join(d, f) for f in fs]
        return files


def scan(root, denylist=(), files=None, allow_paths=()):
    findings = []
    deny = [t for t in denylist if t]
    for path in files or tracked_files(root):
        rel = os.path.relpath(path, root)
        if os.path.basename(path) in SKIP_FILES or any(rel.startswith(a) for a in allow_paths):
            continue
        if any(part in SKIP_DIRS for part in rel.split(os.sep)):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.read().split("\n")
        except (UnicodeDecodeError, OSError):
            continue
        if not rel.startswith(LEARNED_OK) and LEARNED.match("\n".join(lines[:8]) + "\n"):
            findings.append(Finding(rel, 1, "learning-data", "a learning ledger/insights/choices file does not belong in the engine (it is personal data)"))
        for i, ln in enumerate(lines, 1):
            for m in EMAIL.finditer(ln):
                dom = m.group(1).lower()
                if m.group(0).lower() in ALLOWED_EMAILS or dom in ALLOWED_EMAIL_DOMAINS or dom.endswith(".example.com"):
                    continue
                findings.append(Finding(rel, i, "email", m.group(0)))
            for m in PHONE.finditer(ln):
                if FAKE_OK.search(m.group(0)):
                    continue
                findings.append(Finding(rel, i, "phone", m.group(0)))
            for m in INTL_PHONE.finditer(ln):
                findings.append(Finding(rel, i, "phone", m.group(0)))
            for m in STREET.finditer(ln):
                if FAKE_OK.search(m.group(0)):
                    continue
                findings.append(Finding(rel, i, "address", m.group(0)))
            low = ln.lower()
            for t in deny:
                if t.lower() in low:
                    findings.append(Finding(rel, i, "profile-term", t))
    return findings
