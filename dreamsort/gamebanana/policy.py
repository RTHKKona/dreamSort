# what we accept off gamebanana

import json
import os
import re

from .. import mod_presets
from ..helpers.archive import archive_kind, rar_backend
from ..manifest_files import PRIMARY_MANIFEST_NAME, is_manifest_name
from ..rules.manifest import CURRENT_MANIFEST_VERSION
from .packages import is_root_group

RECOMP_ONLY_SECTIONS = {"recompplugins", "recomponly"}
MODULE_SECTIONS = {
    "recompmodule", "recompmodules", "enginemodule", "enginemodules",
}
MHGU_GAME_ID = "17088"
MHGU_GAME_HINTS = {"monsterhuntergenerationsultimate", "mhgu"}
# GameBanana stores the marker HTML-entity encoded, so match each glyph literal
# or encoded: < &lt;, & &amp;, > &gt;
_CONSTRUCTION_RE = re.compile(
    r"(?:<|&lt;)(?:&|&amp;)\*hotdog\^(?:>|&gt;)")


def _norm(text):
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


TOOL_FILE_EXTS = {".exe", ".bat", ".cmd"}


def archive_usable(filename):
    # rar needs an external tool, no point queuing what we cannot open
    kind = archive_kind(filename)
    if kind == "unknown":
        return False
    if kind == "rar" and not rar_backend():
        return False
    return True


def tool_file_usable(filename):
    # tool pages also ship single executables, not only archives
    if archive_usable(filename):
        return True
    return os.path.splitext(str(filename or ""))[1].lower() in TOOL_FILE_EXTS


def check_tool_files(profile):
    files = profile.get("files") or []
    if not files:
        return "No files are attached to that GameBanana page."
    if any(tool_file_usable(file.get("name")) for file in files):
        return None
    return ("That tool's files are not zip, 7z, rar or exe, so they cannot "
            "be imported.")


def _section_names(profile):
    names = [profile.get("super_category"), profile.get("category")]
    names.extend(profile.get("sections") or [])
    names.extend(profile.get("tags") or [])
    return [name for name in names if name]


def check_game(profile):
    game = profile.get("game") or {}
    if not game.get("id") and not game.get("name"):
        return None
    if str(game.get("id") or "") == MHGU_GAME_ID:
        return None
    if _norm(game.get("name")) in MHGU_GAME_HINTS:
        return None
    if _norm(game.get("abbrev")) == "mhgu":
        return None
    return "That mod is for %s, not Monster Hunter Generations Ultimate." % (
        game.get("name") or "another game")


def check_section(profile, mode=None):
    names = _section_names(profile)
    if any(_norm(name) in MODULE_SECTIONS for name in names):
        if mode not in (None, "recomp"):
            return ("Recomp Modules can only be installed in MHGU Recomp mode. "
                    "Switch to Recomp before downloading this module.")
    return None


def check_files(profile):
    files = profile.get("files") or []
    if not files:
        return "No files are attached to that GameBanana page."
    if any(archive_usable(file.get("name")) for file in files):
        return None
    names = [file.get("name") or "" for file in files]
    if any(archive_kind(name) == "rar" for name in names):
        return ("That mod only offers a .rar and no RAR tool was found; "
                "install 7-Zip (7z or unrar on PATH) to use it.")
    return "That mod's files are not zip, 7z or rar, so they cannot be installed."


def check_construction(profile):
    # the catalog shows text or description, so check both
    for field in ("text", "description"):
        if _CONSTRUCTION_RE.search(str(profile.get(field) or "")):
            return ("This mod is still under construction, so it cannot be "
                    "downloaded yet.")
    return None


def strip_marker(text):
    # the marker is ours to read, not the user's to see
    text = _CONSTRUCTION_RE.sub("", str(text or ""))
    # html collapses runs of spaces anyway, and plain text reads better tight
    text = re.sub(r"[ \t]{2,}", " ", text)
    return re.sub(r"<p(?:\s[^>]*)?>\s*</p>", "", text, flags=re.IGNORECASE)


def manifest_at_root(folder):
    # the 1-click requirement, checked where the details panel reads it
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    return any(is_manifest_name(name) for name in names)


def write_generated_manifest(folder, metadata):
    if manifest_at_root(folder):
        return False
    path = os.path.join(folder, PRIMARY_MANIFEST_NAME)
    try:
        with open(path, "x", encoding="utf-8") as handle:
            json.dump(metadata, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except FileExistsError:
        if manifest_at_root(folder):
            return False
        raise
    except OSError as exc:
        raise OSError("Could not generate %s: %s"
                      % (PRIMARY_MANIFEST_NAME, exc)) from exc
    return True


def generated_manifest_metadata(profile, group, file_id=""):
    profile = profile or {}
    group_id = str(group.get("id") or "")
    mod_id = str(profile.get("mod_id") or "")
    identity = mod_id if mod_id.isdigit() else str(
        profile.get("name") or "mod")
    identity = re.sub(r"[^a-z0-9._-]+", "-", identity.lower()).strip("-._")
    if not identity:
        identity = re.sub(r"[^a-z0-9._-]+", "-", str(file_id).lower())
        identity = identity.strip("-._") or "download"
    suffix = ""
    if group_id and not is_root_group(group) and not group.get("single_mod"):
        suffix = "-" + re.sub(
            r"[^a-z0-9._-]+", "-", group_id.lower()).strip("-._")
    name = str(profile.get("name") or group.get("name")
               or "GameBanana Mod")
    group_name = str(group.get("name") or "")
    if group_name and not is_root_group(group) and not group.get("single_mod"):
        name = "%s - %s" % (name, group_name)
    authors = profile.get("author")
    if isinstance(authors, str):
        authors = [authors] if authors.strip() else []
    elif not isinstance(authors, list):
        authors = []
    metadata = {
        "manifest_version": CURRENT_MANIFEST_VERSION,
        "id": "gamebanana/mod-%s%s" % (identity, suffix),
        "name": name,
        "authors": [str(author).strip() for author in authors
                    if str(author).strip()],
        "page_url": str(profile.get("page_url") or ""),
    }
    version = str(profile.get("version") or "").strip()
    if version:
        metadata["version"] = version
    description = strip_marker(str(profile.get("description") or "")).strip()
    if description:
        metadata["description"] = description
    category = mod_presets.category_from_gamebanana(
        profile.get("category"), profile.get("super_category"))
    if category:
        metadata["category"] = category
    if mode_for_profile(profile) == "recomp":
        metadata["targets"] = ["recomp"]
    return metadata


def mode_for_profile(profile):
    # these sections only MHGU Recomp can load
    names = _section_names(profile or {})
    if any(_norm(name) in RECOMP_ONLY_SECTIONS | MODULE_SECTIONS
           for name in names):
        return "recomp"
    return None


def is_recomp_module(profile):
    return any(_norm(name) in MODULE_SECTIONS
               for name in _section_names(profile or {}))


def check_profile(profile, mode=None):
    # first reason that blocks, None when the page passes
    if not isinstance(profile, dict):
        return "GameBanana did not return a usable page."
    return (check_game(profile) or check_section(profile, mode)
            or check_construction(profile) or check_files(profile))


def check_tool_profile(profile):
    # tools skip the mod-only section and construction gates
    if not isinstance(profile, dict):
        return "GameBanana did not return a usable page."
    return check_game(profile) or check_tool_files(profile)
