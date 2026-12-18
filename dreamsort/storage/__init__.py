# storage

import os
import sys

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


def app_root():
    # folder holding the running app; on macOS that is the folder with dreamSort.app
    if getattr(sys, "frozen", False):
        folder = os.path.dirname(os.path.abspath(sys.executable))
        if sys.platform == "darwin":
            normalized = folder.replace("\\", "/")
            marker = "/Contents/MacOS"
            if normalized.endswith(marker):
                bundle = normalized[:-len(marker)]
                if bundle.endswith(".app"):
                    return os.path.dirname(bundle)
        return folder
    # repo root
    return os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))


def config_path():
    # config path
    return os.path.join(app_root(), "config.json")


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
