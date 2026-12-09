# manifest reconciliation when a batch merges into one mod folder

import copy
import json
import os

from .. import app_logging
from ..rules.manifest import (MAX_BYTES, load_manifest_json,
                              merge_txt_manifests, parse_manifest_text)
from ..storage.atomic import atomic_write_text


def _read(path):
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return None
        with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
            return handle.read(MAX_BYTES)
    except OSError:
        return None


def _manifest_id(text, name):
    data, _notes = parse_manifest_text(text, name)
    return (data or {}).get("id") or "?"


def _union(base, extra):
    # base wins scalars, declarations add up
    merged = copy.deepcopy(base)
    for key, value in extra.items():
        current = merged.get(key)
        if current in (None, "", [], {}):
            merged[key] = copy.deepcopy(value)
        elif (key.casefold() in ("requires", "conflicts")
              and isinstance(current, dict) and isinstance(value, dict)):
            for reference, entry in value.items():
                current.setdefault(reference, copy.deepcopy(entry))
    return merged


def merge_manifest_files(existing, incoming):
    """Fold a later part's root manifest into the one already staged."""
    base_text = _read(existing)
    extra_text = _read(incoming)
    name = os.path.basename(existing)
    if base_text is None or extra_text is None:
        app_logging.warning(
            "Kept the first manifest, duplicate is unreadable: %s", name)
        return False
    if name.casefold().endswith(".json"):
        try:
            base = load_manifest_json(base_text)
            extra = load_manifest_json(extra_text)
        except ValueError:
            app_logging.warning(
                "Kept the first manifest, duplicate is not valid json: %s",
                name)
            return False
        if not isinstance(base, dict) or not isinstance(extra, dict):
            app_logging.warning(
                "Kept the first manifest, duplicate is not an object: %s",
                name)
            return False
        merged = _union(base, extra)
        if merged != base:
            atomic_write_text(existing, json.dumps(
                merged, ensure_ascii=False, indent=2) + "\n")
    else:
        merged_text = merge_txt_manifests(base_text, extra_text)
        if merged_text != base_text:
            atomic_write_text(existing, merged_text)
    app_logging.info(
        "Merged duplicate manifest %s: %s + %s", name,
        _manifest_id(base_text, name), _manifest_id(extra_text, name))
    return True
