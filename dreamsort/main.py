# entry point

import os
import sys
import time
import traceback

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from . import app_logging
from .constants import VERSION
from .errors import capture, log_error
from .platform import ensure_registered
from .storage import config_path, read_config
from .ui import dialogs
from .ui.main_window import MainWindow
from .ui.theme import apply_theme, configure_high_dpi

SERVER_NAME = "dreamsort-single-instance"
PROTO_PREFIX = "drmsrt:"


def _send_to_existing(url):
    # hand the url to the running instance, if any
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if not socket.waitForConnected(600):
        return False
    if url:
        socket.write(url.encode("utf-8"))
        socket.flush()
        socket.waitForBytesWritten(600)
    socket.disconnectFromServer()
    return True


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


def main(argv=None):
    args = list(sys.argv if argv is None else argv)
    # helper mode: no Qt, no single-instance handling
    if "--apply-update" in args:
        from .app_update import apply_update
        return apply_update(args)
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
        apply_theme(app, bool(read_config().get("high_contrast", False)))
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
            app_logging.warning("Single-instance server failed: %s",
                                server.errorString())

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
            lambda: window.attach_protocol_connection(
                server.nextPendingConnection()))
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
                dialogs.error(None, "dreamSort failed to start", str(err))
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
