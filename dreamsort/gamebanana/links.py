# sidecar records

import json
import logging
import os
import time

from ..storage.atomic import atomic_write_json
from ..rules.manifest import read_manifest
from .urls import page_url, parse_link

SIDECAR_NAME = ".dreamsort.json"


def record_path(mod_dir):
    return os.path.join(mod_dir, SIDECAR_NAME)


def read_record(mod_dir):
    # record next to the mod, None if absent or broken
    path = record_path(mod_dir)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_record(mod_dir, record):
    atomic_write_json(record_path(mod_dir), record)


def update_record(mod_dir):
    record = read_record(mod_dir) or {}
    if record.get("gb_mod_id"):
        return record
    manifest, _warnings = read_manifest(mod_dir)
    if not manifest:
        return record
    try:
        parsed = parse_link(manifest.get("page_url"))
    except ValueError:
        logging.getLogger(__name__).warning(
            "Invalid GameBanana URL in manifest for %s", mod_dir)
        return record
    mod_id = str((parsed or {}).get("mod_id") or "")
    if not mod_id.isdigit():
        return record
    record.update(gb_mod_id=mod_id, page_url=page_url(mod_id),
                  gb_manifest_version=manifest.get("version") or "")
    return record


def gamebanana_records(folders):
    # folder id -> install directory, including non-primary Recomp rows
    records = {}
    for folder_id, path in folders.items():
        record = update_record(path) if path else None
        if record and record.get("gb_mod_id"):
            records[folder_id] = record
    return records


def build_record(mod_id, file_id, filename, md5, file_date, version,
                 known_ids=None, category="", super_category="", tags=None):
    # what gets remembered for later update checks
    record = {
        "gb_mod_id": str(mod_id or ""),
        "gb_file_id": str(file_id or ""),
        "filename": filename or "",
        "md5": md5 or "",
        "installed_file_date": file_date or "",
        "version": version or "",
        "page_url": page_url(mod_id) if mod_id else "",
        "installed_at": int(time.time()),
    }
    category = str(category or "").strip()
    super_category = str(super_category or "").strip()
    if category:
        record["gb_category"] = category
    if super_category:
        record["gb_super_category"] = super_category
    cleaned_tags = []
    seen_tags = set()
    for tag in tags or ():
        text = str(tag or "").strip()
        key = text.casefold()
        if text and key not in seen_tags:
            seen_tags.add(key)
            cleaned_tags.append(text)
    if cleaned_tags:
        record["gb_tags"] = cleaned_tags
    # every file the page offered now, so a later check can tell new from old
    known = [str(value) for value in (known_ids or []) if str(value or "")]
    if known:
        record["gb_known_file_ids"] = sorted(set(known), key=_as_int)
    return record


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
