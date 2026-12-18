# tool registry and archive import

import os
import posixpath
import shutil
import tempfile
import time

from ..helpers.archive import (
    EXECUTABLE_EXTS, SCRIPT_EXTS, ArchiveSafetyError, archive_kind, list_members,
    safe_extract,
)
from ..helpers.layout import sanitize_name
from ..storage import config_path, read_config, write_config

SELF_TOOL_ID = "20124"        # dreamSort itself
BUNDLED_ARC = "24820"         # arcBarber, shipped natively in dreamSort
LAUNCHABLE_EXTS = {".exe"} | SCRIPT_EXTS
SKIP_NAMES = {"unins000.exe", "uninstall.exe", "uninstaller.exe"}


def app_root():
    return os.path.dirname(config_path())


def tools_root():
    return os.path.join(app_root(), "tools")


def read_registry():
    data = read_config().get("tools")
    return dict(data) if isinstance(data, dict) else {}


def write_registry(registry):
    config = read_config()
    config["tools"] = dict(registry)
    write_config(config)


def save_tool(record):
    registry = read_registry()
    registry[str(record["tool_id"])] = record
    write_registry(registry)
    return record


def tool_dir(record):
    relative = str(record.get("dir") or "").replace("\\", "/")
    if not relative or relative.startswith("../") or relative == "..":
        return ""
    base = os.path.normcase(os.path.abspath(app_root()))
    full = os.path.abspath(os.path.join(app_root(), *relative.split("/")))
    if not os.path.normcase(full).startswith(base + os.sep):
        return ""
    return full


def entry_path(record):
    folder = tool_dir(record)
    entry = str(record.get("entry") or "").replace("\\", "/")
    if not folder or not entry:
        return ""
    full = os.path.abspath(os.path.join(folder, *entry.split("/")))
    if not os.path.normcase(full).startswith(
            os.path.normcase(folder) + os.sep):
        return ""
    return full


def _normalize_members(names):
    out = []
    for name in names or ():
        clean = str(name or "").replace("\\", "/").strip("/")
        if clean and not clean.startswith("../") and "/../" not in clean:
            out.append(clean)
    return out


def wrapper_prefix(names):
    # a single top-level folder holding every file (arcBarber-v1.3/...)
    tops = {name.split("/", 1)[0] for name in names}
    if len(tops) != 1:
        return ""
    top = next(iter(tops))
    if not any(name != top and name.startswith(top + "/") for name in names):
        return ""
    if any("/" not in name for name in names):
        return ""
    return top + "/"


def inspect_archive(archive):
    # what is inside before anything is extracted
    base = os.path.basename(str(archive or ""))
    if (posixpath.splitext(base)[1].lower() in LAUNCHABLE_EXTS
            and archive_kind(archive) == "unknown"):
        # a bare .exe / .bat download is its own entry
        return {"members": [base], "prefix": "", "executables": [base],
                "entries": [base], "standalone": True}
    try:
        members = _normalize_members(name for name, _size in list_members(archive))
    except ArchiveSafetyError as exc:
        raise ValueError(str(exc))
    prefix = wrapper_prefix(members)
    members = [name[len(prefix):] for name in members] if prefix else members
    executables = []
    entries = []
    for name in members:
        base = name.rsplit("/", 1)[-1]
        ext = posixpath.splitext(base)[1].lower()
        if ext in EXECUTABLE_EXTS:
            executables.append(name)
        if ext in LAUNCHABLE_EXTS and base.casefold() not in SKIP_NAMES:
            entries.append(name)
    return {
        "members": members,
        "prefix": prefix,
        "executables": sorted(executables),
        "entries": sorted(entries, key=lambda name: (
            0 if posixpath.splitext(name)[1].lower() == ".exe" else 1,
            name.count("/"), name.casefold())),
    }


def rank_entries(entries, tool_name):
    # a top-level exe named like the tool wins; then shallow exes; scripts last
    wanted = sanitize_name(tool_name or "", fallback="").casefold()

    def score(name):
        depth = name.count("/")
        base = posixpath.splitext(name.rsplit("/", 1)[-1])[0].casefold()
        ext = posixpath.splitext(name)[1].lower()
        matches = bool(wanted) and (wanted in base or base in wanted)
        return (0 if ext == ".exe" else 1, 0 if matches else 1,
                depth, name.casefold())

    return sorted(entries, key=score)


def needs_entry_choice(info, tool_name):
    entries = rank_entries(info.get("entries") or [], tool_name)
    exes = [name for name in entries
            if posixpath.splitext(name)[1].lower() == ".exe"]
    return len(exes) > 1


def default_entry(info, tool_name):
    entries = rank_entries(info.get("entries") or [], tool_name)
    if not entries:
        return ""
    return entries[0]


def tool_folder_name(profile):
    tool_id = str(profile.get("tool_id") or profile.get("mod_id") or "")
    name = sanitize_name(profile.get("name") or "", fallback="")
    if not name:
        name = "tool-%s" % (tool_id or "import")
    return name


def import_tool(archive, profile, file_payload, entry, registry=None):
    # extract, move into tools/<name>, record it; raises ValueError on bad input
    tool_id = str(profile.get("tool_id") or profile.get("mod_id") or "")
    if not tool_id:
        raise ValueError("This tool has no GameBanana id.")
    info = inspect_archive(archive)
    if not info["entries"]:
        raise ValueError("This archive has no executable, .bat or .cmd to run.")
    entry = str(entry or default_entry(info, profile.get("name")))
    if entry not in info["entries"]:
        raise ValueError("The chosen entry point is not in this archive.")
    root = tools_root()
    os.makedirs(root, exist_ok=True)
    folder_name = tool_folder_name(profile)
    staging = tempfile.mkdtemp(prefix="tool-",
                               dir=os.path.join(app_root(), "downloads")
                               if os.path.isdir(os.path.join(app_root(), "downloads"))
                               else root)
    try:
        if info.get("standalone"):
            os.makedirs(staging, exist_ok=True)
            shutil.copy2(archive, os.path.join(staging, entry))
            source = staging
        else:
            try:
                safe_extract(archive, staging, allow_executables=True)
            except ArchiveSafetyError as exc:
                raise ValueError(str(exc))
            source = staging
            if info["prefix"]:
                candidate = os.path.join(staging, *info["prefix"].rstrip("/").split("/"))
                if os.path.isdir(candidate):
                    source = candidate
            else:
                tops = os.listdir(staging)
                if len(tops) == 1 and os.path.isdir(os.path.join(staging, tops[0])):
                    source = os.path.join(staging, tops[0])
        extracted_entry = os.path.join(source, *entry.split("/"))
        if not os.path.isfile(extracted_entry):
            raise ValueError("The chosen entry point was not extracted.")
        destination = os.path.join(root, folder_name)
        fresh = destination + ".new"
        if os.path.exists(fresh):
            shutil.rmtree(fresh, ignore_errors=True)
        shutil.copytree(source, fresh)
        if os.path.exists(destination):
            shutil.rmtree(destination)
        os.replace(fresh, destination)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    directory = os.path.relpath(destination, app_root()).replace("\\", "/")
    known = [str(item.get("id")) for item in (profile.get("files") or [])
             if str(item.get("id") or "")]
    record = {
        "tool_id": tool_id,
        "name": str(profile.get("name") or folder_name),
        "version": str(profile.get("version")
                       or file_payload.get("version") or ""),
        "page_url": str(profile.get("page_url") or ""),
        "file_id": str(file_payload.get("id") or ""),
        "filename": str(file_payload.get("name") or ""),
        "md5": str(file_payload.get("md5") or ""),
        "dir": directory,
        "entry": entry,
        "installed_at": int(time.time()),
        "known_file_ids": sorted(set(known)),
    }
    save_tool(record)
    return record


def record_bundled_arcbarber(profile, file_payload):
    # the GameBanana arcBarber is the tool dreamSort already ships
    record = {
        "tool_id": BUNDLED_ARC,
        "bundled": "arcbarber",
        "name": str(profile.get("name") or "arcBarber"),
        "version": str(profile.get("version")
                       or file_payload.get("version") or ""),
        "page_url": str(profile.get("page_url") or ""),
        "file_id": str(file_payload.get("id") or ""),
        "filename": str(file_payload.get("name") or ""),
        "md5": str(file_payload.get("md5") or ""),
        "installed_at": int(time.time()),
    }
    save_tool(record)
    return record


def remove_tool(tool_id):
    registry = read_registry()
    record = registry.pop(str(tool_id), None)
    if record is None:
        return False
    folder = tool_dir(record)
    if folder and os.path.isdir(folder):
        shutil.rmtree(folder, ignore_errors=True)
    write_registry(registry)
    return True