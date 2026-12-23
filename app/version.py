"""Single source of truth for the release version (MAJOR.MINOR.PATCH).

Do not edit by hand when releasing: build_customer_package.py /
build_update_package.py bump it (they ask, or take --bump major|minor|patch)
before building, so the EXEs, the published VERSION file and the git tag
always agree.

  MAJOR - incompatible change (config format, upgrade needs manual steps)
  MINOR - new feature, backwards compatible
  PATCH - bug fix only
"""
import re

__version__ = "1.1.0"

_SEMVER = re.compile(r"^\s*v?(\d+)\.(\d+)\.(\d+)\s*$")


def parse(text):
    """'1.2.3' or 'v1.2.3' -> (1, 2, 3). Raises ValueError otherwise."""
    m = _SEMVER.match(text or "")
    if not m:
        raise ValueError("Not a MAJOR.MINOR.PATCH version: %r" % text)
    return tuple(int(p) for p in m.groups())


def bump(text, part):
    major, minor, patch = parse(text)
    if part == "major":
        return "%d.0.0" % (major + 1)
    if part == "minor":
        return "%d.%d.0" % (major, minor + 1)
    if part == "patch":
        return "%d.%d.%d" % (major, minor, patch + 1)
    raise ValueError("part must be major, minor or patch, not %r" % part)


def is_newer(candidate, current):
    """True if `candidate` is a higher version than `current`. An unparsable
    or missing `current` counts as older than anything valid."""
    try:
        cand = parse(candidate)
    except ValueError:
        return False
    try:
        return cand > parse(current)
    except ValueError:
        return True
