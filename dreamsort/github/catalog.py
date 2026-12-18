# github sources, asset roles and portable bundle names

import os
import re
import sys

from ..gamebanana.policy import archive_usable

BUILTIN_SOURCES = (
    {
        "owner": "Scrimas",
        "repo": "MHGU-Definitive-Edition",
        "name": "MHGU Definitive Edition",
        "kind": "mod",
        "builtin": True,
    },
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
)

ARCHIVE_EXTS = (".zip", ".7z", ".rar")
INSTALLER_EXTS = (".exe", ".msi", ".appimage", ".dmg", ".pkg")
METADATA_EXTS = (".json", ".txt", ".md", ".sha256", ".sig", ".asc")
PORTABLE_SUFFIXES = (("-portable.tar.gz", ".tar.gz", "Portable folder (.tar.gz)"),
                     ("-portable.7z", ".7z", "Portable folder (.7z)"),
                     ("-portable.zip", ".zip", "Portable folder (.zip)"))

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
                ".exe", ".msi", ".dmg", ".pkg"):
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
    # same family first, then the shortest usable archive
    usable = usable_install_assets(release)
    want = str(installed_asset or "").strip()
    if want:
        match = next((asset for asset in usable
                      if asset["name"].lower() == want.lower()), None)
        if match:
            return match
        family = asset_family(want)
        related = [asset for asset in usable
                   if asset_family(asset["name"]) == family]
        if related:
            return sorted(related, key=lambda asset: (
                len(asset["name"]), asset["name"].lower()))[0]
    if usable:
        return sorted(usable, key=lambda asset: (
            len(asset["name"]), asset["name"].lower()))[0]
    return None


def portable_name(name):
    # portable archive name and option label for an app release file
    raw = str(name or "").strip()
    low = raw.lower()
    for ext in (".tar.gz", ".tgz", ".zip", ".exe"):
        if low.endswith(ext):
            base = raw[:len(raw) - len(ext)]
            if ext == ".exe":
                return base + "-portable.7z", "Portable folder (.7z)"
            if ext == ".zip":
                return base + "-portable.zip", "Portable folder (.zip)"
            return base + "-portable.tar.gz", "Portable folder (.tar.gz)"
    return "", ""


def portable_format(name):
    low = _low(name)
    if low.endswith(".7z"):
        return "7z"
    if low.endswith(".tar.gz"):
        return "tar.gz"
    if low.endswith(".zip"):
        return "zip"
    return ""


def platform_of(name):
    low = _low(name)
    if "windows" in low or low.endswith(".exe"):
        return "windows"
    if "macos" in low or "osx" in low or "darwin" in low:
        return "macos"
    if "linux" in low or low.endswith((".tar.gz", ".tgz", ".appimage")):
        return "linux"
    return ""


def current_platform():
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "linux"
    return ""


PLATFORM_TITLES = {
    "windows": "WINDOWS",
    "linux": "LINUX",
    "macos": "MACOS",
}


def raw_app_label(name):
    low = _low(name)
    if low.endswith(".exe"):
        return "Release executable (.exe)"
    if low.endswith((".tar.gz", ".tgz")):
        return "Release archive (.tar.gz)"
    if low.endswith(".zip"):
        return "Release archive (.zip)"
    return "Release file"


def installer_label(name):
    low = _low(name)
    ext = os.path.splitext(low)[1]
    if "arm64" in low or "aarch64" in low:
        arch = "arm64"
    elif any(token in low for token in ("x86_64", "x64", "amd64")):
        arch = "x64"
    else:
        arch = ""
    if ext == ".appimage":
        system = "Linux"
    elif ext == ".dmg":
        system = "macOS"
    elif ext in (".exe", ".msi"):
        system = "Windows"
    else:
        system = ""
    bits = " ".join(bit for bit in (system, arch) if bit)
    if not bits:
        return "Installer"
    return "Installer — %s (%s)" % (bits, ext)


def sha256_of(asset):
    # GitHub asset digest ("sha256:...") as the bare hex digest
    digest = str((asset or {}).get("digest") or "").strip()
    if digest.lower().startswith("sha256:"):
        return digest.split(":", 1)[1].strip().lower()
    return ""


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
        order = [platform] + [name for name in ("windows", "linux", "macos",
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

    # mod repos: installable archives first, installers next, notes last
    ranked = {"mod": 0, "installer": 1, "bundle": 2, "extras": 3, "other": 4}
    ordered = []
    for asset in assets:
        role = asset_role(asset["name"], source_kind)
        if role == "metadata":
            continue
        ordered.append((ranked.get(role, 4), role, asset))
    ordered.sort(key=lambda item: item[0])
    first = True
    for _rank, role, asset in ordered:
        name = asset["name"]
        size = int(asset.get("size") or 0)
        if role == "mod":
            if not archive_usable(name):
                continue
            rows.append({"role": "install", "title": "Install mod",
                         "filename": name, "size": size,
                         "checked": first, "asset": asset})
            first = False
        elif role == "installer":
            rows.append({"role": "save", "title": installer_label(name),
                         "filename": name, "size": size, "checked": False,
                         "asset": asset})
        elif role == "bundle":
            rows.append({"role": "muted",
                         "title": "Installer update bundle — only for the installer",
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