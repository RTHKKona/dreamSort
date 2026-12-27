# shared disk helpers for the update check caches (gamebanana pages, github releases)

import hashlib
import json
import os

from .atomic import atomic_write_json


def app_dir():
    from . import config_path
    return os.path.dirname(config_path())


def root_key(root):
    # fold case and slashes ourselves: normcase only lowercases on Windows
    norm = os.path.abspath(root or "").replace("\\", "/").lower()
    return hashlib.sha1(norm.encode("utf-8", "replace")).hexdigest()[:12]


def cache_path(stem, root):
    # one file per install root, so modes never share an answer
    return os.path.join(app_dir(), "update_cache",
                        "%s-%s.json" % (stem, root_key(root)))


def load_cache(path, section):
    # empty shell when the file is missing, corrupt, or lacks this section
    empty = {"checked_at": 0, section: {}}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return empty
    if not isinstance(data, dict) or not isinstance(data.get(section), dict):
        return empty
    return {"checked_at": int(data.get("checked_at") or 0),
            section: data[section]}


def save_cache(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        atomic_write_json(path, data)
    except OSError:
        # a lost cache costs one refetch
        pass