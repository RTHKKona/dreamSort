import os
import posixpath

from ..helpers.archive import (ArchiveSafetyError, MAX_ENTRIES, list_members,
                               read_members)
from ..helpers.layout import sanitize_name
from ..manifest_files import is_manifest_name, is_root_manifest
from ..rules.manifest import parse_manifest_text

CONTENT_ROOTS = {"romfs", "exefs", "data", "patch", "plugins"}
MOD_MARKERS = {"mod", "mods"}
MODULE_MARKERS = {
    "engine_modules", "recomp_modules", "recomp_module", "modules",
}
MODULE_EXTENSIONS = {".dll", ".so"}
SKIP_ROOTS = {"__macosx", ".ds_store", "thumbs.db"}

ROOT_GROUP_NAME = "Mod"            # stored fallback; the UI shows the mod name
LEGACY_ROOT_NAME = "Mod principal"


def is_root_group(group):
    # the group that owns the whole archive, judged by id not by label
    group = group or {}
    group_id = str(group.get("id") or "")
    if group_id:
        return group_id.rsplit(":", 1)[-1] == "__root__"
    return str(group.get("name") or "") in ("", LEGACY_ROOT_NAME)


def root_group_label(profile, group):
    # what the picker and records call a group: root group = the mod's name
    group = group or {}
    if not is_root_group(group) and not group.get("single_mod"):
        return str(group.get("name") or ROOT_GROUP_NAME)
    name = str((profile or {}).get("name") or "").strip()
    if name:
        return name
    stored = str(group.get("name") or "").strip()
    if stored and stored != LEGACY_ROOT_NAME:
        return stored
    return ROOT_GROUP_NAME


def _normalize_member(name):
    normalized = name.replace("\\", "/").strip("/")
    parts = tuple(part for part in normalized.split("/") if part)
    if not parts or any(part in (".", "..") for part in parts):
        return ()
    return parts


def _category_hint(profile):
    if not isinstance(profile, dict):
        return ""
    names = [profile.get("super_category"), profile.get("category")]
    names.extend(profile.get("sections") or [])
    names.extend(profile.get("tags") or [])
    for name in names:
        normalized = "".join(
            character for character in str(name or "").casefold()
            if character.isalnum())
        if normalized in ("recompmodule", "recompmodules",
                          "enginemodule", "enginemodules"):
            return "module"
        if normalized in ("recompplugins", "recomponly"):
            return "mod"
    return ""


def _classify_member(parts):
    lower = [part.casefold().replace("-", "_").replace(" ", "_")
             for part in parts]
    content_index = next(
        (index for index, part in enumerate(lower)
         if part in CONTENT_ROOTS), None)
    module_index = next(
        (index for index, part in enumerate(lower)
         if part in MODULE_MARKERS
         and not any(previous in CONTENT_ROOTS
                     for previous in lower[:index])), None)
    mod_index = next(
        (index for index, part in enumerate(lower)
         if part in MOD_MARKERS
         and not any(previous in CONTENT_ROOTS
                     for previous in lower[:index])), None)

    if module_index is not None:
        tail = parts[module_index + 1:]
        if not tail:
            return None
        if (len(tail) == 1
                and tail[0].casefold() in ("enabled.txt", "load_order.txt")):
            return None
        if len(tail) > 1:
            root = parts[:module_index + 2]
            module_name = tail[0]
        else:
            root = parts[:module_index + 1]
            module_name = os.path.splitext(tail[0])[0]
        return "module", root, module_name

    if content_index is not None:
        root = parts[:content_index]
        if mod_index is not None and content_index <= mod_index:
            root = parts[:mod_index + 1]
        return "mod", root, ""

    suffix = posixpath.splitext(parts[-1])[1].casefold()
    if suffix in MODULE_EXTENSIONS:
        return "module", parts[:-1], posixpath.splitext(parts[-1])[0]
    return None


def _fallback_groups(names, category_hint):
    prefixes = set()
    top_level = set()
    has_top_files = False
    for name in names:
        parts = _normalize_member(name)
        if not parts:
            continue
        top_level.add(parts[0])
        has_top_files = has_top_files or len(parts) == 1

    folders = {name for name in top_level if name.casefold() not in SKIP_ROOTS}
    if not has_top_files and len(folders) > 1:
        prefixes.update(folders)
    else:
        prefixes.add("")

    kind = category_hint or "unknown"
    module_files = [
        name for name in names
        if posixpath.splitext(name.replace("\\", "/"))[1].casefold()
        in MODULE_EXTENSIONS
    ]
    module_name = (posixpath.splitext(
        posixpath.basename(module_files[0].replace("\\", "/")))[0]
        if len(module_files) == 1 else "")
    return [{
        "id": "%s:%s" % (kind, prefix or "__root__"),
        "name": (module_name if kind == "module" and module_name else
                 prefix.replace("/", " / ") if prefix else ROOT_GROUP_NAME),
        "member_prefix": prefix,
        "member_paths": [
            name for name in names
            if (not prefix
                or name.replace("\\", "/").startswith(prefix + "/")
                or ("/" not in name.replace("\\", "/")
                    and is_manifest_name(name)))
        ],
        "default_enabled": True,
        "install_kind": kind,
        "module_name": (module_name if kind == "module" else ""),
        "has_manifest": _has_root_manifest(names, prefix),
    } for prefix in sorted(prefixes, key=str.casefold)]


def _group_relative(name, prefix):
    # member path relative to the group's folder, None when outside it
    normalized = str(name or "").replace("\\", "/")
    prefix = str(prefix or "").rstrip("/")
    if not prefix:
        return normalized
    if normalized.startswith(prefix + "/"):
        return normalized[len(prefix) + 1:]
    return None


def _root_manifest(names, prefix, loose_root=False):
    # the manifest that owns this group's root, not a nested one
    prefix = str(prefix or "").rstrip("/")
    for name in names or ():
        relative = _group_relative(name, prefix)
        if relative is None:
            if not (loose_root and prefix):
                continue
            relative = str(name or "").replace("\\", "/")
        if is_root_manifest(relative):
            return name
    return None


def _has_root_manifest(names, prefix):
    # a root manifest inside the group, or a loose one beside it
    return bool(_root_manifest(names, prefix, loose_root=True))


def member_names(path):
    # every file inside a folder or an archive, posix style
    if os.path.isdir(path):
        names = []
        for base, dirs, files in os.walk(path):
            dirs[:] = [name for name in dirs
                       if name.casefold() not in SKIP_ROOTS]
            for name in files:
                rel = os.path.relpath(os.path.join(base, name), path)
                names.append(rel.replace("\\", "/"))
                if len(names) > MAX_ENTRIES:
                    raise ValueError("This folder contains too many files.")
        return names
    try:
        return [name for name, _size in list_members(path)]
    except ArchiveSafetyError as exc:
        raise ValueError("Could not inspect the archive: %s" % exc) from exc


def inspect_package_groups(path, profile=None):
    names = member_names(path)
    if len(names) > MAX_ENTRIES:
        raise ValueError("This package contains too many files.")
    if not names:
        raise ValueError("This package contains no files.")

    groups = _groups_from_names(names, profile)
    _attach_manifests(groups, path)
    return groups


def _root_manifest_member(group):
    # the manifest that owns this group's root, not a nested one
    return _root_manifest(group.get("member_paths") or (),
                          group.get("member_prefix") or "")


def _read_texts(path, names):
    # one archive open for every manifest, solid blocks are slow to reopen
    out = {}
    if os.path.isdir(path):
        for name in names:
            try:
                with open(os.path.join(path, *name.split("/")), "r",
                          encoding="utf-8-sig", errors="replace") as handle:
                    out[name] = handle.read(1 << 20)
            except OSError:
                continue
        return out
    for name, blob in read_members(path, names).items():
        out[name] = blob.decode("utf-8-sig", "replace")
    return out


def _attach_manifests(groups, path):
    wanted = [name for name in (_root_manifest_member(group)
                                for group in groups) if name]
    if not wanted:
        return
    texts = _read_texts(path, wanted)
    for group in groups:
        name = _root_manifest_member(group)
        text = texts.get(name) if name else None
        if text is None:
            continue
        data, _warnings = parse_manifest_text(text, name)
        if not data:
            continue
        group["manifest"] = {
            "id": str(data.get("id") or ""),
            "name": str(data.get("name") or ""),
            "version": str(data.get("version") or ""),
            "page_url": str(data.get("page_url") or ""),
            "conflicts": dict(data.get("conflicts") or {}),
        }


def groups_are_alternatives(groups):
    # one mod shipped in N flavours, versus one mod shipped in parts
    if len(groups) < 2:
        return False
    if any(group.get("install_kind") != "mod" for group in groups):
        return False
    manifests = [group.get("manifest") or {} for group in groups]
    ids = [str(manifest.get("id") or "").strip() for manifest in manifests]
    if not all(ids) or len(set(ids)) != len(ids):
        return False
    known = set(ids)
    if all(known - {mod_id} <= set(manifest.get("conflicts") or {})
           for mod_id, manifest in zip(ids, manifests)):
        return True
    pages = [str(manifest.get("page_url") or "").strip()
             for manifest in manifests]
    return bool(all(pages)) and len(set(pages)) == 1


def batch_holds_separate_mods(groups):
    # several files from one page are whole mods of their own when each
    # archive carries its own root manifest; parts share one identity or
    # carry none at all, and those still belong in a single folder
    if len(groups or ()) < 2:
        return False
    ids = [str((group.get("manifest") or {}).get("id") or "").strip()
           for group in groups]
    return all(ids) and len(set(ids)) == len(ids)


def separate_mod_name(profile_name, name, group, taken):
    # one folder per mod: prefer the name this file would get on its own,
    # fall back to the part's own manifest name, then number it
    manifest_name = str((group.get("manifest") or {}).get("name")
                        or "").strip()
    candidates = [name]
    if manifest_name and manifest_name != name:
        if group.get("exclusive") or name == profile_name:
            candidates.insert(0, manifest_name)
        else:
            candidates.append(manifest_name)
    for candidate in candidates:
        if sanitize_name(candidate) not in taken:
            return candidate
    base = candidates[0]
    suffix = 2
    while sanitize_name("%s (%d)" % (base, suffix)) in taken:
        suffix += 1
    return "%s (%d)" % (base, suffix)


def exclusive_bundle_names(path):
    # a folder or archive holding several complete mods that declare each
    # other; installing it as one mod would switch every flavour on at once
    try:
        groups = inspect_package_groups(path)
    except Exception:
        return []
    if len(groups) < 2 or not groups_are_alternatives(groups):
        return []
    return [str(group.get("name") or group.get("member_prefix") or "?")
            for group in groups]


def _groups_from_names(names, profile=None):
    groups = {}
    unclassified = []
    for name in names:
        parts = _normalize_member(name)
        if not parts or parts[0].casefold() in SKIP_ROOTS:
            continue
        classification = _classify_member(parts)
        if classification is None:
            unclassified.append(name)
            continue
        kind, root, module_name = classification
        key = (kind, root)
        group = groups.setdefault(key, {
            "id": "%s:%s" % (kind, "/".join(root) or "__root__"),
            "name": (module_name or (root[-1] if root else ROOT_GROUP_NAME)),
            "member_prefix": "/".join(root),
            "member_paths": [],
            "default_enabled": True,
            "install_kind": kind,
            "module_name": module_name,
            "has_manifest": False,
        })
        if (kind == "module" and root
                and module_name.casefold() == root[-1].casefold()):
            # <name>/<name>.dll is the module, the others are its libraries
            group["name"] = group["module_name"] = module_name
        group["member_paths"].append(name)

    if not groups:
        return _fallback_groups(names, _category_hint(profile))

    # Keep sidecar manifests with the mod payload, not with a module binary.
    manifests = [name for name in names if is_manifest_name(name)]
    mod_groups = [group for group in groups.values()
                  if group["install_kind"] == "mod"]
    owned_prefixes = [group["member_prefix"].rstrip("/") + "/"
                      for group in groups.values() if group["member_prefix"]]
    # a manifest inside another group's folder belongs to that group
    loose_manifests = [
        name for name in manifests
        if not any(name.replace("\\", "/").startswith(prefix)
                   for prefix in owned_prefixes)]
    for group in mod_groups:
        own = group["member_prefix"].rstrip("/") + "/"
        group["member_paths"].extend(
            name for name in manifests
            if name not in group["member_paths"]
            and (name in loose_manifests
                 or (group["member_prefix"]
                     and name.replace("\\", "/").startswith(own))))
        group["has_manifest"] = _has_root_manifest(
            group["member_paths"], group["member_prefix"])

    for name in unclassified:
        parts = _normalize_member(name)
        if not parts:
            continue
        candidates = [
            group for group in groups.values()
            if group["member_prefix"]
            and name.replace("\\", "/").startswith(
                group["member_prefix"].rstrip("/") + "/")
        ]
        if candidates:
            group = max(candidates,
                        key=lambda candidate: len(candidate["member_prefix"]))
            if group["install_kind"] in ("mod", "module"):
                group["member_paths"].append(name)

    optional_roots = set()
    for group in groups.values():
        root = group["member_prefix"]
        if not root:
            continue
        parent = root.split("/")[:-1]
        for name in unclassified:
            parts = _normalize_member(name)
            if (len(parts) > len(parent) + 1
                    and list(parts[:len(parent)]) == parent):
                sibling = "/".join(parts[:len(parent) + 1])
                if sibling != root and parts[len(parent)].casefold() not in (
                        "docs", "documentation"):
                    optional_roots.add((group["install_kind"], sibling))

    for kind, prefix in sorted(optional_roots):
        if (kind, tuple(prefix.split("/"))) in groups:
            # a real group already owns this folder, its manifest is not extra
            continue
        member_paths = [
            name for name in unclassified
            if name.replace("\\", "/").startswith(prefix.rstrip("/") + "/")
        ]
        if not member_paths:
            continue
        groups[(kind, tuple(prefix.split("/")))] = {
            "id": "%s:%s" % (kind, prefix),
            "name": prefix.replace("/", " / "),
            "member_prefix": prefix,
            "member_paths": member_paths,
            "default_enabled": False,
            "install_kind": kind,
            "module_name": os.path.basename(prefix) if kind == "module" else "",
            "has_manifest": _has_root_manifest(member_paths, prefix),
        }

    return sorted(groups.values(),
                  key=lambda group: (group["install_kind"],
                                     group["member_prefix"].casefold(),
                                     group["name"].casefold()))
