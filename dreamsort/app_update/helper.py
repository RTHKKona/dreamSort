# --apply-update: runs after the GUI exits, no Qt involved

import os
import shutil
import subprocess
import time
import traceback

from . import settings

WAIT_TIMEOUT = 60
POLL_GAP = 0.25


def _log_path():
    return os.path.join(settings.app_dir(), "update_helper.log")


def _log(text):
    try:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(_log_path(), "a", encoding="utf-8") as handle:
            handle.write("%s %s\n" % (stamp, text))
    except OSError:
        pass


def _parse_args(argv):
    values = {}
    flags = ("--pid", "--target", "--payload", "--platform")
    for index, item in enumerate(argv):
        if item in flags and index + 1 < len(argv):
            values[item[2:]] = argv[index + 1]
    missing = [name for name in ("pid", "target", "payload", "platform")
               if name not in values]
    if missing:
        raise ValueError("missing args: %s" % ", ".join(missing))
    values["pid"] = int(values["pid"])
    return values


def _wait_windows(pid):
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    SYNCHRONIZE = 0x00100000
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        raise OSError("OpenProcess failed: %d" % ctypes.get_last_error())
    try:
        result = kernel32.WaitForSingleObject(wintypes.HANDLE(handle),
                                              WAIT_TIMEOUT * 1000)
        # 0 = signaled; 258 = timeout
        if result == 258:
            raise TimeoutError("timed out waiting for dreamSort to exit")
    finally:
        kernel32.CloseHandle(handle)


def _wait_posix(pid):
    deadline = time.time() + WAIT_TIMEOUT
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(POLL_GAP)
    raise TimeoutError("timed out waiting for dreamSort to exit")


def _wait_for_exit(pid):
    if os.name == "nt":
        _wait_windows(pid)
    else:
        _wait_posix(pid)


def _apply_windows(target, payload):
    old = target + ".old"
    if os.path.exists(old):
        os.remove(old)
    os.replace(target, old)
    try:
        os.replace(payload, target)
    except BaseException:
        # never leave the user without a launcher if the swap fails
        try:
            if not os.path.exists(target):
                os.replace(old, target)
        except OSError:
            _log("could not restore old exe after failed swap")
        raise
    subprocess.Popen([target], close_fds=True,
                     creationflags=0x00000008)  # detached
    # the helper itself still runs from old; the GUI sweeps it next launch
    try:
        os.remove(old)
    except OSError:
        _log("old exe kept for next startup sweep")


def _apply_macos(target, payload):
    app_bundle = os.path.dirname(os.path.dirname(os.path.dirname(target)))
    staging = os.path.join(settings.cache_dir(), "staging")
    if os.path.exists(staging):
        shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging, exist_ok=True)
    result = subprocess.run(["ditto", "-x", "-k", payload, staging],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise OSError("ditto failed: %s" % result.stderr)
    apps = [name for name in os.listdir(staging) if name.endswith(".app")]
    if len(apps) != 1:
        raise OSError("update zip did not contain exactly one .app")
    new_app = os.path.join(staging, apps[0])
    old = app_bundle + ".old"
    if os.path.exists(old):
        shutil.rmtree(old, ignore_errors=True)
    os.replace(app_bundle, old)
    try:
        shutil.move(new_app, os.path.dirname(app_bundle))
    except BaseException:
        try:
            if not os.path.exists(app_bundle):
                os.replace(old, app_bundle)
        except OSError:
            _log("could not restore old app after failed swap")
        raise
    subprocess.Popen(["open", app_bundle], close_fds=True)
    shutil.rmtree(old, ignore_errors=True)
    shutil.rmtree(staging, ignore_errors=True)


def apply_update(argv):
    try:
        values = _parse_args(argv)
        _log("applying update, waiting for pid %d" % values["pid"])
        _wait_for_exit(values["pid"])
        if values["platform"] == "windows-x64":
            _apply_windows(values["target"], values["payload"])
        elif values["platform"] == "macos-x64":
            _apply_macos(values["target"], values["payload"])
        else:
            raise ValueError("unknown platform %s" % values["platform"])
        _log("update applied")
        return 0
    except Exception:
        _log(traceback.format_exc())
        return 1
