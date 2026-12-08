# pending transfer ledger: lets a relaunch resume instead of starting over

import json
import os
import time

from . import settings

MAX_AGE = 7 * 24 * 60 * 60


def _path():
    return settings.job_file()


def load():
    # advisory data; a broken or missing ledger must never block an update
    try:
        with open(_path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    now = time.time()
    return {key: value for key, value in data.items()
            if isinstance(value, dict) and now - value.get("at", 0) < MAX_AGE}


def _save(data):
    path = _path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.replace(tmp, path)
    except OSError:
        pass


def remember(tag, url, sha256, dest):
    data = load()
    data[str(tag)] = {"url": str(url), "sha256": str(sha256).lower(),
                      "dest": str(dest), "at": time.time()}
    _save(data)


def peek(tag):
    return load().get(str(tag), {})


def matches(tag, url, sha256):
    # same release, same bytes: the part file on disk is worth continuing
    entry = peek(tag)
    return (entry.get("url") == str(url)
            and entry.get("sha256") == str(sha256).lower())


def clear(tag):
    data = load()
    if data.pop(str(tag), None) is not None:
        _save(data)
