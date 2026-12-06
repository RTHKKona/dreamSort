import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from dreamsort.gamebanana.service import GameBananaService
from dreamsort.ui.download_panel import DownloadQueuePanel


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.service = GameBananaService()
        self.service._pump = lambda: None
        self.panel = DownloadQueuePanel(self.service)

    def _enqueue(self, file_id):
        self.service._start_download({
            "profile": {"name": "Mod %s" % file_id},
            "file": {"id": file_id, "name": "a%s.zip" % file_id,
                     "url": "http://localhost/x", "size": 1},
            "context": {"hold": True}})

    def test_start_button_tracks_waiting_entries(self):
        self.assertFalse(self.panel.start_btn.isEnabled())
        self._enqueue("1")
        self._enqueue("2")
        self.assertTrue(self.panel.start_btn.isEnabled())
        self.assertIn("2", self.panel.start_btn.text())

        self.panel.start_btn.click()

        self.assertFalse(self.panel.start_btn.isEnabled())
        self.assertEqual(
            [entry["status"] for entry in self.service.entries()],
            ["queued", "queued"])

    def test_delete_key_handler_removes_selected_rows(self):
        self._enqueue("1")
        self._enqueue("2")
        self.panel.list.item(0).setSelected(True)

        self.panel._remove_selected()

        self.assertEqual(self.panel.list.count(), 1)
        self.assertEqual(self.panel.list.item(0).data(Qt.UserRole),
                         self.service.entries()[0]["id"])


if __name__ == "__main__":
    unittest.main()
