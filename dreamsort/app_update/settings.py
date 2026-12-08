# self-updater settings and on-disk locations

import os
import sys

from ..storage import read_config, write_config

CONFIG_KEY = "app_update"
CHECK_TTL = 24 * 60 * 60


def defaults():
    # backend: auto | bits | curl | urllib
    return {"check": True, "last_check": 0, "skipped_version": "",
            "backend": "auto"}


def load_settings():
    data = read_config().get(CONFIG_KEY)
    merged = defaults()
    if isinstance(data, dict):
        merged.update({k: data[k] for k in defaults() if k in data})
    return merged


def save_settings(settings):
    # merge so other config keys are never lost
    config = read_config()
    current = config.get(CONFIG_KEY)
    if not isinstance(current, dict):
        current = {}
    current.update(settings)
    config[CONFIG_KEY] = current
    write_config(config)


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    # repo root when run from source
    return os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))


def state_dir():
    # tests and CI relocate every updater artifact at once, away from an install
    override = os.environ.get("DREAMSORT_UPDATE_ROOT", "").strip()
    return os.path.abspath(override) if override else app_dir()


def cache_dir():
    path = os.path.join(state_dir(), "update_cache", "app")
    os.makedirs(path, exist_ok=True)
    return path


def job_file():
    # shared by both platforms: what was mid-download last time
    return os.path.join(state_dir(), "update_cache", "transfers.json")


def is_frozen():
    return bool(getattr(sys, "frozen", False))
