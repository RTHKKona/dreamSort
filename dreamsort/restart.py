# relaunch the app for settings that only apply at startup (language)

import os
import subprocess
import sys

from .storage import app_executable

DETACHED_PROCESS = 0x00000008


def _clean_args(argv):
    # drop one-shot argv: --lang overrides and protocol/gamebanana links
    kept = []
    index = 1
    while index < len(argv):
        arg = argv[index]
        low = arg.lower()
        if arg == "--lang":
            index += 2
            continue
        if arg.startswith("--lang="):
            index += 1
            continue
        if low.startswith("drmsrt:") or "gamebanana.com" in low:
            index += 1
            continue
        kept.append(arg)
        index += 1
    return kept


def restart_command(argv=None):
    # [program, ...args] that opens this build again after we exit
    argv = list(sys.argv if argv is None else argv)
    args = _clean_args(argv)
    pid = str(os.getpid())
    if getattr(sys, "frozen", False):
        return [app_executable(), "--relaunch", pid] + args
    script = os.path.abspath(argv[0]) if argv else ""
    if not script or not os.path.isfile(script):
        return []
    return [sys.executable, script, "--relaunch", pid] + args


def relaunch():
    # spawn the replacement; it waits on our pid so the log and the
    # single-instance pipe swap cleanly
    command = restart_command()
    if not command:
        return False
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW | DETACHED_PROCESS
    try:
        subprocess.Popen(command, close_fds=True, creationflags=flags)
    except OSError:
        return False
    return True