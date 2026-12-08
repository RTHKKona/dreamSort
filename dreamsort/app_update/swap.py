# platform-specific swap of the running build

import os
import shutil
import subprocess
import sys
import tarfile

from . import jobs, settings

DETACHED_PROCESS = 0x00000008


def target_path():
    return os.path.abspath(sys.executable)


def can_apply():
    # frozen build with a writable install dir; source runs fall back to browser
    if not settings.is_frozen():
        return False
    directory = os.path.dirname(target_path())
    probe = os.path.join(directory, ".dreamsort-write-probe")
    try:
        with open(probe, "wb"):
            pass
        os.remove(probe)
    except OSError:
        return False
    return True


def _helper_args(payload, platform):
    return [
        sys.executable, "--apply-update",
        "--pid", str(os.getpid()),
        "--target", target_path(),
        "--payload", os.path.abspath(payload),
        "--platform", platform,
    ]


def _start_helper(payload, platform):
    args = _helper_args(payload, platform)
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW | DETACHED_PROCESS
    subprocess.Popen(args, close_fds=True, creationflags=flags)
    return args


def _extract_linux_binary(payload, directory):
    # tarball holds a single binary
    with tarfile.open(payload, "r:gz") as archive:
        members = [m for m in archive.getmembers() if m.isfile()]
        if len(members) != 1:
            raise UpdateSwapError("Unexpected Linux archive contents.")
        member = members[0]
        if member.name.startswith("/") or ".." in member.name:
            raise UpdateSwapError("Archive contains an unsafe path.")
        out_path = os.path.join(directory, os.path.basename(member.name))
        source = archive.extractfile(member)
        if source is None:
            raise UpdateSwapError("Could not read the binary from archive.")
        with open(out_path, "wb") as out:
            shutil.copyfileobj(source, out)
    os.chmod(out_path, 0o755)
    return out_path


def _apply_linux(payload):
    new_binary = _extract_linux_binary(payload, settings.cache_dir())
    target = target_path()
    os.replace(new_binary, target)
    os.chmod(target, 0o755)
    os.execv(target, [target])


def stage_and_relaunch(payload):
    if sys.platform == "win32":
        return _start_helper(payload, "windows-x64")
    if sys.platform == "darwin":
        return _start_helper(payload, "macos-x64")
    if sys.platform.startswith("linux"):
        _apply_linux(payload)
        return []
    raise UpdateSwapError("Updating is not supported on this platform.")


def _mac_app_bundle():
    # Contents/MacOS/dreamSort -> dreamSort.app
    target = target_path()
    return os.path.dirname(os.path.dirname(os.path.dirname(target)))


def sweep_leftovers():
    # remove a previous build's backup and stale partial downloads
    try:
        if settings.is_frozen():
            # a source run must never delete a backup next to sys.executable
            if sys.platform == "win32":
                _remove(target_path() + ".old")
            elif sys.platform == "darwin":
                _remove(_mac_app_bundle() + ".old", directory=True)
        cache = settings.cache_dir()
        keep = _pending_parts()
        for name in os.listdir(cache):
            # a part file a pending transfer vouches for is resumable, not junk
            if name.endswith(".part") and name not in keep:
                _remove(os.path.join(cache, name))
    except OSError:
        pass


def _pending_parts():
    names = set()
    for entry in jobs.load().values():
        dest = str(entry.get("dest") or "")
        if dest:
            names.add(os.path.basename(dest) + ".part")
    return names


def _remove(path, directory=False):
    try:
        if directory:
            shutil.rmtree(path, ignore_errors=True)
        else:
            os.remove(path)
    except OSError:
        pass


class UpdateSwapError(Exception):
    pass
