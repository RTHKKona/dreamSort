# merged update state shared by the bar button, badges and dialog

from .gamebanana.updater.model import badge as gb_badge
from .gamebanana.updates import CHOICE, CURRENT, GONE, UNKNOWN, UPDATE
from .github.updates import NO_ASSET, UPDATE as GH_UPDATE, UNKNOWN as GH_UNKNOWN

ENGINE_MODULE_PREFIX = "engine_module:"
UPDATE_KINDS = ("update", "choice")


def target_label(folder_id):
    text = str(folder_id or "")
    if text.startswith(ENGINE_MODULE_PREFIX):
        return "engine module " + text[len(ENGINE_MODULE_PREFIX):]
    return text


def _gb_kind(item):
    status = item.get("status")
    file = item.get("file") or {}
    options = item.get("options") or []
    if status == UPDATE and (file.get("id") or options):
        return "update"
    if status == CHOICE and options:
        return "choice"
    if status == GONE and file.get("id"):
        return "update"
    if status == UNKNOWN and (options or file.get("id")):
        return "redownload"
    if status == UNKNOWN and item.get("knowledge") == "failed":
        return "failed"
    if status == GONE:
        return "gone"
    if status == UNKNOWN:
        return "unknown"
    if status == CURRENT:
        return "current"
    return ""


def _gh_kind(item):
    status = item.get("status")
    asset = item.get("asset") or {}
    options = item.get("options") or []
    if status == GH_UPDATE and asset.get("url"):
        return "update"
    if status == CHOICE and options:
        return "choice"
    if status == NO_ASSET:
        return "no_asset"
    if status == GH_UNKNOWN and item.get("knowledge") == "failed":
        return "failed"
    if status == GH_UNKNOWN:
        return "unknown"
    if status == CURRENT:
        return "current"
    return ""


def _pick(gb_item, gh_item):
    # one source per folder: gamebanana wins only when both offer an update
    if gb_item is None:
        return "github", gh_item, _gh_kind(gh_item)
    if gh_item is None:
        return "gamebanana", gb_item, _gb_kind(gb_item)
    gb_kind, gh_kind = _gb_kind(gb_item), _gh_kind(gh_item)
    if gb_kind in UPDATE_KINDS:
        return "gamebanana", gb_item, gb_kind
    if gh_kind in UPDATE_KINDS:
        return "github", gh_item, gh_kind
    if gb_kind == "redownload":
        return "gamebanana", gb_item, gb_kind
    if gb_kind in ("gone", "failed"):
        return "gamebanana", gb_item, gb_kind
    if gh_kind in ("no_asset", "failed"):
        return "github", gh_item, gh_kind
    if gb_kind == "unknown":
        return "gamebanana", gb_item, gb_kind
    if gh_kind == "unknown":
        return "github", gh_item, gh_kind
    return "gamebanana", gb_item, gb_kind


def _signature(kind, item):
    # rows with the same signature are the same offer on the same page
    options = tuple(str(option.get("id") or "")
                    for option in (item.get("options") or []))
    file_id = str((item.get("file") or {}).get("id") or "")
    return (kind, str(item.get("status") or ""),
            str(item.get("knowledge") or "fresh"), file_id, options,
            bool(item.get("ignored")))


def rows(gb_items, gh_items):
    # one logical update row per mod, coalescing same-page parts and sources
    gb_items = gb_items or {}
    gh_items = gh_items or {}
    folder_ids = list(dict.fromkeys(
        list(gb_items.keys()) + list(gh_items.keys())))
    groups = {}
    out = []
    for folder_id in folder_ids:
        gb_item = gb_items.get(folder_id)
        gh_item = gh_items.get(folder_id)
        source, item, kind = _pick(gb_item, gh_item)
        page_id = str(item.get("page_id") or "") if source == "gamebanana" else ""
        repo = str(item.get("repo") or "") if source == "github" else ""
        signature = _signature(kind, item)
        if source == "gamebanana" and page_id:
            key = ("gamebanana", page_id, signature)
        elif source == "github" and repo:
            key = ("github", repo, signature)
        else:
            key = None
        group = groups.get(key) if key is not None else None
        if group is not None:
            group["folder_ids"].append(folder_id)
            group["items"][folder_id] = item
            continue
        group = {"source": source, "folder_id": folder_id,
                 "folder_ids": [folder_id], "item": item,
                 "items": {folder_id: item}, "kind": kind,
                 "status": item.get("status") or "", "page_id": page_id,
                 "repo": repo, "signature": signature}
        out.append(group)
        if key is not None:
            groups[key] = group
    return out


def counts(gb_items, gh_items, merged=None):
    merged = rows(gb_items, gh_items) if merged is None else merged
    result = {"updates": 0, "choices": 0, "redownloads": 0, "failed": 0,
              "gone": 0, "no_asset": 0, "unknown": 0, "ignored": 0,
              "current": 0, "linked": len(merged)}
    for row in merged:
        kind = row["kind"]
        if kind in UPDATE_KINDS:
            result["updates"] += 1
        if kind == "choice":
            result["choices"] += 1
        elif kind == "redownload":
            result["redownloads"] += 1
        elif kind == "failed":
            result["failed"] += 1
        elif kind == "gone":
            result["gone"] += 1
        elif kind == "no_asset":
            result["no_asset"] += 1
        elif kind == "unknown":
            result["unknown"] += 1
        elif kind == "current":
            if row["item"].get("ignored"):
                result["ignored"] += 1
            else:
                result["current"] += 1
    return result


def _gh_badge(item):
    status = item.get("status")
    if status == GH_UPDATE:
        return ("update", "update")
    if status == CHOICE and item.get("options"):
        return ("choose", "update")
    if status == NO_ASSET:
        return ("no file", "muted")
    if status == GH_UNKNOWN and item.get("knowledge") == "failed":
        return ("check failed", "muted")
    return ("", "none")


def badges(gb_items, gh_items):
    # folder id -> badge, with actionable updates outranking diagnostics
    out = {}
    for row in rows(gb_items, gh_items):
        item = row["item"]
        if row["source"] == "gamebanana":
            state = gb_badge(item.get("status"), item.get("knowledge") or "")
        else:
            state = _gh_badge(item)
        if state[0]:
            for folder_id in row["folder_ids"]:
                out[folder_id] = state
    return out