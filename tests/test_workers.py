# download worker, queue panel speed, and thread worker tests

import hashlib
import os
import pathlib
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (
    QCoreApplication, QEventLoop, QObject, Qt, QTimer, Signal,
)
from PySide6.QtWidgets import QApplication

from dreamsort.errors import DreamSortError, ErrorCode
from dreamsort.ui.download_panel import DownloadQueuePanel
from dreamsort.workers.download import DownloadWorker
from dreamsort.workers.thread_worker import Worker, run_in_thread, run_worker

class DownloadWorkerTests(unittest.TestCase):
    def test_progress_emission_and_smoothed_speed(self):
        worker = DownloadWorker({
            "url": "https://example.com/archive.zip",
            "dest": "/tmp/archive.zip",
            "entry_id": 7,
            "label": "Example archive",
        })
        updates = []
        worker.progress.connect(updates.append)
        with patch("dreamsort.workers.download.time.monotonic",
                   side_effect=(1.0, 1.05, 1.11, 1.12)):
            worker._emit_progress(10, 100)
            worker._emit_progress(20, 100)
            worker._emit_progress(30, 100)
            worker._emit_progress(100, 100, force=True)
        self.assertEqual([update["received"] for update in updates],
                         [10, 30, 100])
        self.assertTrue(all(update["entry_id"] == 7 for update in updates))

        updates.clear()
        worker = DownloadWorker({
            "url": "https://example.com/archive.zip",
            "dest": "/tmp/archive.zip",
            "entry_id": 7,
            "label": "Example archive",
        })
        worker.progress.connect(updates.append)
        with patch("dreamsort.workers.download.time.monotonic",
                   side_effect=(1.0, 1.5, 2.0)):
            worker._emit_progress(100, 1000)
            worker._emit_progress(1100, 1000)
            worker._emit_progress(2100, 1000)
        self.assertEqual([update["speed"] for update in updates],
                         [0, 2000, 2000])


class DownloadWorkerShaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = os.path.join(self.tmp.name, "source.bin")
        with open(self.source, "wb") as handle:
            handle.write(b"dreamSort test payload")
        self.url = pathlib.Path(self.source).as_uri()

    def test_sha_payloads_and_portable_archive(self):
        digest = hashlib.sha256(b"dreamSort test payload").hexdigest()
        worker = DownloadWorker({
            "url": self.url,
            "dest": os.path.join(self.tmp.name, "out", "source.bin"),
            "expected_sha256": digest,
            "label": "payload",
        })
        done = []
        worker.finished.connect(done.append)
        worker.work()
        self.assertEqual(len(done), 1)
        self.assertTrue(os.path.exists(done[0]["dest"]))

        worker = DownloadWorker({
            "url": self.url,
            "dest": os.path.join(self.tmp.name, "bad", "source.bin"),
            "expected_sha256": "0" * 64,
            "label": "payload",
        })
        errors = []
        done = []
        worker.error.connect(errors.append)
        worker.finished.connect(done.append)
        worker.work()
        self.assertEqual(done, [])
        self.assertEqual(len(errors), 1)
        self.assertFalse(os.path.exists(
            os.path.join(self.tmp.name, "bad", "source.bin")))

        raw = os.path.join(self.tmp.name, "dreamSort-v7.4.9-windows-x64.exe")
        with open(raw, "wb") as handle:
            handle.write(b"MZ" + b"\0" * 128)
        url = pathlib.Path(raw).as_uri()
        out = os.path.join(self.tmp.name, "portable",
                           "dreamSort-v7.4.9-windows-x64-portable.7z")
        worker = DownloadWorker({
            "url": url,
            "dest": os.path.join(self.tmp.name, "portable",
                                 "dreamSort-v7.4.9-windows-x64.exe"),
            "name": "dreamSort-v7.4.9-windows-x64.exe",
            "portable": out,
            "label": "dreamSort portable",
        })
        done = []
        worker.finished.connect(done.append)
        worker.work()
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["dest"], out)
        self.assertEqual(done[0]["bundle_error"], "")
        self.assertTrue(os.path.exists(out))
        self.assertFalse(os.path.exists(os.path.join(
            self.tmp.name, "portable", "dreamSort-v7.4.9-windows-x64.exe")))

class _Service(QObject):
    queue_changed = Signal()

    def __init__(self, entries):
        super().__init__()
        self._entries = entries

    def entries(self):
        return list(self._entries)

    def active_count(self):
        return sum(1 for entry in self._entries
                   if entry["status"] in ("waiting", "queued", "downloading",
                                          "fetching"))

    def waiting_count(self):
        return sum(1 for entry in self._entries
                   if entry["status"] == "waiting")

    def start_waiting(self):
        pass

    def clear_finished(self):
        pass

    def remove_download(self, _entry_id):
        pass

    def cancel_download(self, _entry_id):
        pass


class PanelSpeedTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def test_speed_live_stalled_and_clears_when_done(self):
        entries = [{"id": 1, "label": "a.zip", "status": "downloading",
                    "total": 1000, "received": 512, "speed": 2048,
                    "speed_at": time.monotonic()}]
        service = _Service(entries)
        panel = DownloadQueuePanel(service)
        try:
            self.assertEqual(panel.speed.text(), "2.0 KB/s")
            self.assertTrue(panel._speed_timer.isActive())
            entries[:] = [{"id": 1, "label": "a.zip", "status": "downloading",
                           "total": 0, "received": 0, "speed": 2048,
                           "speed_at": time.monotonic() - 5.0}]
            service.queue_changed.emit()
            self.assertEqual(panel.speed.text(), "0.0 B/s")
            entries[:] = [{"id": 1, "label": "a.zip", "status": "ready",
                           "total": 1000, "received": 1000}]
            service.queue_changed.emit()
            self.assertEqual(panel.speed.text(), "")
            self.assertFalse(panel._speed_timer.isActive())
        finally:
            panel.deleteLater()
            self.app.processEvents()


class ThreadWorkerTests(unittest.TestCase):
    def test_callbacks_and_subclasses_run_off_calling_thread(self):
        app = QCoreApplication.instance() or QCoreApplication([])
        parent = QObject()
        loop = QEventLoop()
        main_thread = threading.get_ident()
        result, callback_thread, seen = [], [], []

        def on_done(value):
            result.append(value)
            callback_thread.append(threading.get_ident())
            loop.quit()

        thread, _worker = run_in_thread(parent, lambda: 42, on_done=on_done)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        self.assertEqual(result, [42])
        self.assertEqual(callback_thread, [main_thread])
        self.assertTrue(thread.wait(1000))

        class Probe(Worker):
            def work(self):
                seen.append(threading.get_ident())
                self.finished.emit(None)

        loop = QEventLoop()
        thread, _worker = run_worker(parent, Probe(lambda: None),
                                     on_done=lambda _v: loop.quit())
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0], threading.get_ident())
        self.assertTrue(thread.wait(1000))


class WorkerOwnershipTests(unittest.TestCase):
    def test_worker_returns_to_gui_thread_before_deletion(self):
        app = QCoreApplication.instance() or QCoreApplication([])
        parent = QObject()
        owners = []

        thread, worker = run_in_thread(parent, time.sleep, 0.2)
        # direct connection: runs in the worker thread, before deleteLater
        thread.finished.connect(
            lambda: owners.append(worker.thread()), Qt.DirectConnection)
        deadline = time.monotonic() + 5
        while not owners and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)

        self.assertEqual(owners, [app.thread()])


class WorkerErrorSignalTests(unittest.TestCase):
    def test_failure_is_normalized_on_both_signals(self):
        # folded in from the old tests/thread_integration_check.py script
        app = QCoreApplication.instance() or QCoreApplication([])
        parent = QObject()
        loop = QEventLoop()
        seen = {}

        def check():
            if len(seen) == 2:
                loop.quit()

        def on_error(text):
            seen["text"] = text
            check()

        def on_error_info(err):
            seen["err"] = err
            check()

        def fail():
            raise FileNotFoundError("missing mod")

        thread, _worker = run_in_thread(parent, fail, on_error=on_error,
                                        on_error_info=on_error_info)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        # the test's parent is destroyed next; never destroy a running QThread
        self.assertTrue(thread.wait(5000))

        self.assertIsInstance(seen.get("err"), DreamSortError)
        self.assertEqual(seen["err"].code, ErrorCode.PATH_NOT_FOUND)
        self.assertTrue(seen["text"].startswith("[E13]"), seen.get("text"))

if __name__ == "__main__":
    unittest.main()
