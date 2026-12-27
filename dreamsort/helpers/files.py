# file helpers

import os
import platform
import re
import shutil
import subprocess
import sys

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

def open_in_file_explorer(path):
    if not path or not os.path.isdir(path):
        return False
    try:
        if sys.platform == "win32":
            os.startfile(os.path.normpath(path))
        elif sys.platform == "darwin":
            subprocess.run(["open", path])
        else:
            subprocess.run(["xdg-open", path])
        return True
    except Exception:
        return False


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
