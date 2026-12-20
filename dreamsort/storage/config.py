# config file

import json
import os
import sys

from .atomic import atomic_write_json, atomic_write_text

def resource_path(relative_path):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.abspath(".")), relative_path)

def config_path():
    # config.json location
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "config.json")


# notices for the ui
CONFIG_NOTICES = []

LANGUAGE_KEY = "language"
UI_SCALE_KEY = "ui_scale"


def ui_scale_preference(config=None):
    # app-wide zoom percent; unknown values fall back to 100
    from ..ui.scale import sanitize_percent
    data = read_config() if config is None else config
    value = data.get(UI_SCALE_KEY, 100) if isinstance(data, dict) else 100
    return sanitize_percent(value)


def set_ui_scale_preference(percent):
    from ..ui.scale import sanitize_percent
    config = read_config()
    config[UI_SCALE_KEY] = sanitize_percent(percent)
    write_config(config)
    return config[UI_SCALE_KEY]


def language_preference(config=None):
    # stored preference; auto follows the OS
    data = read_config() if config is None else config
    value = data.get(LANGUAGE_KEY, "auto") if isinstance(data, dict) else "auto"
    return value if isinstance(value, str) and value.strip() else "auto"


def set_language_preference(code):
    # merge so other config keys are never lost
    config = read_config()
    config[LANGUAGE_KEY] = str(code or "auto")
    write_config(config)
    return config[LANGUAGE_KEY]


def _config_summary(data):
    # keep the log useful without leaking tokens
    if not isinstance(data, dict):
        return repr(data)[:4000]
    safe = dict(data)
    for key in ("github_token", "token", "password"):
        if key in safe:
            safe[key] = "***"
    text = json.dumps(safe, ensure_ascii=False, sort_keys=True)
    return text[:4000] + ("..." if len(text) > 4000 else "")


def _log(level, message, *args):
    try:
        from .. import app_logging
        getattr(app_logging, level)(message, *args)
    except Exception:
        pass


def _parse_config_file(path):
    # data + state
    try:
        with open(path, "r", encoding="utf-8") as config_file:
            data = json.load(config_file)
    except FileNotFoundError:
        return None, "missing"
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, "corrupt"
    except OSError:
        return None, "unreadable"
    if not isinstance(data, dict):
        return None, "corrupt"
    return data, "ok"


def read_config():
    # load it, empty if it fails
    path = config_path()
    _log("debug", "Config read: %s", path)
    data, state = _parse_config_file(path)
    if state == "ok":
        _log("debug", "Config loaded (%d keys): %s",
             len(data), _config_summary(data))
        return data
    if state != "corrupt":
        _log("debug", "Config %s: %s", state, path)
        return {}

    _log("warning", "Config is corrupt: %s", path)
    bad_path = path + ".bad"
    try:
        os.replace(path, bad_path)
    except OSError as exc:
        _log("warning", "Could not move the corrupt config aside: %s", exc)
        bad_path = None
    kept = (f"The damaged file was kept as '{os.path.basename(bad_path)}'."
            if bad_path else "The damaged file could not be moved aside.")

    backup, backup_state = _parse_config_file(path + ".bak")
    _log("info", "Config backup state: %s", backup_state)
    if backup_state == "ok":
        try:
            write_config(backup)
        except OSError:
            pass
        CONFIG_NOTICES.append(
            "config.json was unreadable, so your last saved settings and "
            f"profiles were restored from the backup.\n\n{kept}")
        _log("info", "Config restored from backup: %s", path + ".bak")
        return backup

    CONFIG_NOTICES.append(
        "config.json was unreadable and no backup was available, so settings "
        f"were reset to defaults.\n\n{kept}\nYour saved profiles may be "
        "recoverable from that file.")
    _log("warning", "No usable config backup; using defaults")
    return {}


def write_config(data):
    # save it
    path = config_path()
    try:
        with open(path, "r", encoding="utf-8") as current_file:
            current = current_file.read()
        json.loads(current)
        atomic_write_text(path + ".bak", current)
    except (OSError, ValueError):
        pass
    try:
        atomic_write_json(path, data)
    except Exception:
        _log("error", "Config write failed: %s", path)
        raise
    _log("debug", "Config written (%d bytes): %s",
         os.path.getsize(path), _config_summary(data))
