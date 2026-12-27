# page observations on disk

from ...storage.cache import cache_path as _entry_path
from ...storage.cache import load_cache, save_cache

TTL = 24 * 60 * 60           # a page older than this is worth a fresh look
KEEP = 14 * 24 * 60 * 60     # entries older than this are dropped


def cache_path(mode, root):
    # one file per install root, so modes never share a page's answer
    return _entry_path(mode, root)


def load(mode, root):
    return load_cache(cache_path(mode, root), "pages")


def save(mode, root, data):
    save_cache(cache_path(mode, root), data)


def merge(pages, result, now):
    # fold one worker run into the stored pages
    for page_id, entry in (result.get("pages") or {}).items():
        meta = entry.get("meta") or {}
        if entry.get("profile"):
            pages[page_id] = {"fetched_at": int(now),
                              "http": meta.get("http", 200),
                              "etag": meta.get("etag", ""),
                              "profile": entry["profile"]}
            continue
        pages[page_id] = {"fetched_at": int(now),
                          "http": entry.get("http") or 0,
                          "error": entry.get("error") or "failed",
                          "message": entry.get("message", "")}


def prune(pages, now):
    return {page_id: entry for page_id, entry in pages.items()
            if now - int(entry.get("fetched_at") or 0) <= KEEP}
