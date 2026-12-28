# entry point

import os
import sys
import time
import traceback

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from . import app_logging
from . import i18n
from .constants import VERSION
from .errors import capture, log_error
from .i18n import qt_bridge
from .platform import ensure_registered
from .storage import config_path, read_config
from .ui import dialogs
from .ui.main_window import MainWindow
from .ui.theme import apply_theme, configure_high_dpi

SERVER_NAME = "dreamsort-single-instance"
PROTO_PREFIX = "drmsrt:"
GREETING_TIMEOUT_MS = 1200


def _greet(socket, window):
    # the second instance decides on this line alone, so it must be sent before the window gets a chance to process the payload
    app = QApplication.instance()
    platform = app.platformName() if app is not None else "?"
    visible = 1 if window is not None and window.isVisible() else 0
    line = "ready pid=%d visible=%d platform=%s\n" % (
        os.getpid(), visible, platform)
    socket.write(line.encode())
    socket.flush()


def _live_greeting(greeting):
    # stop eating my window you rat
    if not greeting.startswith("ready "):
        return False
    fields = {}
    for part in greeting.split()[1:]:
        key, _, value = part.partition("=")
        fields[key] = value
    if fields.get("visible") == "0":
        return False
    return fields.get("platform") not in ("offscreen", "minimal")


def _send_to_existing(url):
    # hand the url to a running instance that actually has a window
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if not socket.waitForConnected(600):
        return False
    # a healthy instance greets at once; a headless or hung one never does
    if not socket.waitForReadyRead(GREETING_TIMEOUT_MS):
        socket.abort()
        if sys.stderr is not None:
            print("dreamSort: existing instance is not answering; starting a "
                  "new one", file=sys.stderr)
        return False
    greeting = bytes(socket.readAll()).decode("utf-8", "replace").strip()
    if not _live_greeting(greeting):
        socket.abort()
        if sys.stderr is not None:
            print("dreamSort: existing instance is headless (%s); starting a "
                  "new one" % greeting, file=sys.stderr)
        return False
    if url:
        socket.write(url.encode("utf-8"))
        socket.flush()
        socket.waitForBytesWritten(600)
    socket.disconnectFromServer()
    return True


def _accept_connection(window, server):
    # greet first so a new launch can tell a live window from a zombie pipe
    socket = server.nextPendingConnection()
    if socket is None:
        return
    _greet(socket, window)
    window.attach_protocol_connection(socket)
    if window.isMinimized():
        window.showNormal()
    window.raise_()
    window.activateWindow()


def _native_error(title, text):
    # last resort when Qt never came up
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(text), str(title), 0x10)
    except Exception:
        pass


def _elapsed(start):
    return (time.monotonic() - start) * 1000


def _take_relaunch_arg(args):
    # internal: this launch replaces an instance that is shutting down
    value = ""
    kept = [args[0]] if args else []
    index = 1
    while index < len(args):
        arg = args[index]
        if arg == "--relaunch" and index + 1 < len(args):
            value = args[index + 1]
            index += 2
            continue
        kept.append(arg)
        index += 1
    return value, kept


def _take_lang_arg(args):
    # session-only locale override; never written to config
    value = ""
    kept = [args[0]] if args else []
    index = 1
    while index < len(args):
        arg = args[index]
        if arg == "--lang" and index + 1 < len(args):
            value = args[index + 1]
            index += 2
            continue
        if arg.startswith("--lang="):
            value = arg.split("=", 1)[1]
            index += 1
            continue
        kept.append(arg)
        index += 1
    return value, kept


def _pid_alive(pid):
    # true while another process still owns this pid
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x00100000, False, int(pid))
        except Exception:
            return False
        if not handle:
            return False
        try:
            # SYNCHRONIZE handle: WAIT_TIMEOUT means it has not exited yet
            return kernel32.WaitForSingleObject(handle, 0) == 0x102
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_for_exit(pid, timeout=15.0):
    # let the old instance release its log, config and single-instance pipe
    started = time.monotonic()
    while time.monotonic() - started < timeout and _pid_alive(pid):
        time.sleep(0.05)


def main(argv=None):
    args = list(sys.argv if argv is None else argv)
    # helper mode: no Qt, no single-instance handling
    if "--apply-update" in args:
        from .app_update import apply_update
        return apply_update(args)
    relaunch_pid, args = _take_relaunch_arg(args)
    if relaunch_pid.isdigit():
        _wait_for_exit(int(relaunch_pid))
    lang_override, args = _take_lang_arg(args)
    url = next((a for a in args[1:]
                if a.lower().startswith(PROTO_PREFIX)
                or "gamebanana.com" in a.lower()), "")

    # install the safe Qt handler before any Qt object; a second instance
    # must not delete the primary instance's fresh log
    try:
        configure_high_dpi()
        if _send_to_existing(url):
            return 0
    except Exception as exc:
        _native_error("dreamSort failed to start", str(exc))
        return 1

    # primary instance: this launch gets a fresh log
    initial_config = read_config()
    app_logging.init_logging(
        bool(initial_config.get("logging_enabled", True)))
    app_logging.install_excepthook()
    app_logging.info("Starting dreamSort %s (frozen=%s)",
                     VERSION, bool(getattr(sys, "frozen", False)))
    app_logging.info("Config file: %s", config_path())
    app_logging.debug("Initial config keys: %s", sorted(initial_config))
    if app_logging.is_enabled():
        # show why Qt accepts or rejects a platform/style plugin
        os.environ.setdefault("QT_DEBUG_PLUGINS", "1")

    started = time.monotonic()
    try:
        app_logging.debug("High-DPI configured")
        app = QApplication(args)
        app_logging.debug("startup: QApplication created (+%.0f ms)",
                          _elapsed(started))
        app_logging.install_qt_message_handler()
        app.setApplicationName("dreamSort")
        app.setOrganizationName("dreamSort")
        active_locale = i18n.initialize(
            initial_config.get("language", "auto"), override=lang_override)
        qt_ok = qt_bridge.install_qt_translations(app, active_locale)
        app_logging.info("UI language: %s (qt_translations=%s)",
                         active_locale, qt_ok)
        from .ui import scale as ui_scale
        ui_scale._percent = ui_scale.sanitize_percent(
            initial_config.get("ui_scale", 100))
        if getattr(sys, "frozen", False):
            from .ui import theme_store
            theme_store.ensure_dir()
        apply_theme(app, bool(initial_config.get("high_contrast", False)),
                    initial_config.get("theme", ""))
        app_logging.info("Qt application ready (+%.0f ms)", _elapsed(started))
        app_logging.log_qt_environment()

        registered = ensure_registered()
        app_logging.info("Protocol handler: %s",
                         registered or "unavailable")
        app_logging.debug("startup: protocol registered (+%.0f ms)",
                          _elapsed(started))

        server = QLocalServer()
        QLocalServer.removeServer(SERVER_NAME)
        if server.listen(SERVER_NAME):
            app_logging.debug("Single-instance server listening")
        else:
            # another process holds the pipe; keep going with a window anyway
            app_logging.warning(
                "Single-instance server failed (%s); another instance may be "
                "headless", server.errorString())

        window = MainWindow()
        app_logging.info("Main window built (+%.0f ms)", _elapsed(started))
        try:
            from .app_update import sweep_leftovers
            sweep_leftovers()
            app_logging.debug("startup: update leftovers swept (+%.0f ms)",
                              _elapsed(started))
        except Exception as exc:
            app_logging.warning("Could not sweep update leftovers: %s", exc)
        window._local_server = server
        server.newConnection.connect(
            lambda: _accept_connection(window, server))
        if url:
            window.enqueue_protocol_url(url)
        window.show()
        app_logging.info("Main window shown (+%.0f ms) geometry=%s",
                         _elapsed(started), window.geometry().getRect())
        if app_logging.is_enabled():
            QTimer.singleShot(0, lambda: app_logging.start_freeze_watchdog(app))
    except Exception as exc:
        # last resort: keep the traceback in the log and show the clean line
        err = capture(exc)
        log_error(err)
        if sys.stderr is not None:      # windowed builds have no stderr
            traceback.print_exc()
        if QApplication.instance() is not None:
            try:
                dialogs.error(None, i18n.t("app.startup_failed"), str(err))
            except Exception:
                _native_error("dreamSort failed to start", str(err))
        else:
            _native_error("dreamSort failed to start", str(err))
        return 1
    code = app.exec()
    app_logging.info("Event loop exited with code %s after %.0f ms",
                     code, _elapsed(started))
    return code


if __name__ == "__main__":
    sys.exit(main())
