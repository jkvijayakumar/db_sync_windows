"""Version bumping for the build scripts (vendor machine only).

The version lives in app/version.py (__version__ = "MAJOR.MINOR.PATCH").
build_customer_package.py / build_update_package.py call choose_and_apply()
BEFORE importing anything from app.*, so the EXEs, their Windows version
resource, the published VERSION file and the release tag all carry the new
number. If the build then fails, restore() puts the old number back.

    --bump patch   bug fixes only            1.4.2 -> 1.4.3
    --bump minor   new, compatible feature   1.4.2 -> 1.5.0
    --bump major   breaking change           1.4.2 -> 2.0.0
    --bump none    rebuild the same version (cannot be published again)
"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION_PY = os.path.join(HERE, "app", "version.py")
_LINE = re.compile(r'^__version__ = "([^"]*)"$', re.M)
PARTS = ("patch", "minor", "major", "none")


def read():
    with open(VERSION_PY, "r", encoding="utf-8") as f:
        m = _LINE.search(f.read())
    if not m:
        raise RuntimeError("No __version__ line found in %s" % VERSION_PY)
    return m.group(1)


def write(new):
    with open(VERSION_PY, "r", encoding="utf-8") as f:
        text = f.read()
    text, n = _LINE.subn('__version__ = "%s"' % new, text, count=1)
    if n != 1:
        raise RuntimeError("No __version__ line found in %s" % VERSION_PY)
    with open(VERSION_PY, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    # _bump() imported app.version with the OLD number; make the next import
    # (app.constants -> app.version) read the file again.
    sys.modules.pop("app.version", None)


def _bump(current, part):
    sys.path.insert(0, HERE)
    from app.version import bump  # pure function, safe to import early
    return bump(current, part)


def _ask(current):
    print("Current version: %s" % current)
    options = [(p, _bump(current, p)) for p in ("patch", "minor", "major")]
    for i, (part, new) in enumerate(options, 1):
        print("  [%d] %-5s -> %s" % (i, part, new))
    print("  [4] none  -> %s (rebuild only, not publishable again)" % current)
    while True:
        answer = input("Release type [1-4, default 1]: ").strip() or "1"
        if answer in ("1", "2", "3", "4"):
            return PARTS[int(answer) - 1]
        if answer in PARTS:
            return answer
        print("Please type 1, 2, 3 or 4.")


def parse_args(description):
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--bump", choices=PARTS,
                    help="which part of MAJOR.MINOR.PATCH to increase (asked interactively if omitted)")
    ap.add_argument("--no-publish", action="store_true",
                    help="build the package but do not publish it to the online release repo")
    return ap.parse_args()


def choose_and_apply(part):
    """Returns (old_version, new_version). Asks when part is None and a
    console is attached; refuses to guess otherwise."""
    current = read()
    if part is None:
        if not sys.stdin.isatty():
            raise SystemExit("No --bump given and no console to ask on: pass --bump patch|minor|major|none.")
        part = _ask(current)
    new = current if part == "none" else _bump(current, part)
    if new != current:
        write(new)
    return current, new


def restore(old):
    if read() != old:
        write(old)
