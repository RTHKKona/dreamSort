# portable app folder archives built from a release download

import os
import shutil
import tempfile
import time
import zipfile

try:
    import py7zr
except ImportError:  # optional backend
    py7zr = None

PORTABLE_DIRS = ("downloads", "update_cache")


def build_portable(source_path, raw_name, out_path):
    # release file at the archive root plus empty runtime folders
    low = str(raw_name or "").lower()
    part = out_path + ".part"
    try:
        if low.endswith(".exe") or low.endswith("-linux-x64"):
            _build_7z(source_path, raw_name, part)
        elif low.endswith(".zip"):
            _build_zip(source_path, part)
        else:
            raise ValueError("No portable folder format for %s." % raw_name)
        os.replace(part, out_path)
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
    return out_path


def _empty_dirs():
    root = tempfile.mkdtemp(prefix="ds_portable_")
    for name in PORTABLE_DIRS:
        os.makedirs(os.path.join(root, name))
    return root


def _build_7z(source_path, raw_name, out_path):
    if py7zr is None:
        raise ValueError("Install 'py7zr' to build the portable .7z.")
    root = _empty_dirs()
    try:
        # fast preset: the release executable is already compressed data
        filters = [{"id": py7zr.FILTER_LZMA2, "preset": 1}]
        with py7zr.SevenZipFile(out_path, "w", filters=filters) as archive:
            archive.write(source_path, raw_name)
            for name in PORTABLE_DIRS:
                archive.write(os.path.join(root, name), name)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _build_zip(source_path, out_path):
    # keeps bundle symlinks and modes by copying the zip entries as they are
    with zipfile.ZipFile(source_path) as source:
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as target:
            for info in source.infolist():
                name = info.filename.replace("\\", "/")
                if name.startswith("/") or ".." in name.split("/"):
                    continue
                data = source.read(info)
                target.writestr(info, data)
            stamp = time.localtime()[:6]
            for folder in PORTABLE_DIRS:
                entry = zipfile.ZipInfo(folder + "/", date_time=stamp)
                entry.create_system = 3
                entry.external_attr = (0o40755 << 16) | 0x10
                target.writestr(entry, b"")