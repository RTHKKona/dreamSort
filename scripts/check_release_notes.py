#!/usr/bin/env python3
# Warn when app files changed since the last release tag but RELEASE_NOTES.md
# stayed untouched. Prints a GitHub Actions warning annotation; never fails.
import subprocess
import sys

APP_PREFIX = "dreamsort/"
NOTES = "RELEASE_NOTES.md"


def latest_tag():
    try:
        result = subprocess.run(
            ["git", "describe", "--tags", "--abbrev=0", "--match", "v*"],
            capture_output=True, text=True)
    except OSError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def changed_files(base, head="HEAD"):
    try:
        result = subprocess.run(
            ["git", "diff", "--name-only", base, head],
            capture_output=True, text=True)
    except OSError as exc:
        raise RuntimeError(str(exc)) from exc
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "git diff failed")
    return result.stdout.splitlines()


def stale_message(changed, base=""):
    if not any(path.startswith(APP_PREFIX) for path in changed):
        return ""
    if NOTES in changed:
        return ""
    since = " since %s" % base if base else ""
    return "dreamsort files changed%s without updating %s" % (since, NOTES)


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else latest_tag()
    if not base:
        print("No release tag found; release notes check skipped.")
        return 0
    try:
        changed = changed_files(base)
    except RuntimeError as exc:
        print("Release notes check skipped: %s" % exc)
        return 0
    message = stale_message(changed, base)
    if message:
        print("::warning title=Release notes unchanged::%s" % message)
        print("Warning: %s" % message)
    else:
        print("Release notes check passed since %s." % base)
    return 0


if __name__ == "__main__":
    sys.exit(main())
