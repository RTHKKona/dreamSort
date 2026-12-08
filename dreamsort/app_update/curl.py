# curl backend: range-resumable, works anywhere curl is installed

import os
import shutil
import subprocess

from .transfer import TransferCancelled, TransferError

POLL = 0.3
# curl exit codes worth another attempt from the existing part file
TRANSIENT = (7, 18, 28, 52, 56)
RANGE_REJECTED = 33
NO_WINDOW = 0x08000000


def available():
    return bool(_exe())


def _exe():
    return shutil.which("curl") or ""


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def download(url, part, total=0, progress=None, cancel_event=None,
             resume=False):
    exe = _exe()
    if not exe:
        raise TransferError("curl is not installed", resumable=False)
    if not resume:
        _remove(part)
    args = [exe, "-L", "--fail", "--silent", "--show-error",
            "--retry", "3", "--retry-delay", "2",
            "--connect-timeout", "30",
            "--speed-limit", "1024", "--speed-time", "120",
            "-o", part]
    resuming = resume and _size(part) > 0
    if resuming:
        args += ["-C", "-"]
    args.append(url)
    code, err = _run(args, part, total, progress, cancel_event)
    if code == RANGE_REJECTED and resuming:
        # server ignores ranges: one clean restart beats a corrupt file
        _remove(part)
        code, err = _run(_strip_range(args), part, total, progress,
                         cancel_event)
    if code != 0:
        raise TransferError(
            "curl failed (%d) %s" % (code, err.strip()),
            resumable=code in TRANSIENT)
    if progress is not None:
        progress(_size(part), total)
    return part


def _strip_range(args):
    cleaned = []
    skip = False
    for index, item in enumerate(args):
        if skip:
            skip = False
            continue
        if item == "-C" and index + 1 < len(args) and args[index + 1] == "-":
            skip = True
            continue
        cleaned.append(item)
    return cleaned


def _run(args, part, total, progress, cancel_event):
    flags = NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, creationflags=flags)
    code = None
    err = b""
    try:
        while code is None:
            try:
                code = proc.wait(timeout=POLL)
            except subprocess.TimeoutExpired:
                pass
            if cancel_event is not None and cancel_event.is_set():
                raise TransferCancelled("Download canceled.")
            if code is None and progress is not None:
                progress(_size(part), total)
    finally:
        if proc.poll() is None:
            proc.kill()
        try:
            if proc.stderr is not None:
                err = proc.stderr.read()
        except OSError:
            pass
        if proc.stderr is not None:
            proc.stderr.close()
    return code, err.decode("utf-8", errors="replace")
