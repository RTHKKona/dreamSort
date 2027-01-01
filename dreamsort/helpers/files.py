# file helpers

import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import webbrowser

_log = logging.getLogger(__name__)
OPENER_TIMEOUT = 5

def rename_prefixed_file(path, enabled, kind, progress_queue, display_name=None):
    # toggle the underscore
    filename = os.path.basename(path)
    clean_name = filename[1:] if filename.startswith("_") else filename
    target = clean_name if enabled else f"_{clean_name}"
    if target == filename:
        return True
    try:
        shutil.move(path, os.path.join(os.path.dirname(path), target))
    except Exception as exc:
        progress_queue.put({
            "type": "error",
            "message": f"Failed to rename {kind} '{display_name or clean_name}': {exc}",
        })
        return False
    return True


def is_process_running(process_name):
    system = platform.system()
    try:
        if system == "Windows":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            command = ["tasklist", "/FI", f"IMAGENAME eq {process_name}.exe"]
            output = subprocess.check_output(
                command, startupinfo=startupinfo, stderr=subprocess.STDOUT
            )
            return process_name.lower() in output.decode(errors="ignore").lower()
        # process name only. -f also matches a path or argument that merely
        # contains the name, so an editor with the game folder open looks
        # like the emulator is running and mod updates are blocked.
        # pgrep patterns are regular expressions, so escape the name.
        command = ["pgrep", "-x", re.escape(process_name)]
        output = subprocess.check_output(command, stderr=subprocess.STDOUT)
        return output.strip() != b""
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False

def _bundle_roots():
    roots = []
    for value in (getattr(sys, "_MEIPASS", ""), os.environ.get("APPDIR", "")):
        if value:
            roots.append(os.path.realpath(value))
    return roots


def _is_appimage_mount(path):
    # stale mounts linger after the updater relaunches a new AppImage
    parts = path.replace("\\", "/").split("/")
    return any(part.startswith(".mount_")
               or part.startswith("appimage_extracted_") for part in parts)


def _host_paths(value, roots):
    kept = []
    for entry in str(value or "").split(os.pathsep):
        if not entry:
            continue
        path = os.path.realpath(entry)
        in_bundle = any(path == root or path.startswith(root + os.sep)
                        for root in roots)
        if in_bundle or _is_appimage_mount(path):
            continue
        kept.append(entry)
    return kept


def external_env():
    # frozen builds prepend bundled libraries to child processes; system
    # openers must load the host libraries instead of the AppImage copies
    # rules: no LD_LIBRARY_PATH_ORIG drops LD_LIBRARY_PATH; entries inside
    # bundle roots or an AppImage mount are filtered from every kept variable
    env = os.environ.copy()
    if not sys.platform.startswith("linux"):
        return env
    roots = _bundle_roots()
    lib_path = env.pop("LD_LIBRARY_PATH_ORIG", None)
    if lib_path is None:
        env.pop("LD_LIBRARY_PATH", None)
    else:
        kept = _host_paths(lib_path, roots)
        if kept:
            env["LD_LIBRARY_PATH"] = os.pathsep.join(kept)
        else:
            env.pop("LD_LIBRARY_PATH", None)
    for key in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
        value = env.get(key)
        if not value:
            continue
        kept = _host_paths(value, roots)
        if kept:
            env[key] = os.pathsep.join(kept)
        else:
            env.pop(key, None)
    return env


def _run_opener(command, env):
    # a temp file avoids deadlocking on GUI children that inherit stderr
    with tempfile.TemporaryFile() as output:
        try:
            result = subprocess.run(
                command, env=env, stdout=output, stderr=subprocess.STDOUT,
                timeout=OPENER_TIMEOUT)
        except FileNotFoundError:
            return None, "%s not found" % command[0]
        except subprocess.TimeoutExpired:
            _log.debug("External opener still running: %s", command[0])
            return 0, ""
        except Exception as exc:
            return 1, str(exc)
        output.seek(0)
        detail = output.read().decode("utf-8", "replace").strip()
    if result.returncode == 0:
        return 0, ""
    return result.returncode, detail or "exit %s" % result.returncode


def _open_with_system(target):
    if sys.platform == "win32":
        try:
            os.startfile(os.path.normpath(target))
            return True
        except Exception as exc:
            _log.warning("Could not open %s: %s", target, exc)
            return False
    env = external_env()
    if sys.platform == "darwin":
        commands = [["open", target]]
    else:
        commands = [["xdg-open", target], ["gio", "open", target]]
    errors = []
    for command in commands:
        code, detail = _run_opener(command, env)
        if code == 0:
            _log.debug("Opened %s with %s", target, command[0])
            return True
        errors.append("%s: %s" % (command[0], detail))
    _log.warning("Could not open %s: %s", target, "; ".join(errors))
    return False


def open_in_file_explorer(path):
    if not path or not os.path.isdir(path):
        return False
    return _open_with_system(path)


def open_external_path(path):
    if not path or not os.path.exists(path):
        return False
    return _open_with_system(path)


def open_external_url(url):
    target = str(url or "").strip()
    if not target:
        return False
    if sys.platform == "win32":
        try:
            if webbrowser.open(target):
                return True
            _log.warning("Could not open %s: no browser accepted the URL", target)
        except Exception as exc:
            _log.warning("Could not open %s: %s", target, exc)
        return False
    return _open_with_system(target)


def format_size(value, zero="", whole_bytes=False):
    # human readable size; zero is what callers show before any bytes arrive
    try:
        size = int(value or 0)
    except (TypeError, ValueError):
        return zero
    if size <= 0:
        return zero
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B" and whole_bytes:
                return "%d B" % size
            return "%.1f %s" % (size, unit)
        size /= 1024
    return zero
