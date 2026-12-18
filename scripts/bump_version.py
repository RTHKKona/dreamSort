#!/usr/bin/env python3
# Advance VERSION in dreamsort/constants.py; default is a patch bump (0.0.1).
# --version pins an exact version instead of bumping; --override does the same
# but only while the requested version is newer than the current one.
import argparse
import os
import re
import sys
from pathlib import Path

CONSTANTS = Path(__file__).resolve().parents[1] / "dreamsort" / "constants.py"
LINE = re.compile(r'^VERSION = "(v?)(\d+)\.(\d+)\.(\d+)"', re.M)
EXACT = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def bump(current, kind):
    major, minor, patch = current
    if kind == "major":
        return major + 1, 0, 0
    if kind == "minor":
        return major, minor + 1, 0
    if kind == "none":
        return major, minor, patch
    # patch, the default: 0.0.1
    return major, minor, patch + 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bump", default="patch",
                        choices=["patch", "minor", "major", "none"])
    parser.add_argument("--version", default="",
                        help="exact version to set, e.g. 7.4.0")
    parser.add_argument("--override", default="",
                        help="exact version to set only while newer than current")
    parser.add_argument("--current", action="store_true",
                        help="print the current version and exit")
    args = parser.parse_args()

    # newline="" keeps the file's own line endings, otherwise a CRLF file
    # would come back as LF and the bump commit would rewrite every line
    with open(CONSTANTS, encoding="utf-8", newline="") as handle:
        text = handle.read()
    match = LINE.search(text)
    if not match:
        sys.exit("VERSION not found in dreamsort/constants.py")
    current = tuple(int(part) for part in match.groups()[1:])

    if args.current:
        print("v%d.%d.%d" % current)
        return

    pin = args.version.strip().lstrip("vV")
    override = args.override.strip().lstrip("vV")
    if not pin and override:
        # sticky manual override: only moves the version forward, so once the
        # version catches up normal patch bumps resume without editing it
        exact = EXACT.match(override)
        if not exact:
            sys.exit("bad --override %r, expected X.Y.Z" % args.override)
        if tuple(int(part) for part in exact.groups()) > current:
            pin = override
    if pin:
        exact = EXACT.match(pin)
        if not exact:
            sys.exit("bad --version %r, expected X.Y.Z" % args.version)
        new = tuple(int(part) for part in exact.groups())
    else:
        new = bump(current, args.bump)

    version = "v%d.%d.%d" % new
    with open(CONSTANTS, "w", encoding="utf-8", newline="") as handle:
        handle.write(
            text[:match.start()] + 'VERSION = "%s"' % version + text[match.end():])

    # github actions picks the result up from here
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as handle:
            handle.write("version=%s\n" % version)
            handle.write("previous=v%d.%d.%d\n" % current)
    print(version)


if __name__ == "__main__":
    main()
