# storage

import os
import sys
import tempfile

from . import config as _config
from .atomic import (
    atomic_copy_file,
    atomic_write_json,
    atomic_write_text,
    _remove_quietly,
    _replace_with_retry,
    _sync_directory,
)
from .config import (
    CONFIG_NOTICES,
    read_config,
    resource_path,
    write_config,
    _parse_config_file,
)


def app_executable():
    # the file the user starts: inside an AppImage sys.executable points into a
    # temporary mount. Programs started by another AppImage inherit its
    # APPIMAGE, so only trust it when we run from that mount
    appdir = os.environ.get("APPDIR")
    if appdir and sys.executable.startswith(os.path.realpath(appdir) + os.sep):
        return os.environ["APPIMAGE"]
    return os.path.abspath(sys.executable)


def app_root():
    # folder holding the running app
    if getattr(sys, "frozen", False):
        return os.path.dirname(app_executable())
    # repo root
    return os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))


_config_path_cache = None


def _writable_directory(path):
    try:
        os.makedirs(path, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".dreamsort-write-", dir=path)
        os.close(fd)
        os.remove(probe)
        return True
    except OSError:
        return False


def _user_config_dir():
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
            os.path.expanduser("~"), ".config")
    return os.path.join(base, "dreamSort")


def config_path():
    # portable config when the app folder is writable; user folder otherwise
    global _config_path_cache
    if _config_path_cache is not None:
        return _config_path_cache
    root = app_root()
    if _writable_directory(root):
        _config_path_cache = os.path.join(root, "config.json")
    else:
        folder = _user_config_dir()
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            pass
        _config_path_cache = os.path.join(folder, "config.json")
    return _config_path_cache


# rebind config_path
_config.config_path = config_path

__all__ = [
    "atomic_copy_file",
    "atomic_write_json",
    "atomic_write_text",
    "CONFIG_NOTICES",
    "config_path",
    "read_config",
    "resource_path",
    "write_config",
]
