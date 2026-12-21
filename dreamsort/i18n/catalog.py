# JSON catalog loading

from __future__ import annotations

import json
import sys
from pathlib import Path

CATALOG_VERSION = 2


class Catalog:
    def __init__(self, code: str, meta: dict, strings: dict, errors: dict | None = None):
        self.code = code
        self.meta = dict(meta or {})
        self.strings = dict(strings or {})
        # v2 catalogs carry the error catalog; v1 files load without it
        self.errors = dict(errors or {})

    def get(self, key):
        return self.strings.get(key)

    def get_error(self, name):
        return self.errors.get(name)


def locales_dir() -> Path:
    if getattr(sys, "frozen", False):
        root = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        for candidate in (root / "dreamsort" / "locales", root / "locales"):
            if candidate.is_dir():
                return candidate
    return Path(__file__).resolve().parents[1] / "locales"


def catalog_path(code: str) -> Path:
    return locales_dir() / (code + ".json")


def load_catalog(code: str) -> Catalog:
    path = catalog_path(code)
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("catalog %s is not a JSON object" % path)
    meta = data.get("meta")
    strings = data.get("strings")
    if not isinstance(meta, dict) or not isinstance(strings, dict):
        raise ValueError("catalog %s is missing meta or strings" % path)
    errors = data.get("errors", {})
    if not isinstance(errors, dict):
        raise ValueError("catalog %s has a non-object errors section" % path)
    return Catalog(code, meta, strings, errors)