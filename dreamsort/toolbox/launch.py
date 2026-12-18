# launching imported tools

import os

from PySide6.QtCore import QProcess

from .registry import entry_path, tool_dir


def launch_tool(record):
    # start the tool in its own folder; returns False when the entry is gone
    entry = entry_path(record)
    folder = tool_dir(record)
    if not entry or not folder or not os.path.isfile(entry):
        return False
    ext = os.path.splitext(entry)[1].lower()
    if os.name == "nt" and ext in (".bat", ".cmd"):
        ok, _pid = QProcess.startDetached(
            "cmd.exe", ["/c", entry], folder)
        return bool(ok)
    if os.name != "nt" and ext in (".bat", ".cmd"):
        return False
    ok, _pid = QProcess.startDetached(entry, [], folder)
    return bool(ok)