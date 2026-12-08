# Windows BITS backend: OS-owned foreground job, survives app exit
#
# comtypes cannot type BITS here (no registered typelib), so the transfer is
# driven by Windows PowerShell 5.1, which ships the BitsTransfer cmdlets.

import hashlib
import os
import subprocess
import sys
import time

from . import settings
from .transfer import TransferCancelled, TransferError, UnavailableBackend

NO_WINDOW = 0x08000000
TRANSIENT_LIMIT = 20
MAX_SANE = 1 << 62
PS51 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                    "System32", "WindowsPowerShell", "v1.0",
                    "powershell.exe")

SCRIPT = r"""
param([string]$Url, [string]$Dest, [string]$Name, [string]$Resume)
$ErrorActionPreference = 'Stop'
Import-Module BitsTransfer -ErrorAction Stop
[Console]::OutputEncoding = [Text.Encoding]::ASCII

$old = @(Get-BitsTransfer -Name $Name -ErrorAction SilentlyContinue)
if ($old.Count -gt 0 -and $Resume -ne '1') {
    Remove-BitsTransfer -BitsJob $old -ErrorAction SilentlyContinue
    $old = @()
}
if ($old.Count -gt 0) {
    $job = $old[0]
    if ($job.JobState -ne 'Transferred') {
        Resume-BitsTransfer -BitsJob $job -Asynchronous -ErrorAction SilentlyContinue
    }
} else {
    $job = Start-BitsTransfer -Source $Url -Destination $Dest -Asynchronous `
        -Priority Foreground -DisplayName $Name -Description $Name `
        -RetryInterval 60 -RetryTimeout 300
}

while ($true) {
    $j = @(Get-BitsTransfer -Name $Name -ErrorAction SilentlyContinue)
    if ($j.Count -eq 0) { 'STATE=Missing'; break }
    $j = $j[0]
    $state = $j.JobState.ToString()
    'STATE=' + $state + ';GOT=' + $j.BytesTransferred + ';TOTAL=' + $j.BytesTotal
    if ($state -eq 'Transferred') {
        Complete-BitsTransfer -BitsJob $j
        'STATE=Done'
        break
    }
    if ($state -eq 'Error') {
        'STATE=Error;WHY=' + $j.ErrorDescription
        break
    }
    Start-Sleep -Milliseconds 300
}
"""


def available():
    return sys.platform == "win32" and os.path.exists(PS51)


def _job_name(part):
    # one job per asset; the root token keeps a test run out of an install's queue
    token = hashlib.sha1(
        settings.state_dir().encode("utf-8")).hexdigest()[:6]
    name = os.path.basename(part).replace("'", "")
    return ("dreamSort-%s %s" % (token, name))[:60]


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _base_args():
    return [PS51, "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "Bypass", "-File", _script_file()]


def _script_file():
    # -Command cannot bind a param() block; the bridge has to be a real file
    path = os.path.join(settings.cache_dir(), "bits_transfer.ps1")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            current = handle.read()
    except OSError:
        current = ""
    if current != SCRIPT:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(SCRIPT)
    return path


def download(url, part, total=0, progress=None, cancel_event=None,
             resume=False):
    if not available():
        raise UnavailableBackend("BITS needs Windows PowerShell 5.1")
    name = _job_name(part)
    args = _base_args() + ["-Url", url, "-Dest", part, "-Name", name,
                           "-Resume", "1" if resume else "0"]
    if not resume:
        _remove(part)
    proc = subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, encoding="utf-8",
        errors="replace", creationflags=NO_WINDOW)
    try:
        _pump(proc, total, progress, cancel_event)
    except TransferCancelled:
        _drop_job(proc, name)
        raise
    except TransferError:
        _drop_job(proc, name)
        raise
    return part


def _drop_job(proc, name):
    # killing the bridge leaves the job queued; remove it explicitly
    if proc.poll() is None:
        proc.kill()
    try:
        subprocess.run(
            _ps_command("Get-BitsTransfer -Name '%s' | Remove-BitsTransfer "
                        "-ErrorAction SilentlyContinue" % name),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


def _ps_command(script):
    return [PS51, "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "Bypass", "-Command", script]


def _pump(proc, total, progress, cancel_event):
    done = False
    transient_since = None
    try:
        for line in proc.stdout:
            text = line.strip()
            if cancel_event is not None and cancel_event.is_set():
                raise TransferCancelled("Download canceled.")
            if not text.startswith("STATE="):
                continue
            state, _, rest = text[len("STATE="):].partition(";")
            fields = dict(item.split("=", 1) for item in rest.split(";")
                          if "=" in item)
            if state == "Done":
                done = True
                break
            if state == "Error":
                raise TransferError("BITS: %s" % fields.get(
                    "WHY", "job failed"), resumable=False)
            if state == "Missing":
                raise TransferError("BITS job disappeared", resumable=False)
            if state == "TransientError":
                # BITS retries by itself, but the updater should not wait long
                transient_since = transient_since or time.time()
                if time.time() - transient_since > TRANSIENT_LIMIT:
                    raise TransferError("BITS: connection problem",
                                        resumable=True)
                continue
            transient_since = None
            if progress is not None:
                _report(progress, fields, total)
    finally:
        # never wait on a bridge that is still polling its own job
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                pipe.close()
    if not done:
        raise TransferError("BITS transfer aborted", resumable=False)


def _report(progress, fields, total):
    try:
        got = int(fields.get("GOT", 0))
        size = int(fields.get("TOTAL", 0))
    except ValueError:
        return
    # BITS reports UINT64 max while the size is still unknown
    if size <= 0 or size > MAX_SANE:
        size = total
    progress(got, size)
