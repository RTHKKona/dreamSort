import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from dreamsort.gamebanana.service import GameBananaService
from dreamsort.ui.download_panel import DownloadQueuePanel
from dreamsort.ui.main_window import DreamSortView


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        patcher = patch("dreamsort.gamebanana.service.config_path",
                        return_value=os.path.join(self.temporary.name, "config.json"))
        patcher.start()
        self.addCleanup(patcher.stop)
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

    def _build_view(self):
        self.host = QWidget()
        self.host.gb_service = self.service
        with patch("dreamsort.ui.main_window.read_config", return_value={}), \
                patch("dreamsort.ui.main_window.QTimer.singleShot"):
            self.view = DreamSortView("ryujinx", self.host)
        self.addCleanup(self.host.close)
        return self.view

    def test_drawer_opens_only_for_new_queue_entries(self):
        view = self._build_view()
        self.assertTrue(view.download_strip.isHidden())
        self.assertEqual(view.downloads_btn.text(), "Downloads \u25b4")
        self.assertEqual(view.downloads_btn.accessibleName(), "Open downloads")
        self._enqueue("1")
        self.assertFalse(view.download_strip.isHidden())
        self.assertEqual(view.downloads_btn.text(), "Downloads \u25be")
        self.assertEqual(view.downloads_btn.accessibleName(), "Close downloads")
        view.downloads_btn.click()
        self.assertEqual(view.downloads_btn.text(), "Downloads \u25b4")
        self.service.start_waiting()
        self.assertTrue(view.download_strip.isHidden())
        self.assertEqual(view.downloads_btn.text(), "Downloads \u25b4")
        entry = self.service.entries()[0]
        entry["status"] = "ready"
        self.service.queue_changed.emit()
        self.assertTrue(view.download_strip.isHidden())
        self.service.remove_download(entry["id"])
        self.assertTrue(view.download_strip.isHidden())
        self._enqueue("2")
        self.assertFalse(view.download_strip.isHidden())
        self.assertEqual(view.downloads_btn.text(), "Downloads \u25be")

    def test_drawer_button_arrow_tracks_manual_open_and_close(self):
        view = self._build_view()
        view.downloads_btn.click()
        self.assertFalse(view.download_strip.isHidden())
        self.assertEqual(view.downloads_btn.text(), "Downloads \u25be")
        view.downloads_btn.click()
        self.assertTrue(view.download_strip.isHidden())
        self.assertEqual(view.downloads_btn.text(), "Downloads \u25b4")

    def test_existing_queue_does_not_open_drawer_on_view_creation(self):
        self._enqueue("1")
        view = self._build_view()
        self.assertTrue(view.download_strip.isHidden())
        self.service.start_waiting()
        self.assertTrue(view.download_strip.isHidden())
        self._enqueue("2")
        self.assertFalse(view.download_strip.isHidden())

    def test_update_progress_is_left_of_button(self):
        view = self._build_view()
        layout = view.updates_btn.parentWidget().layout()
        self.assertLess(layout.indexOf(view.updates_progress_label),
                        layout.indexOf(view.updates_progress))
        self.assertLess(layout.indexOf(view.updates_progress),
                        layout.indexOf(view.updates_btn))


if __name__ == "__main__":
    unittest.main()
