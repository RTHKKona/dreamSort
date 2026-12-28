# manifest-less Forge detection
#
# basically since forge won't get a manifest, this is needed to not let the other dependencies blow up.

import json
import os
import re
import struct

from ..helpers.archive import list_members
from ..helpers.layout import find_mod_root
from .model import ModRules

FORGE_ID = "fexty12573/forge" # My goat Fexty!!
RECOMP_WARNING = "Forge should not be installed on Recomp."
_LOADER = os.path.join("exefs", "subsdk9")
_DATA_DIR = os.path.join("romfs", "nativeNX", "forge")
_SIDECAR = ".dreamsort.json"

# release archives are named "forge-vX.Y.Z", with an optional order prefix
_FOLDER_VERSION = re.compile(
    r"forge[\s._-]*v?(\d+(?:\.\d+){1,3}(?:[-_][0-9a-z.]+)?)$", re.I)
_SEMVER = re.compile(rb"\d+\.\d+\.\d+(?:-[0-9a-z.]+)?")
# CI builds stamp a placeholder instead of a release version
_BAD_STAMP = re.compile(r"0\.0\.0(?:-gunknown)?$")


def has_loader(mod_dir):
    return bool(mod_dir) and os.path.isfile(os.path.join(mod_dir, _LOADER))


def is_forge(mod_dir):
    # loader plus its data dir, both present in every release
    return has_loader(mod_dir) and os.path.isdir(
        os.path.join(mod_dir, _DATA_DIR))


# install warning: the Switch loader can break a Recomp mods folder

def _parts(name):
    return [part for part in str(name).replace("\\", "/").split("/")
            if part not in ("", ".")]


def _carries_loader(names):
    # every release ships exefs/subsdk9, whatever folder wraps it
    for name in names:
        parts = _parts(name)
        if (len(parts) >= 2 and parts[-1].casefold() == "subsdk9"
                and parts[-2].casefold() == "exefs"):
            return True
    return False


def _prefixed(path, prefix):
    parts = _parts(prefix)
    return os.path.join(path, *parts) if parts else path


def _folder_is_forge(path, prefix=""):
    # wrappers like forge-v2.0.0/exefs/subsdk9 are the normal case
    root = _prefixed(path, prefix)
    if has_loader(root):
        return True
    try:
        found = find_mod_root(root)
    except OSError:
        return False
    source = found.get("source") or ""
    if has_loader(source):
        return True
    for name in found.get("variants") or ():
        # a container installed whole: one of the roots may still be Forge
        candidate = os.path.join(source, str(name))
        if has_loader(candidate):
            return True
        try:
            inner = find_mod_root(candidate)
        except OSError:
            continue
        if has_loader(inner.get("source") or ""):
            return True
    return False


def _archive_is_forge(path, prefix="", member_paths=None):
    try:
        names = [name for name, _size in list_members(path)]
    except Exception:
        # rar and unreadable archives are rechecked after extraction
        return False
    if member_paths is not None:
        wanted = {str(name).replace("\\", "/") for name in member_paths}
        names = [name for name in names
                 if str(name).replace("\\", "/") in wanted]
    elif prefix:
        stem = "/".join(_parts(prefix)) + "/"
        names = [name for name in names
                 if str(name).replace("\\", "/").startswith(stem)]
    return _carries_loader(names)


def install_is_forge(path, prefix="", member_paths=None):
    # what an install would put under mods/, folder or archive
    path = str(path or "").strip().strip('"')
    if not path or not os.path.exists(path):
        return False
    if os.path.isdir(path):
        return _folder_is_forge(path, prefix)
    return _archive_is_forge(path, prefix, member_paths)


def warns_install(mode, path, prefix="", member_paths=None):
    # Recomp links its own Forge; standalone Forge can break mods there, but
    # some niche mods need it, so the UI warns and lets the user decide
    if str(mode or "").strip().lower() != "recomp":
        return False
    return install_is_forge(path, prefix, member_paths)


def _lz4_decompress(raw, size):
    # LZ4 block decoder
    out = bytearray()
    index = 0
    while index < len(raw):
        token = raw[index]
        index += 1
        literal_length = token >> 4
        if literal_length == 15:
            while True:
                byte = raw[index]
                index += 1
                literal_length += byte
                if byte != 255:
                    break
        out += raw[index:index + literal_length]
        index += literal_length
        if index >= len(raw):
            break
        offset = raw[index] | (raw[index + 1] << 8)
        index += 2
        match_length = token & 15
        if match_length == 15:
            while True:
                byte = raw[index]
                index += 1
                match_length += byte
                if byte != 255:
                    break
        match_length += 4
        cursor = len(out) - offset
        for _ in range(match_length):
            out.append(out[cursor])
            cursor += 1
    return bytes(out[:size])


def _nso_segments(data):
    # NSO0: three segment headers; a flag bit means LZ4 compressed
    flags = struct.unpack_from("<I", data, 0x0C)[0]
    segments = []
    for index, header_offset in enumerate((0x10, 0x20, 0x30)):
        file_offset, _mem_offset, decompressed_size, _module_size = \
            struct.unpack_from("<IIII", data, header_offset)
        compressed_size = struct.unpack_from("<I", data, 0x60 + index * 4)[0]
        blob = data[file_offset:file_offset + compressed_size]
        if flags & (1 << index):
            blob = _lz4_decompress(blob, decompressed_size)
        segments.append(blob)
    return segments


def _embedded_version(mod_dir):
    try:
        with open(os.path.join(mod_dir, _LOADER), "rb") as handle:
            data = handle.read()
        if data[:4] != b"NSO0":
            return None
        for blob in _nso_segments(data):
            for match in re.finditer(rb"About Forge", blob):
                found = _SEMVER.search(blob[match.start():match.start() + 128])
                if not found or _BAD_STAMP.match(found.group().decode()):
                    continue
                return found.group().decode()
    except (OSError, IndexError, struct.error, ValueError):
        return None
    return None


def _folder_version(mod_dir):
    match = _FOLDER_VERSION.search(os.path.basename(
        os.path.normpath(mod_dir)).lower())
    return match.group(1) if match else None


def _sidecar_version(mod_dir):
    try:
        with open(os.path.join(mod_dir, _SIDECAR), "r",
                  encoding="utf-8") as handle:
            record = json.load(handle)
        tag = str((record or {}).get("github", {}).get("tag") or "").strip()
    except (OSError, ValueError, AttributeError):
        return None
    return tag[1:] if tag.startswith("v") else tag or None


def detect_forge(mod_dir):
    # {"id", "version", "version_source"} or None when not Forge
    if not mod_dir or not is_forge(mod_dir):
        return None
    for source, lookup in (("binary", _embedded_version),
                           ("folder", _folder_version),
                           ("github", _sidecar_version)):
        version = lookup(mod_dir)
        if version:
            return {"id": FORGE_ID, "version": version,
                    "version_source": source}
    return {"id": FORGE_ID, "version": None, "version_source": None}


def rules_for_folder(mod_dir):
    # synthesized rules so a manifest-less Forge satisfies dependencies
    info = detect_forge(mod_dir)
    if info is None:
        return None
    return ModRules(
        mod_id=FORGE_ID,
        version=info["version"],
        name="Forge",
        authors=("Fexty",),
        description="An environment for linking, runtime hooking and code patching in Monster Hunter Generations Ultimate.",
    )
