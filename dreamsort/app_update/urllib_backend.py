# stdlib fallback: single connection, no resume

import urllib.error
import urllib.request

from ..network import https_context
from .transfer import TransferCancelled, TransferError

CHUNK = 64 * 1024
TIMEOUT = 30
USER_AGENT = "dreamSort-updater"


def available():
    return True


def download(url, part, total=0, progress=None, cancel_event=None,
             resume=False):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    received = 0
    try:
        with urllib.request.urlopen(
                request, timeout=TIMEOUT,
                context=https_context()) as response:
            with open(part, "wb") as out:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise TransferCancelled("Download canceled.")
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    out.write(chunk)
                    received += len(chunk)
                    if progress is not None:
                        progress(received, total)
    except (urllib.error.URLError, OSError) as exc:
        raise TransferError("Download failed: %s" % exc, resumable=False)
    return part
