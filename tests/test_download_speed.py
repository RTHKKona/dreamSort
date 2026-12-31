import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from dreamsort.ui.download_panel import DownloadQueuePanel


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

    def test_header_shows_live_speed_and_clears_when_done(self):
        entries = [{"id": 1, "label": "a.zip", "status": "downloading",
                    "total": 1000, "received": 512, "speed": 2048,
                    "speed_at": time.monotonic()}]
        service = _Service(entries)
        panel = DownloadQueuePanel(service)
        try:
            self.assertEqual(panel.speed.text(), "2.0 KB/s")
            self.assertTrue(panel._speed_timer.isActive())

            entries[:] = [{"id": 1, "label": "a.zip", "status": "ready",
                           "total": 1000, "received": 1000}]
            service.queue_changed.emit()
            self.assertEqual(panel.speed.text(), "")
            self.assertFalse(panel._speed_timer.isActive())
        finally:
            panel.deleteLater()
            self.app.processEvents()

    def test_stalled_speed_drops_to_zero(self):
        entries = [{"id": 1, "label": "a.zip", "status": "downloading",
                    "total": 0, "received": 0, "speed": 2048,
                    "speed_at": time.monotonic() - 5.0}]
        service = _Service(entries)
        panel = DownloadQueuePanel(service)
        try:
            self.assertEqual(panel.speed.text(), "0.0 B/s")
        finally:
            panel.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
