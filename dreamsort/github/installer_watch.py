# installer-managed repos: release awareness without load-order updates

import json
import os

from ..gamebanana.links import read_record
from ..rules.versions import compare_versions, parse_version
from .catalog import (
    BUILTIN_SOURCES, installer_asset, is_installer_managed,
)

DE_MANIFEST_ID = "scrimas/mhgu-definitive-edition"


def installer_sources():
    return [dict(source) for source in BUILTIN_SOURCES
            if source.get("installer_managed")]


def installer_row_key(source):
    return "installer:%s/%s" % (
        str(source.get("owner") or "").lower(),
        str(source.get("repo") or "").lower())


def local_installed(source, mods_roots):
    # read mod.json or the sidecar tag of an installer-managed install
    owner = str(source.get("owner") or "").lower()
    repo = str(source.get("repo") or "").lower()
    manifest_id = DE_MANIFEST_ID if (owner, repo) == (
        "scrimas", "mhgu-definitive-edition") else ""
    best_version, best_path = "", ""
    seen = set()
    for root in mods_roots or ():
        if not root or root in seen or not os.path.isdir(root):
            continue
        seen.add(root)
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            folder = os.path.join(root, name)
            if not os.path.isdir(folder):
                continue
            version = ""
            mod_json = os.path.join(folder, "mod.json")
            if manifest_id and os.path.isfile(mod_json):
                try:
                    with open(mod_json, "r", encoding="utf-8") as handle:
                        data = json.load(handle)
                except (OSError, ValueError):
                    data = {}
                if (isinstance(data, dict)
                        and str(data.get("id") or "").lower() == manifest_id):
                    version = str(data.get("version") or "").strip()
            if not version:
                gh = (read_record(folder) or {}).get("github") or {}
                if (str(gh.get("owner") or "").lower() == owner
                        and str(gh.get("repo") or "").lower() == repo):
                    version = str(gh.get("tag") or "").lstrip("vV")
            if not version:
                continue
            if (not best_version
                    or compare_versions(parse_version(version),
                                        parse_version(best_version)) > 0):
                best_version, best_path = version, folder
    return {"installed_version": best_version, "path": best_path}


def build_item(source, entry, local):
    # one installer notice row, kept separate from load-order updater items
    release = (entry or {}).get("release") or {}
    tag = str(release.get("tag") or "")
    installed = str((local or {}).get("installed_version") or "")
    row = {
        "folder_id": installer_row_key(source),
        "source": "installer",
        "name": source.get("name") or source.get("repo") or "",
        "repo": "%s/%s" % (source.get("owner") or "", source.get("repo") or ""),
        "status": "unknown",
        "knowledge": "never",
        "tag": tag,
        "installed_tag": installed,
        "page_url": release.get("html_url") or "",
        "asset": installer_asset(release),
        "error": "",
        "path": (local or {}).get("path") or "",
    }
    if entry and entry.get("error"):
        row.update(knowledge="failed", error=str(entry.get("message") or ""))
        return row
    if not release or not tag:
        return row
    row["knowledge"] = "fresh"
    if not installed:
        row["status"] = "not_installed"
    elif compare_versions(parse_version(tag), parse_version(installed)) > 0:
        row["status"] = "update_available"
    else:
        row["status"] = "up_to_date"
    return row


__all__ = ["installer_sources", "is_installer_managed", "installer_row_key",
           "local_installed", "build_item"]
