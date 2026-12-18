# toggleable file logging
#
# a windowed exe has no console, so print/stderr vanish; the rotating file
# handler keeps a bounded, self-trimming log next to the executable.

from __future__ import annotations

import atexit
import faulthandler
import locale
import logging
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
import warnings
from logging.handlers import RotatingFileHandler

LOG_FILE_NAME = "dreamsort.log"
MAX_BYTES = 2 * 1024 * 1024       # 2 MB per file
BACKUP_COUNT = 2                  # one session is capped at ~6 MB
LOGGER_NAME = "dreamsort"
# survives only while a run is alive, so a leftover marker means a crash
SESSION_MARKER_SUFFIX = ".session"

# severity name -> logging level
_LEVELS = {
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
    "critical": logging.CRITICAL,
}

_logger = logging.getLogger(LOGGER_NAME)
_logger.setLevel(logging.DEBUG)
_logger.propagate = False
_logger.addHandler(logging.NullHandler())

_state = {
    "enabled": False,
    "path": "",
    "file_handler": None,
    "stream_handler": None,
    "root_handler": None,
    "root_level": None,
    "fault_file": None,
    "session_start": time.monotonic(),
    "session_logged": False,
    "fresh": False,
}


def _formatter():
    return logging.Formatter(
        "%(asctime)s.%(msecs)03d %(levelname)-8s %(name)s "
        "[%(threadName)s] %(module)s:%(lineno)d: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S")


def _clear_old_logs(path):
    # a new launch starts with an empty log; rotated files from the last run
    # are not kept
    suffixes = [""] + [".%d" % i for i in range(1, 10)] + [".beat"]
    for suffix in suffixes:
        try:
            os.remove(path + suffix)
        except OSError:
            pass


def previous_log_path(path=None):
    base, _ = os.path.splitext(path or _state["path"])
    return base + ".previous.log"


def session_marker_path(path=None):
    return (path or _state["path"]) + SESSION_MARKER_SUFFIX


def _previous_session_crashed(path):
    # the marker is deleted on a clean exit, so what is left is a crash
    marker = session_marker_path(path)
    try:
        with open(marker, encoding="utf-8") as handle:
            pid = int(handle.read().strip() or 0)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    # a second init in this same process is not a crash
    return pid != os.getpid()


def _write_session_marker():
    try:
        with open(session_marker_path(), "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
    except OSError:
        pass


def _drop_session_marker():
    try:
        os.remove(session_marker_path())
    except OSError:
        pass


def _keep_crashed_log(path):
    # one file only, overwritten by the next crash: the session that died
    # stays available after the relaunch instead of vanishing
    try:
        os.replace(path, previous_log_path(path))
    except OSError:
        pass


class _RotatingFileHandler(RotatingFileHandler):
    # faulthandler keeps the log open, which blocks the rename on Windows;
    # release it around rotation and reattach to the new file
    def doRollover(self):
        _close_fault_file()
        try:
            super().doRollover()
        finally:
            _open_fault_file()


def default_log_dir():
    # same base the frozen config uses: the folder holding the exe
    if getattr(sys, "frozen", False):
        from .storage import app_root
        return app_root()
    # project root when running from source
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _is_admin():
    if os.name != "nt":
        try:
            return os.geteuid() == 0
        except AttributeError:
            return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _os_name():
    try:
        if os.name == "nt":
            version = sys.getwindowsversion()
            return "Windows %d.%d build %d" % (
                version.major, version.minor, version.build)
        return platform.platform()
    except Exception:
        return platform.platform()


def _log_session_info():
    # one header per process, before any window exists
    if _state["session_logged"]:
        return
    _state["session_logged"] = True
    try:
        from .constants import VERSION
    except Exception:
        VERSION = "unknown"
    info("===== dreamSort %s session =====", VERSION)
    info("frozen=%s python=%s executable=%s",
         bool(getattr(sys, "frozen", False)), sys.version.split()[0],
         sys.executable)
    info("os=%s machine=%s admin=%s pid=%d",
         _os_name(), platform.machine(), _is_admin(), os.getpid())
    info("cwd=%s", os.getcwd())
    info("argv=%s", sys.argv)
    try:
        info("locale=%s", locale.getlocale())
    except Exception:
        pass
    info("log=%s (max %d MB x %d)", _state["path"],
         MAX_BYTES // (1024 * 1024), BACKUP_COUNT)
    try:
        import PySide6
        from PySide6.QtCore import qVersion
        info("pyside=%s qt=%s", PySide6.__version__, qVersion())
    except Exception as exc:
        warning("Could not read Qt version: %s", exc)
    for name in (
        "QT_QPA_PLATFORM", "QT_QPA_PLATFORM_PLUGIN_PATH", "QT_PLUGIN_PATH",
        "QT_STYLE_OVERRIDE", "QT_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS",
        "QT_ENABLE_HIGHDPI_SCALING", "QT_DEBUG_PLUGINS", "QT_LOGGING_RULES",
        "PYTHONPATH", "PYTHONHOME", "TEMP", "TMP",
    ):
        value = os.environ.get(name)
        if value:
            info("env %s=%s", name, value)
    debug("sys.path=%s", sys.path)
    debug("faulthandler: enabled; handled native exceptions may appear as "
          "'Windows fatal exception' and are not necessarily fatal")


def log_qt_environment():
    # after QApplication exists: platform, style, plugin path and screens
    try:
        from PySide6.QtCore import QLibraryInfo
        from PySide6.QtGui import QGuiApplication
        info("Qt plugin path: %s",
             QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath))
        app = QGuiApplication.instance()
        if app is None:
            warning("Qt environment requested before QApplication")
            return
        info("Qt platform=%s style=%s font=%s",
             app.platformName(), app.style().objectName(),
             app.font().family())
        for screen in QGuiApplication.screens():
            geometry = screen.geometry()
            available = screen.availableGeometry()
            info("screen %s geometry=%s available=%s dpr=%.2f dpi=%.1f",
                 screen.name(), geometry.getRect(), available.getRect(),
                 screen.devicePixelRatio(), screen.logicalDotsPerInch())
    except Exception as exc:
        warning("Could not read Qt environment: %s", exc)


def _attach_stream():
    # console output for dev runs; stderr is None under a windowed exe
    if _state["stream_handler"] is not None or sys.stderr is None \
            or getattr(sys, "frozen", False):
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_formatter())
    handler.setLevel(logging.DEBUG)
    _logger.addHandler(handler)
    _state["stream_handler"] = handler


def _open_fault_file():
    # native crash stacks go to the same log; keep the handle alive
    if _state["fault_file"] is not None:
        return
    try:
        handle = open(_state["path"], "a", encoding="utf-8")
        faulthandler.enable(file=handle, all_threads=True)
        _state["fault_file"] = handle
    except (OSError, ValueError):
        _state["fault_file"] = None


def _close_fault_file():
    if _state["fault_file"] is None:
        return
    try:
        faulthandler.disable()
    except Exception:
        pass
    try:
        _state["fault_file"].close()
    except Exception:
        pass
    _state["fault_file"] = None


def set_enabled(enabled):
    # flip the file handler without touching the console handler
    enabled = bool(enabled)
    handler = _state["file_handler"]
    if enabled and handler is None:
        try:
            handler = _RotatingFileHandler(
                _state["path"], mode="w" if _state["fresh"] else "a",
                maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT,
                encoding="utf-8")
        except OSError as exc:
            # unwritable location; stay console-only
            _logger.warning("Could not open log file: %s", exc)
            _state["enabled"] = False
            return
        _state["fresh"] = False
        handler.setFormatter(_formatter())
        handler.setLevel(logging.DEBUG)
        _logger.addHandler(handler)
        _state["file_handler"] = handler
        # third-party warnings should land in the same file as ours
        root = logging.getLogger()
        _state["root_handler"] = handler
        _state["root_level"] = root.level
        root.addHandler(handler)
        if root.level > logging.INFO:
            root.setLevel(logging.INFO)
        _open_fault_file()
        _write_session_marker()
        _log_session_info()
        _logger.info("File logging enabled at %s", _state["path"])
    elif not enabled and handler is not None:
        root = logging.getLogger()
        if _state["root_handler"] is handler:
            root.removeHandler(handler)
            if _state["root_level"] is not None:
                root.setLevel(_state["root_level"])
            _state["root_handler"] = None
            _state["root_level"] = None
        _logger.removeHandler(handler)
        _close_fault_file()
        _drop_session_marker()
        handler.close()
        _state["file_handler"] = None
    _state["enabled"] = _state["file_handler"] is not None


def init_logging(enabled, log_dir=None):
    # always drop a prior file handler so its path cannot go stale
    existing = _state["file_handler"]
    if existing is not None:
        root = logging.getLogger()
        if _state["root_handler"] is existing:
            root.removeHandler(existing)
            if _state["root_level"] is not None:
                root.setLevel(_state["root_level"])
            _state["root_handler"] = None
            _state["root_level"] = None
        _logger.removeHandler(existing)
        _close_fault_file()
        existing.close()
        _state["file_handler"] = None
    _state["session_start"] = time.monotonic()
    _state["session_logged"] = False
    _state["path"] = os.path.join(log_dir or default_log_dir(),
                                  LOG_FILE_NAME)
    _state["fresh"] = True
    previous = previous_log_path()
    crashed = _previous_session_crashed(_state["path"])
    if crashed:
        # keep the session that died, then start clean
        _keep_crashed_log(_state["path"])
    else:
        try:
            os.remove(previous)
        except OSError:
            pass
    _clear_old_logs(_state["path"])
    _attach_stream()
    set_enabled(enabled)
    if crashed and _state["enabled"]:
        info("Previous session did not shut down; its log is kept at %s",
             previous)


def is_enabled():
    return _state["enabled"]


def log_path():
    return _state["path"]


# level shortcuts
def debug(message, *args, **kwargs):
    _logger.debug(message, *args, **kwargs)


def info(message, *args, **kwargs):
    _logger.info(message, *args, **kwargs)


def warning(message, *args, **kwargs):
    _logger.warning(message, *args, **kwargs)


def error(message, *args, **kwargs):
    _logger.error(message, *args, **kwargs)


def exception(message, *args, **kwargs):
    # appends the active traceback
    _logger.exception(message, *args, **kwargs)


def log_error(err):
    # render a DreamSortError at the level its severity maps to
    level = _LEVELS.get(getattr(err, "severity", "error"), logging.ERROR)
    _logger.log(level, "%s", err)
    tb_text = getattr(err, "traceback_text", "")
    if tb_text:
        _logger.log(level, "traceback:\n%s", tb_text.rstrip())


def install_excepthook():
    # catch truly uncaught crashes that would otherwise die silently
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook
    sys.unraisablehook = _unraisablehook
    warnings.showwarning = _showwarning


def _excepthook(exc_type, exc, tb):
    _logger.critical("Uncaught exception", exc_info=(exc_type, exc, tb))


def _thread_excepthook(args):
    _logger.critical(
        "Uncaught exception in thread %s",
        getattr(args.thread, "name", "?"),
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


def _unraisablehook(unraisable):
    _logger.error(
        "Unraisable exception in %s",
        getattr(unraisable, "object", "?"),
        exc_info=(unraisable.exc_type, unraisable.exc_value,
                  unraisable.exc_traceback))


def _showwarning(message, category, filename, lineno, file=None, line=None):
    _logger.warning("Python warning: %s:%s: %s: %s",
                    filename, lineno, category.__name__, message)


def log_qt_message(mode, context, message):
    # shared by the pre-QApplication handler and the installed one; a message
    # handler must never raise back into Qt's C++ callback
    try:
        level = _qt_level(mode)
        where = ""
        if context is not None:
            path = getattr(context, "file", "") or ""
            line = getattr(context, "line", 0) or 0
            function = getattr(context, "function", "") or ""
            if path or line or function:
                where = " (%s:%s %s)" % (
                    os.path.basename(path), line, function)
        _logger.log(level, "Qt[%s] %s%s",
                    _qt_level_name(mode), message, where)
    except Exception:
        pass


def install_qt_message_handler():
    # route Qt's own messages, with source location, into the same log
    from PySide6.QtCore import qInstallMessageHandler

    def handler(mode, context, message):
        log_qt_message(mode, context, message)

    qInstallMessageHandler(handler)
    debug("Qt message handler installed")


def _qt_level(mode):
    # compare by value to avoid enum spelling differences across versions
    try:
        value = int(mode)
    except (TypeError, ValueError):
        return logging.INFO
    # 0 debug, 1 warning, 2 critical, 3 fatal, 4 info (Qt numeric order)
    return {
        0: logging.DEBUG,
        1: logging.WARNING,
        2: logging.ERROR,
        3: logging.CRITICAL,
        4: logging.INFO,
    }.get(value, logging.INFO)


def _qt_level_name(mode):
    try:
        value = int(mode)
    except (TypeError, ValueError):
        return "info"
    return {
        0: "debug",
        1: "warning",
        2: "critical",
        3: "fatal",
        4: "info",
    }.get(value, "info")


def shutdown():
    # normal exit; a hard crash leaves the marker and is covered by faulthandler
    if _state["enabled"]:
        info("Session ended after %.1f s",
             time.monotonic() - _state["session_start"])
    _drop_session_marker()
    for handler in list(_logger.handlers):
        try:
            handler.flush()
        except Exception:
            pass
    _close_fault_file()


atexit.register(shutdown)


FREEZE_SECONDS = 5
_watchdog = {"file": None, "timer": None, "beat": None, "beat_file": None}

# separate process: it keeps running when the app deadlocks (even on the GIL)
# and records the native stacks that faulthandler cannot see
_NATIVE_WATCHER = """
import os, subprocess, sys, time
pid, beat, log = int(sys.argv[1]), sys.argv[2], sys.argv[3]
dumped = None
while True:
    time.sleep(1)
    try:
        os.kill(pid, 0)
        stamp = os.stat(beat).st_mtime
    except OSError:
        break
    if time.time() - stamp < 8 or dumped == stamp:
        continue
    dumped = stamp
    try:
        out = subprocess.run(
            ["gdb", "-batch", "-p", str(pid), "-ex", "thread apply all bt"],
            capture_output=True, text=True, timeout=90).stdout
    except Exception as exc:
        out = "gdb failed: %s" % exc
    with open(log, "a", encoding="utf-8") as handle:
        handle.write("\\nNative stacks of a frozen GUI (gdb):\\n" + out + "\\n")
"""


def _heartbeat():
    now = time.monotonic()
    previous = _watchdog["beat"]
    _watchdog["beat"] = now
    if _watchdog["beat_file"]:
        try:
            os.utime(_watchdog["beat_file"])
        except OSError:
            pass
    if previous is not None and now - previous > FREEZE_SECONDS:
        warning("GUI thread was blocked for %.1f s (stacks above)",
                now - previous)
    # repeat keeps dumping while the stall lasts: a moving frame means slow,
    # the same frame every time means hung
    faulthandler.dump_traceback_later(
        FREEZE_SECONDS, repeat=True, file=_watchdog["file"], exit=False)


def start_freeze_watchdog(parent=None):
    # a stalled gui thread leaves no exception, so dump every thread's stack
    # into the log when the heartbeat stops; call once the event loop runs
    path = _state["path"]
    if not path or _watchdog["timer"] is not None:
        return
    from PySide6.QtCore import QTimer
    try:
        _watchdog["file"] = open(path, "a", encoding="utf-8")
    except OSError:
        return
    _start_native_watcher(path)
    timer = QTimer(parent)
    timer.setInterval(1000)
    timer.timeout.connect(_heartbeat)
    timer.start()
    _watchdog["timer"] = timer
    _heartbeat()


def _start_native_watcher(log_path):
    # linux source runs only; a descendant may ptrace its parent's children
    # only under ptrace_scope 1, so gdb is run from a child of this app
    if (not sys.platform.startswith("linux") or getattr(sys, "frozen", False)
            or not shutil.which("gdb")):
        return
    beat_file = log_path + ".beat"
    try:
        with open(beat_file, "a"):
            pass
        # yama ptrace_scope=1 only lets gdb attach if we name a ptracer;
        # PR_SET_PTRACER_ANY applies to this process only
        import ctypes
        ctypes.CDLL(None).prctl(0x59616D61, ctypes.c_ulong(-1))
        subprocess.Popen(
            [sys.executable, "-c", _NATIVE_WATCHER, str(os.getpid()),
             beat_file, log_path],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
    except (OSError, AttributeError):
        return
    _watchdog["beat_file"] = beat_file
