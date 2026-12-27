# release observations on disk

from ..storage.cache import cache_path as _entry_path
from ..storage.cache import load_cache, save_cache

TTL = 24 * 60 * 60           # a release older than this is worth a fresh look
KEEP = 14 * 24 * 60 * 60     # entries older than this are dropped


def cache_path(mode, root):
    # next to the gamebanana pages, same idea one file per install root
    return _entry_path("github-%s" % mode, root)


def load(mode, root):
    return load_cache(cache_path(mode, root), "releases")


def save(mode, root, data):
    save_cache(cache_path(mode, root), data)


def merge(releases, result, now):
    for key, entry in (result or {}).items():
        releases[key] = dict(entry, fetched_at=int(now))


def prune(releases, now):
    return {key: entry for key, entry in releases.items()
            if now - int(entry.get("fetched_at") or 0) <= KEEP}
