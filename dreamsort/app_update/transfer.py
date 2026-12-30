# backend selection: bits on windows, curl elsewhere, urllib last

import os

ORDER = ("bits", "curl", "urllib")
ENV = "DREAMSORT_UPDATE_BACKEND"


class TransferError(Exception):
    def __init__(self, message, resumable=False):
        Exception.__init__(self, message)
        self.resumable = resumable


class UnavailableBackend(TransferError):
    pass


class TransferCancelled(Exception):
    pass


def candidates(preferred=None):
    # one backend per run: a partial file from another engine is not trusted
    name = str(preferred or os.environ.get(ENV) or "").strip().lower()
    if name in ORDER:
        # an explicit pick still keeps the safer engines behind it
        return ORDER[ORDER.index(name):]
    if not name or name == "auto":
        from . import settings
        name = str(settings.load_settings().get("backend") or "auto").lower()
    if name in ORDER:
        return ORDER[ORDER.index(name):]
    return ORDER


def fetch(url, part, total=0, progress=None, cancel_event=None,
          backend=None, resume=False):
    last = None
    for name in candidates(backend):
        try:
            module = _load(name)
        except ImportError:
            continue
        if not module.available():
            continue
        try:
            return module.download(url, part, total, progress, cancel_event,
                                   resume)
        except UnavailableBackend as exc:
            last = exc
            resume = False
            continue
        except TransferCancelled:
            raise
        except TransferError as exc:
            last = exc
            resume = False
            continue
    raise last or TransferError("No download backend is available.")


def _load(name):
    # static imports so PyInstaller bundles every backend
    if name == "bits":
        from . import bits
        return bits
    if name == "curl":
        from . import curl
        return curl
    from . import urllib_backend
    return urllib_backend
