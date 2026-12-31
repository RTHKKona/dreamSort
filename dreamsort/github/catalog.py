# github sources, asset roles and portable bundle names

import os
import platform
import re
import sys

from ..gamebanana.policy import archive_usable

BUILTIN_SOURCES = (
    {
        "owner": "Fexty12573",
        "repo": "forge",
        "name": "Forge",
        "kind": "mod",
        "builtin": True,
    },
    {
        "owner": "RTHKKona",
        "repo": "dreamSort",
        "name": "dreamSort",
        "kind": "app",
        "builtin": True,
    },
    {
        "owner": "Scrimas",
        "repo": "MHGU-Definitive-Edition",
        "name": "MHGU Definitive Edition",
        "kind": "mod",
        "installer_managed": True,
        "builtin": True,
    },
    {
        "owner": "JustAnOldModder",
        "repo": "MHGU-Custom-Quest-Generator",
        "name": "MHGU Custom Quest Generator",
        "kind": "tool",
        "builtin": True,
    },
)

ARCHIVE_EXTS = (".zip", ".7z", ".rar")
INSTALLER_EXTS = (".exe", ".msi", ".appimage")
METADATA_EXTS = (".json", ".txt", ".md", ".sha256", ".sig", ".asc")

_VERSION = re.compile(r"(?<![0-9a-z])v?\d+(?:\.\d+)+(?:[-+._][0-9a-z]+)*", re.I)
_ICONS = re.compile(r"(?:^|[-_.])icons?(?:[-_.]|$)")


def _low(name):
    return str(name or "").strip().casefold()


def asset_role(name, source_kind="mod"):
    # what dreamSort can do with one release asset
    low = _low(name)
    if not low:
        return "other"
    if low.endswith(METADATA_EXTS) or low.startswith(("sha256sums", "checksums")):
        return "metadata"
    if source_kind == "app" and low.endswith("-linux-x64"):
        return "app"
    if low.endswith((".tar.gz", ".tgz")):
        return "app" if source_kind == "app" else "other"
    if low.endswith(INSTALLER_EXTS):
        return "app" if source_kind == "app" else "installer"
    if low.endswith(ARCHIVE_EXTS):
        if source_kind == "app":
            return "app"
        if "installer-only" in low or "installer_only" in low:
            return "bundle"
        if _ICONS.search(low):
            return "extras"
        return "mod"
    return "other"


def asset_family(name):
    # version-free file name, so 5.0 and 6.0 copies of one asset match
    low = _low(name)
    for ext in (".tar.gz", ".tgz", ".appimage", ".zip", ".7z", ".rar",
                ".exe", ".msi"):
        if low.endswith(ext):
            low = low[:-len(ext)]
            break
    if low.endswith("-portable"):
        low = low[:-len("-portable")]
    low = _VERSION.sub("", low)
    return re.sub(r"[-_.\s]+", "-", low).strip("-")


def usable_install_assets(release):
    # archives a mod install can open, without installers or extras
    out = []
    for asset in (release or {}).get("assets") or []:
        name = str(asset.get("name") or "")
        if asset_role(name, "mod") == "mod" and archive_usable(name):
            out.append(asset)
    return out


def pick_install_asset(release, installed_asset=""):
    # same family first, then the shortest usable archive for this PC
    usable = usable_install_assets(release)
    local = [asset for asset in usable
             if platform_of(asset["name"]) in ("", current_platform())]
    pool = local or usable
    want = str(installed_asset or "").strip()
    if want:
        match = next((asset for asset in pool
                      if asset["name"].lower() == want.lower()), None)
        if match:
            return match
        family = asset_family(want)
        related = [asset for asset in pool
                   if asset_family(asset["name"]) == family]
        if related:
            return sorted(related, key=lambda asset: (
                len(asset["name"]), asset["name"].lower()))[0]
    if pool:
        return sorted(pool, key=lambda asset: (
            len(asset["name"]), asset["name"].lower()))[0]
    return None


def portable_name(name):
    # portable archive name and option label for an app release file
    raw = str(name or "").strip()
    low = raw.lower()
    if low.endswith(("-linux-x64", ".appimage")):
        return raw + "-portable.7z", "Portable folder (.7z)"
    if low.endswith(".exe"):
        return raw[:-4] + "-portable.7z", "Portable folder (.7z)"
    return "", ""


def platform_of(name):
    low = _low(name)
    if "windows" in low or low.endswith(".exe"):
        return "windows"
    if "linux" in low or low.endswith((".tar.gz", ".tgz", ".appimage")):
        return "linux"
    return ""


def current_platform():
    if sys.platform == "win32":
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    return ""


def arch_of(name):
    low = _low(name)
    if "arm64" in low or "aarch64" in low:
        return "arm64"
    if any(token in low for token in ("x86_64", "x64", "amd64")):
        return "x64"
    return ""


def current_arch():
    return arch_of(platform.machine())


PLATFORM_TITLES = {
    "windows": "WINDOWS",
    "linux": "LINUX",
}


def raw_app_label(name):
    low = _low(name)
    if low.endswith(".exe"):
        return "Release executable (.exe)"
    if low.endswith(("-linux-x64", ".appimage")):
        return "Release executable (Linux)"
    if low.endswith((".tar.gz", ".tgz")):
        return "Release archive (.tar.gz)"
    if low.endswith(".zip"):
        return "Release archive (.zip)"
    return "Release file"


def installer_label(name):
    low = _low(name)
    ext = os.path.splitext(low)[1]
    arch = arch_of(name)
    if ext == ".appimage":
        system = "Linux"
    elif ext in (".exe", ".msi"):
        system = "Windows"
    else:
        system = ""
    bits = " ".join(bit for bit in (system, arch) if bit)
    if not bits:
        return "Installer"
    return "Installer — %s (%s)" % (bits, ext)


def is_installer_managed(source):
    # builtin flag, or a custom entry pointing at an installer-managed repo
    if not source:
        return False
    if source.get("installer_managed"):
        return True
    owner = _low(source.get("owner"))
    repo = _low(source.get("repo"))
    return any(_low(item["owner"]) == owner and _low(item["repo"]) == repo
               for item in BUILTIN_SOURCES if item.get("installer_managed"))


def is_installer_repo(owner, repo):
    return is_installer_managed({"owner": owner, "repo": repo})


def sha256_of(asset):
    # GitHub asset digest ("sha256:...") as the bare hex digest
    digest = str((asset or {}).get("digest") or "").strip()
    if digest.lower().startswith("sha256:"):
        return digest.split(":", 1)[1].strip().lower()
    return ""


def tool_asset_platform(name):
    # platform tag written in tool archive names, "" when platform-neutral
    low = _low(name)
    if "windows" in low or low.endswith(".exe"):
        return "windows"
    if any(token in low for token in ("macos", "darwin", "osx")):
        return "macos"
    if "linux" in low:
        return "linux"
    return ""


def tool_asset_matches(name, target_platform):
    tagged = tool_asset_platform(name)
    if tagged and tagged != target_platform:
        return False
    host_arch = current_arch() or "x64"
    arch = arch_of(name)
    return not arch or arch == host_arch


def _tool_options(assets, platform):
    # pc tools: host build(s) importable into More > Tools, other OSes muted
    usable = [asset for asset in assets
              if asset_role(asset["name"], "tool") == "mod"
              and archive_usable(asset["name"])]
    local = sorted(
        [asset for asset in usable
         if tool_asset_matches(asset["name"], platform)],
        key=lambda asset: (len(asset["name"]), asset["name"].lower()))
    local_names = {id(asset) for asset in local}
    others = [asset for asset in usable if id(asset) not in local_names]
    rows = []
    first = True
    for asset in local:
        rows.append({"role": "tool", "title": "Install tool",
                     "filename": asset["name"],
                     "size": int(asset.get("size") or 0),
                     "checked": first, "asset": asset})
        first = False
    for asset in others:
        rows.append({"role": "muted",
                     "title": "Other platform (not for this PC)",
                     "filename": asset["name"],
                     "size": int(asset.get("size") or 0), "asset": asset})
    for asset in assets:
        role = asset_role(asset["name"], "tool")
        if role in ("mod", "metadata"):
            continue
        if role == "installer":
            rows.append({"role": "save", "title": installer_label(asset["name"]),
                         "filename": asset["name"],
                         "size": int(asset.get("size") or 0),
                         "checked": False, "asset": asset})
        elif role == "bundle":
            title = "Installer update bundle - only for the installer"
            rows.append({"role": "muted", "title": title,
                         "filename": asset["name"],
                         "size": int(asset.get("size") or 0), "asset": asset})
        else:
            rows.append({"role": "muted",
                         "title": "Other release file (not queued)",
                         "filename": asset["name"],
                         "size": int(asset.get("size") or 0), "asset": asset})
    return rows


def installer_asset(release, platform=None):
    # best host installer executable for an installer-managed repo
    platform = current_platform() if platform is None else platform
    assets = [asset for asset in (release or {}).get("assets") or []
              if asset.get("name")
              and asset_role(asset["name"]) == "installer"
              and platform_of(asset["name"]) in ("", platform)]
    if not assets:
        return None
    host_arch = current_arch() or "x64"
    assets.sort(key=lambda asset: (
        arch_of(asset["name"]) not in ("", host_arch),
        len(asset["name"]), asset["name"].lower()))
    return assets[0]


def release_options(release, source, platform=None):
    # option rows for one release: headers, queueable rows and muted notes
    source_kind = (source or {}).get("kind") or "mod"
    platform = current_platform() if platform is None else platform
    assets = [asset for asset in (release or {}).get("assets") or []
              if asset.get("name")]
    rows = []
    if source_kind == "app":
        groups = {}
        for asset in assets:
            if asset_role(asset["name"], "app") != "app":
                continue
            key = platform_of(asset["name"]) or "other"
            groups.setdefault(key, []).append(asset)
        order = [platform] + [name for name in ("windows", "linux",
                                                "other") if name != platform]
        first = True
        for key in order:
            items = groups.get(key) or []
            if not items:
                continue
            title = PLATFORM_TITLES.get(key, key.upper())
            if key == platform:
                title += " (THIS PC)"
            rows.append({"role": "header", "title": title})
            # the first portable row is preselected: make it one that runs here
            items.sort(key=lambda asset: arch_of(asset["name"]) != current_arch())
            for asset in items:
                bundle, label = portable_name(asset["name"])
                if bundle:
                    rows.append({
                        "role": "portable",
                        "title": label,
                        "filename": bundle,
                        "source_name": asset["name"],
                        "source_size": int(asset.get("size") or 0),
                        "checked": first,
                        "asset": asset,
                    })
                    first = False
                rows.append({
                    "role": "save",
                    "title": raw_app_label(asset["name"]),
                    "filename": asset["name"],
                    "size": int(asset.get("size") or 0),
                    "checked": False,
                    "asset": asset,
                })
        return rows

    if source_kind == "tool":
        return _tool_options(assets, platform)

    # mod repos: installable archives first, installers next, notes last
    ranked = {"mod": 0, "installer": 1, "bundle": 2, "extras": 3, "other": 4}
    installer_managed = is_installer_managed(source)
    host_arch = current_arch() or "x64"
    ordered = []
    for asset in assets:
        role = asset_role(asset["name"], source_kind)
        if role == "metadata":
            continue
        rank = ranked.get(role, 4)
        local_rank = 0
        if installer_managed and role == "installer":
            rank = -1
            local_rank = 0 if (
                platform_of(asset["name"]) in ("", platform)
                and arch_of(asset["name"]) in ("", host_arch)) else 1
        ordered.append((rank, local_rank, role, asset))
    ordered.sort(key=lambda item: (item[0], item[1]))
    first = True
    installer_picked = False
    for _rank, _local_rank, role, asset in ordered:
        name = asset["name"]
        size = int(asset.get("size") or 0)
        if role == "mod":
            if not archive_usable(name):
                continue
            rows.append({
                "role": "install",
                "title": ("Manual archive (bypasses installer)"
                          if installer_managed else "Install mod"),
                "filename": name, "size": size,
                "checked": (first and not installer_managed), "asset": asset})
            first = False
        elif role == "installer":
            local = (platform_of(name) in ("", platform)
                     and arch_of(name) in ("", host_arch))
            pick = bool(installer_managed and local and not installer_picked)
            rows.append({"role": "save", "title": installer_label(name),
                         "filename": name, "size": size, "checked": pick,
                         "asset": asset})
            if pick:
                installer_picked = True
        elif role == "bundle":
            rows.append({"role": "muted",
                         "title": "Installer update bundle - only for the installer",
                         "filename": name, "size": size, "asset": asset})
        elif role == "extras":
            rows.append({"role": "muted",
                         "title": "Extras (not installable)",
                         "filename": name, "size": size, "asset": asset})
        else:
            rows.append({"role": "muted",
                         "title": "Other release file (not queued)",
                         "filename": name, "size": size, "asset": asset})
    return rows
