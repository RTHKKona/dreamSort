# backend selection: bits on windows, curl elsewhere, urllib last

import importlib
import os

ORDER = ("bits", "curl", "urllib")
MODULES = {"bits": "bits", "curl": "curl", "urllib": "urllib_backend"}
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
        module = _load(name)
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
    return importlib.import_module("." + MODULES.get(name, name), __package__)
