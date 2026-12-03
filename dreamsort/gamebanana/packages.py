import os
import posixpath
import zipfile

from ..helpers.archive import MAX_ENTRIES

CONTENT_ROOTS = {"romfs", "exefs", "data", "patch", "plugins"}
MOD_MARKERS = {"mod", "mods"}
MODULE_MARKERS = {
    "engine_modules", "recomp_modules", "recomp_module", "modules",
}
MODULE_EXTENSIONS = {".dll", ".so"}
MANIFEST_NAMES = {"manifest.json", "manifest.txt"}
SKIP_ROOTS = {"__macosx", ".ds_store", "thumbs.db"}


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
    for name in names:
        normalized = "".join(
            character for character in str(name or "").casefold()
            if character.isalnum())
        if normalized == "recompmodule":
            return "module"
        if normalized == "recompplugins":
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
                 prefix.replace("/", " / ") if prefix else "Mod principal"),
        "member_prefix": prefix,
        "member_paths": [
            name for name in names
            if (not prefix
                or name.replace("\\", "/").startswith(prefix + "/")
                or ("/" not in name.replace("\\", "/")
                    and posixpath.basename(name.replace("\\", "/")).casefold()
                    in MANIFEST_NAMES))
        ],
        "default_enabled": True,
        "install_kind": kind,
        "module_name": (module_name if kind == "module" else ""),
        "has_manifest": _has_root_manifest(names, prefix),
    } for prefix in sorted(prefixes, key=str.casefold)]


def _has_root_manifest(names, prefix):
    prefix = prefix.rstrip("/")
    for name in names:
        normalized = name.replace("\\", "/")
        if prefix and normalized.startswith(prefix + "/"):
            normalized = normalized[len(prefix) + 1:]
        elif prefix:
            if "/" in normalized:
                continue
        if ("/" not in normalized
                and posixpath.basename(normalized).casefold()
                in MANIFEST_NAMES):
            return True
    return False


def inspect_package_groups(path, profile=None):
    try:
        with zipfile.ZipFile(path) as archive:
            names = [info.filename for info in archive.infolist()
                     if not info.is_dir()]
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError("Could not inspect the GameBanana ZIP: %s" % exc) from exc
    if len(names) > MAX_ENTRIES:
        raise ValueError("GameBanana ZIP contains too many files.")
    if not names:
        raise ValueError("GameBanana ZIP contains no files.")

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
            "name": (module_name or (root[-1] if root else "Mod principal")),
            "member_prefix": "/".join(root),
            "member_paths": [],
            "default_enabled": True,
            "install_kind": kind,
            "module_name": module_name,
            "has_manifest": False,
        })
        group["member_paths"].append(name)

    if not groups:
        return _fallback_groups(names, _category_hint(profile))

    # Keep sidecar manifests with the mod payload, not with a module binary.
    manifests = [
        name for name in names
        if posixpath.basename(name.replace("\\", "/")).casefold()
        in MANIFEST_NAMES
    ]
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
