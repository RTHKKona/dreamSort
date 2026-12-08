# thread plumbing

import time
import traceback

from PySide6.QtCore import QCoreApplication, QObject, QThread, Signal, Slot

from .. import app_logging
from ..errors import DreamSortError, ErrorCode, capture


class Worker(QObject):
    # run in a thread

    progress = Signal(object)      # dict
    finished = Signal(object)      # result
    error = Signal(str)           # user-facing line
    error_info = Signal(object)    # DreamSortError

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._label = (getattr(fn, "__qualname__", None)
                       or getattr(fn, "__name__", None) or repr(fn))

    def fail(self, exc, code=None, context=""):
        # report a failure on both signals; accepts an exception or string.
        # legacy string signal first so existing handlers always run.
        if isinstance(exc, BaseException):
            err = capture(exc, code=code, context=context)
            traceback.print_exception(type(exc), exc, exc.__traceback__)
        else:
            err = DreamSortError(code or ErrorCode.UNKNOWN,
                                 context=str(exc))
        # processing failures must land in dreamsort.log too
        app_logging.log_error(err)
        self.error.emit(str(err))
        self.error_info.emit(err)

    @Slot()
    def run(self):
        # subclasses override work(); overriding this slot runs on the gui thread
        app_logging.debug("Worker start: %s", self._label)
        started = time.monotonic()
        try:
            self.work()
        finally:
            app_logging.debug("Worker end: %s (%.0f ms)",
                              self._label,
                              (time.monotonic() - started) * 1000)
            self._return_to_gui_thread()

    def _return_to_gui_thread(self):
        # deleteLater would otherwise destroy this wrapper on the worker
        # thread: ~QObject holds Qt's signal mutex while PySide waits for the
        # GIL, and the GUI thread holds the GIL while waiting for that mutex
        app = QCoreApplication.instance()
        if (app is not None and self.thread() is QThread.currentThread()
                and QThread.currentThread() is not app.thread()):
            self.moveToThread(app.thread())

    def work(self):
        try:
            result = self._fn(*self._args, **self._kwargs)
        except Exception as exc:
            self.fail(exc)
            return
        self.finished.emit(result)


class _CallbackBridge(QObject):
    def __init__(self, parent, on_done, on_error, on_progress,
                 on_error_info):
        super().__init__(parent)
        self._on_done = on_done
        self._on_error = on_error
        self._on_progress = on_progress
        self._on_error_info = on_error_info

    @Slot(object)
    def done(self, value):
        if self._on_done:
            self._on_done(value)

    @Slot(str)
    def error(self, message):
        if self._on_error:
            self._on_error(message)

    @Slot(object)
    def progress(self, value):
        if self._on_progress:
            self._on_progress(value)

    @Slot(object)
    def error_info(self, value):
        if self._on_error_info:
            self._on_error_info(value)


def _track(parent, thread, worker):
    # keep refs alive
    if parent is None:
        return
    active = getattr(parent, "_active_threads", None)
    if active is None:
        active = []
        parent._active_threads = active
    entry = (thread, worker)
    active.append(entry)

    def _release():
        if entry in active:
            active.remove(entry)

    thread.finished.connect(_release)


def _wire(parent, thread, worker, on_done, on_error, on_progress,
          on_error_info=None):
    label = (getattr(worker, "_label", None)
             or worker.__class__.__name__)
    thread.setObjectName(label[:40])
    app_logging.debug("Worker thread created: %s", label)
    thread.finished.connect(
        lambda: app_logging.debug("Worker thread finished: %s", label))
    worker.finished.connect(thread.quit)
    worker.error.connect(thread.quit)
    worker.error_info.connect(thread.quit)
    # optional signal for jobs that stop without a result
    cancelled = getattr(worker, "cancelled", None)
    if cancelled is not None:
        cancelled.connect(thread.quit)
    callbacks = (on_done, on_error, on_progress, on_error_info)
    bridge = None
    if any(callbacks):
        bridge = _CallbackBridge(parent if parent is not None else thread,
                                 *callbacks)
        thread._callback_bridge = bridge
        worker.finished.connect(bridge.done)
        worker.error.connect(bridge.error)
        worker.error_info.connect(bridge.error_info)
        worker.progress.connect(bridge.progress)
        thread.finished.connect(bridge.deleteLater)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)
    _track(parent, thread, worker)


def run_in_thread(parent, fn, *args, on_done=None, on_error=None,
                  on_progress=None, on_error_info=None, **kwargs):
    # fire and forget
    thread = QThread(parent)
    worker = Worker(fn, *args, **kwargs)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    _wire(parent, thread, worker, on_done, on_error, on_progress,
          on_error_info)
    thread.start()
    return thread, worker


def run_worker(parent, worker, on_done=None, on_error=None, on_progress=None,
               on_error_info=None, start_slot="run"):
    # custom worker
    thread = QThread(parent)
    worker.moveToThread(thread)
    thread.started.connect(getattr(worker, start_slot))
    _wire(parent, thread, worker, on_done, on_error, on_progress,
          on_error_info)
    thread.start()
    return thread, worker
