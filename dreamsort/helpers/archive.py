# safe extraction

import os
import re
import shutil
import subprocess
import tempfile
import zipfile

from ..manifest_files import ROOT_MANIFEST_NAMES

try:
    import py7zr
    PY7ZR_SUPPORT = True
except ImportError:  # optional backend
    py7zr = None
    PY7ZR_SUPPORT = False

try:
    from py7zr.callbacks import ExtractCallback as _SevenZipCallback
except ImportError:  # py7zr below 0.21 has no callback class
    _SevenZipCallback = None

# loose caps so a bad archive cannot fill the drive
MAX_TOTAL_BYTES = 2 * 1024 ** 3
MAX_ENTRIES = 20000
MAX_RATIO = 100
RATIO_FLOOR = 64 * 1024 ** 2

EXECUTABLE_EXTS = {
    ".exe", ".dll", ".elf", ".so", ".bat", ".cmd", ".msi",
    ".scr", ".ps1", ".sh", ".app", ".jar", ".com",
}

# scripts a user can still agree to install
SCRIPT_EXTS = {".bat", ".cmd", ".ps1"}

SKIP_TOP = {"__macosx", ".ds_store", "thumbs.db"}

# dot-name: _top_entries and is_scratch_name already ignore it
SCRATCH_DIR = ".ds_pull"


def _blocked(ext, allow_scripts, allow_module=False, allow_executables=False):
    # scripts only go through once the risk prompt was accepted
    if allow_executables:
        return False  # tool imports list binaries in their own confirm dialog
    return ext in EXECUTABLE_EXTS and not (
        (allow_scripts and ext in SCRIPT_EXTS)
        or (allow_module and ext in {".dll", ".so"}))


if _SevenZipCallback is not None:
    class _SevenZipProgress(_SevenZipCallback):
        # py7zr wants an ExtractCallback instance, a plain function is refused
        def __init__(self, total, progress):
            super().__init__()
            self.total = max(total, 1)
            self.progress = progress
            self.done = 0

        def report_start_preparation(self):
            self.progress(0, self.total)

        def report_start(self, processing_file_path, processing_bytes):
            pass  # the tick comes when an entry is finished

        def report_update(self, decompressed_bytes):
            pass

        def report_end(self, processing_file_path, processed_bytes):
            self.done += 1
            self.progress(min(self.done, self.total), self.total)

        def report_warning(self, message):
            pass

        def report_postprocess(self):
            pass



class ArchiveSafetyError(Exception):
    # archive failed the safety checks
    pass


def archive_kind(path):
    # rough type from the suffix
    ext = os.path.splitext(path)[1].lower()
    if ext == ".zip":
        return "zip"
    if ext == ".7z":
        return "7z"
    if ext == ".rar":
        return "rar"
    return "unknown"


def rar_backend():
    # find something that can read rar
    for cli in ("7z", "7za", "7zr", "unrar"):
        found = shutil.which(cli)
        if found:
            return [found]
    return None


def list_members(path):
    # [(name, size)] without unpacking; zip and 7z only
    kind = archive_kind(path)
    if kind == "zip":
        try:
            with zipfile.ZipFile(path) as archive:
                return [(info.filename, info.file_size)
                        for info in archive.infolist() if not info.is_dir()]
        except (OSError, zipfile.BadZipFile) as exc:
            raise ArchiveSafetyError("Could not read the ZIP archive: %s" % exc)
    if kind == "7z":
        if py7zr is None:
            raise ArchiveSafetyError("Install 'py7zr' to open .7z archives.")
        try:
            with py7zr.SevenZipFile(path, mode="r") as archive:
                return [(info.filename,
                         int(getattr(info, "uncompressed", 0) or 0))
                        for info in archive.list()
                        if not getattr(info, "is_directory", False)]
        except ArchiveSafetyError:
            raise
        except Exception as exc:
            raise ArchiveSafetyError("Could not read the 7z archive: %s" % exc)
    raise ArchiveSafetyError("Cannot list the members of this file type.")


def read_members(path, names, max_bytes=1024 * 1024):
    # {name: bytes} for the requested members; {} when nothing matched
    wanted = [str(name).replace("\\", "/") for name in names]
    out = {}
    if not wanted:
        return out
    kind = archive_kind(path)
    if kind == "zip":
        try:
            with zipfile.ZipFile(path) as archive:
                for name in wanted:
                    try:
                        data = archive.read(name)
                    except KeyError:
                        continue
                    if len(data) <= max_bytes:
                        out[name] = data
        except (OSError, zipfile.BadZipFile):
            return {}
        return out
    if kind == "7z" and py7zr is not None:
        # py7zr 1.x dropped read(); extracting into a temp dir works on both
        try:
            with py7zr.SevenZipFile(path, mode="r") as archive:
                listing = {info.filename for info in archive.list()
                           if not getattr(info, "is_directory", False)}
                hits = [name for name in wanted if name in listing]
                if not hits:
                    return out
                if hasattr(archive, "reset"):
                    archive.reset()
                scratch = tempfile.mkdtemp(prefix="ds_read_")
                try:
                    try:
                        archive.extract(path=scratch, targets=hits,
                                        recursive=False)
                    except TypeError:  # no targets support
                        archive.reset()
                        archive.extractall(path=scratch)
                    for name in hits:
                        full = os.path.join(
                            scratch, *[p for p in name.split("/") if p])
                        if not os.path.isfile(full):
                            continue
                        if os.path.getsize(full) > max_bytes:
                            continue
                        with open(full, "rb") as handle:
                            out[name] = handle.read()
                finally:
                    shutil.rmtree(scratch, ignore_errors=True)
        except Exception:
            return out
    return out


def _safe_join(root, member_name):
    # keep the member inside root
    norm = os.path.normpath(member_name).replace("\\", "/")
    if norm in (".", ""):
        raise ArchiveSafetyError("Archive has an invalid entry path.")
    if norm.startswith("../") or norm == "..":
        raise ArchiveSafetyError("Archive tries to escape the mods folder.")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise ArchiveSafetyError("Archive uses an absolute path.")
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ArchiveSafetyError("Archive tries to escape the mods folder.")
    target = os.path.join(root, *parts)
    root_abs = os.path.normcase(os.path.abspath(root))
    if not os.path.normcase(os.path.abspath(target)).startswith(root_abs + os.sep) \
            and os.path.normcase(os.path.abspath(target)) != root_abs:
        raise ArchiveSafetyError("Archive entry lands outside the mods folder.")
    return target


def _is_symlink_attr(external_attr):
    # unix mode bits live in the high word
    mode = (external_attr >> 16) & 0o170000
    return mode == 0o120000


def _validate_extracted_tree(dest_dir, archive_size=0, allow_scripts=False,
                             allow_module=False, allow_executables=False):
    # walk what came out and check it again
    total = 0
    count = 0
    offenders = []
    root_abs = os.path.normcase(os.path.abspath(dest_dir))
    for root, dirs, files in os.walk(dest_dir, followlinks=False):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_TOP]
        for name in dirs:
            full = os.path.join(root, name)
            if os.path.islink(full):
                raise ArchiveSafetyError("Archive contains a link: %s" % name)
            if not os.path.normcase(os.path.abspath(full)).startswith(root_abs + os.sep):
                raise ArchiveSafetyError("Archive entry lands outside the mods folder.")
        for name in files:
            full = os.path.join(root, name)
            if not os.path.normcase(os.path.abspath(full)).startswith(root_abs + os.sep):
                raise ArchiveSafetyError("Archive entry lands outside the mods folder.")
            count += 1
            if count > MAX_ENTRIES:
                raise ArchiveSafetyError("Archive contains too many files.")
            try:
                if os.path.islink(full):
                    raise ArchiveSafetyError("Archive contains a link: %s" % name)
                total += os.path.getsize(full)
            except OSError:
                continue
            if total > MAX_TOTAL_BYTES:
                raise ArchiveSafetyError("Archive unpacks to too much data.")
            ext = os.path.splitext(name)[1].lower()
            if _blocked(ext, allow_scripts, allow_module, allow_executables):
                offenders.append(name)
    if offenders:
        raise ArchiveSafetyError(
            "Archive contains executable files (%s); not installing it."
            % ", ".join(sorted(set(offenders))[:5]))
    # only meaningful once there is a packed size to compare against
    if archive_size and total > max(archive_size * MAX_RATIO, RATIO_FLOOR):
        raise ArchiveSafetyError("Archive unpacks far beyond its packed size.")


def _extract_zip(path, dest_dir, allow_scripts=False, progress=None,
                 member_prefix=None, member_paths=None, allow_module=False,
                 allow_executables=False):
    try:
        archive = zipfile.ZipFile(path, "r")
    except (zipfile.BadZipFile, OSError):
        raise ArchiveSafetyError("Could not read the ZIP archive.")
    with archive:
        entries = [info for info in archive.infolist() if not info.is_dir()]
        allowed = set(member_paths or ())
        # screen the manifest before writing anything
        if len(entries) > MAX_ENTRIES:
            raise ArchiveSafetyError("Archive contains too many files.")
        if member_paths is not None:
            selected = [info for info in entries if info.filename in allowed]
            prefix = member_prefix.rstrip("/") + "/" if member_prefix else ""
        elif member_prefix:
            prefix = member_prefix.rstrip("/") + "/"
            selected = [
                info for info in entries
                if (info.filename.lower() in ROOT_MANIFEST_NAMES
                    or info.filename.startswith(prefix))
            ]
        else:
            prefix = ""
            selected = entries
        if not selected:
            raise ArchiveSafetyError(
                "No archive entries matched the selected content.")
        selected_names = {info.filename for info in selected}
        declared = 0
        for info in entries:
            if info.flag_bits & 0x1:
                raise ArchiveSafetyError("Archive is password protected.")
            if _is_symlink_attr(info.external_attr):
                raise ArchiveSafetyError("Archive contains a link entry.")
            ext = os.path.splitext(info.filename)[1].lower()
            if (info.filename in selected_names
                    and _blocked(ext, allow_scripts, allow_module,
                                 allow_executables)):
                raise ArchiveSafetyError(
                    "Archive contains an executable: %s" % info.filename)
            declared += info.file_size
            if declared > MAX_TOTAL_BYTES:
                raise ArchiveSafetyError("Archive unpacks to too much data.")
        total = len(selected)
        for index, info in enumerate(selected, 1):
            member_name = info.filename
            if prefix and member_name.startswith(prefix):
                member_name = member_name[len(prefix):]
            target = _safe_join(dest_dir, member_name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            try:
                with archive.open(info) as source, open(target, "wb") as out:
                    shutil.copyfileobj(source, out)
            except RuntimeError:  # encrypted or damaged member
                raise ArchiveSafetyError("Archive member is unreadable: %s"
                                         % info.filename)
            if progress:
                progress(index, total)


def _extract_7z(path, dest_dir, allow_scripts=False, progress=None,
                member_prefix=None, member_paths=None, allow_module=False,
                allow_executables=False):
    if py7zr is None:
        raise ArchiveSafetyError("Install 'py7zr' to open .7z archives.")
    try:
        with py7zr.SevenZipFile(path, mode="r") as archive:
            # same screen as zip, the backend can list before unpacking
            infos = archive.list()
            files = [info for info in infos
                     if not getattr(info, "is_directory", False)]
            if len(files) > MAX_ENTRIES:
                raise ArchiveSafetyError("Archive contains too many files.")
            allowed = set(member_paths or ())
            if member_paths is not None:
                selected = [info for info in files
                            if info.filename in allowed]
                prefix = member_prefix.rstrip("/") + "/" if member_prefix else ""
            elif member_prefix:
                prefix = member_prefix.rstrip("/") + "/"
                selected = [
                    info for info in files
                    if (info.filename.lower() in ROOT_MANIFEST_NAMES
                        or info.filename.startswith(prefix))]
            else:
                prefix, selected = "", files
            if not selected:
                raise ArchiveSafetyError(
                    "No archive entries matched the selected content.")
            declared = 0
            for info in selected:
                if getattr(info, "is_symlink", False):
                    raise ArchiveSafetyError("Archive contains a link entry.")
                ext = os.path.splitext(info.filename)[1].lower()
                if _blocked(ext, allow_scripts, allow_module,
                            allow_executables):
                    raise ArchiveSafetyError(
                        "Archive contains an executable: %s" % info.filename)
                declared += int(getattr(info, "uncompressed", 0) or 0)
                if declared > MAX_TOTAL_BYTES:
                    raise ArchiveSafetyError("Archive unpacks to too much data.")
            if prefix or member_paths is not None:
                _unpack_7z_selected(archive, dest_dir, selected, prefix,
                                    progress)
            else:
                _unpack_7z(archive, dest_dir, len(files), progress)
    except ArchiveSafetyError:
        raise
    except Exception as exc:  # backend specific failures
        raise ArchiveSafetyError("Could not unpack the 7z archive: %s" % exc)


def _unpack_7z_selected(archive, dest_dir, selected, prefix, progress):
    # unpack to a scratch dir, then move only what was asked for
    names = [info.filename for info in selected]
    scratch = os.path.join(dest_dir, SCRATCH_DIR)
    os.makedirs(scratch, exist_ok=True)
    try:
        _extract_7z_targets(archive, scratch, names, len(selected), progress)
        for info in selected:
            name = info.filename
            stripped = (name[len(prefix):]
                        if prefix and name.startswith(prefix) else name)
            source = os.path.join(scratch, *[p for p in name.split("/") if p])
            if not os.path.isfile(source):
                continue
            target = _safe_join(dest_dir, stripped)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.move(source, target)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _extract_7z_targets(archive, dest_dir, names, total, progress):
    # exact member list only: recursive=True matches by string prefix and
    # would pull every sibling whose name starts with the same text
    callback = (_SevenZipProgress(total, progress)
                if _SevenZipCallback is not None and progress else None)
    if hasattr(archive, "reset"):
        archive.reset()
    try:
        archive.extract(path=dest_dir, targets=names, recursive=False,
                        callback=callback)
        return
    except TypeError:
        pass  # backend without a targets argument
    if hasattr(archive, "reset"):
        archive.reset()
    archive.extractall(path=dest_dir)
    _prune_to(dest_dir, names)


def _prune_to(dest_dir, names):
    keep = {name.replace("\\", "/") for name in names}
    for root, dirs, files in os.walk(dest_dir, topdown=False):
        for name in files:
            rel = os.path.relpath(os.path.join(root, name), dest_dir)
            if rel.replace("\\", "/") not in keep:
                try:
                    os.remove(os.path.join(root, name))
                except OSError:
                    pass
        for name in dirs:
            try:
                os.rmdir(os.path.join(root, name))
            except OSError:
                pass


def _unpack_7z(archive, dest_dir, total, progress):
    # callback only when the backend has the class; otherwise unpack bare
    callback = (_SevenZipProgress(total, progress)
                if _SevenZipCallback is not None and progress else None)
    try:
        if callback is not None:
            archive.extractall(path=dest_dir, callback=callback)
        else:
            archive.extractall(path=dest_dir)
    except (TypeError, ValueError):
        # older py7zr calls a function or refuses the callback entirely
        archive.extractall(path=dest_dir)
        if progress:
            progress(max(total, 1), max(total, 1))


def _rar_command(backend, path, scratch):
    # unrar takes a destination folder; 7-Zip takes -o<dir>
    if os.path.basename(backend[0]).lower().startswith("unrar"):
        return backend + ["x", "-y", path, scratch + os.sep]
    return backend + ["x", "-y", "-o" + scratch, path]


def _extract_rar(path, dest_dir, allow_scripts=False, progress=None,
                 member_prefix=None, member_paths=None, allow_module=False,
                 allow_executables=False):
    # unpack to scratch first so only the selected entries reach dest_dir
    backend = rar_backend()
    if backend is None:
        raise ArchiveSafetyError(
            "A RAR extractor (7-Zip or unrar) was not found.")
    scratch = tempfile.mkdtemp(prefix="ds_rar_")
    startupinfo = None
    if os.name == "nt":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    if progress:
        progress(0, 1)
    try:
        result = subprocess.run(_rar_command(backend, path, scratch),
                                capture_output=True, text=True,
                                encoding="utf-8", errors="replace",
                                startupinfo=startupinfo)
        if result.returncode != 0:
            raise ArchiveSafetyError("Could not read the RAR archive.")
        members = []
        for root, dirs, files in os.walk(scratch, followlinks=False):
            for name in dirs:
                if os.path.islink(os.path.join(root, name)):
                    raise ArchiveSafetyError("Archive contains a link entry.")
            for name in files:
                full = os.path.join(root, name)
                if os.path.islink(full):
                    raise ArchiveSafetyError("Archive contains a link entry.")
                rel = os.path.relpath(full, scratch).replace("\\", "/")
                members.append((rel, full))
        if len(members) > MAX_ENTRIES:
            raise ArchiveSafetyError("Archive contains too many files.")
        allowed = set(member_paths or ())
        prefix = ""
        if member_paths is not None:
            prefix = member_prefix.rstrip("/") + "/" if member_prefix else ""
            selected = [m for m in members if m[0] in allowed]
        elif member_prefix:
            prefix = member_prefix.rstrip("/") + "/"
            selected = [
                m for m in members
                if (m[0].lower() in ROOT_MANIFEST_NAMES
                    or m[0].startswith(prefix))
            ]
        else:
            selected = members
        if not selected:
            raise ArchiveSafetyError(
                "No archive entries matched the selected content.")
        for rel, _full in selected:
            ext = os.path.splitext(rel)[1].lower()
            if _blocked(ext, allow_scripts, allow_module, allow_executables):
                raise ArchiveSafetyError(
                    "Archive contains an executable: %s" % rel)
        for rel, full in selected:
            name = (rel[len(prefix):]
                    if prefix and rel.startswith(prefix) else rel)
            target = _safe_join(dest_dir, name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.move(full, target)
        if progress:
            progress(1, 1)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def safe_extract(path, dest_dir, allow_scripts=False, progress=None,
                 member_prefix=None, member_paths=None, allow_module=False,
                 allow_executables=False):
    # unpack into dest_dir with the safety checks on; executables only for
    # the tool importer after its own confirmation
    kind = archive_kind(path)
    os.makedirs(dest_dir, exist_ok=True)
    try:
        packed = os.path.getsize(path)
    except OSError:
        packed = 0
    if kind == "zip":
        _extract_zip(path, dest_dir, allow_scripts, progress, member_prefix,
                     member_paths, allow_module, allow_executables)
    elif kind == "7z":
        _extract_7z(path, dest_dir, allow_scripts, progress, member_prefix,
                    member_paths, allow_module, allow_executables)
    elif kind == "rar":
        _extract_rar(path, dest_dir, allow_scripts, progress, member_prefix,
                     member_paths, allow_module, allow_executables)
    else:
        raise ArchiveSafetyError("Unsupported archive type: %s" % path)
    _validate_extracted_tree(dest_dir, packed, allow_scripts, allow_module,
                             allow_executables)
