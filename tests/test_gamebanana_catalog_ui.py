import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QCoreApplication, QEvent, QIODevice, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QApplication, QHeaderView, QListWidgetItem, QPushButton,
    QTableWidgetItem)

from dreamsort.ui.gamebanana_catalog import (
    DEFAULT_COLUMN_WIDTHS, PREVIEW_ROW_MARGIN, PREVIEW_SIZE,
    GameBananaCatalogDialog,
)


class GameBananaCatalogUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def _png_bytes():
        image = QImage(32, 16, QImage.Format_RGB32)
        image.fill(Qt.blue)
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        image.save(buffer, "PNG")
        return bytes(buffer.data())

    def test_gallery_renders_downloaded_images(self):
        dialog = GameBananaCatalogDialog(None, object())
        dialog._selected_mod_id = "123"

        dialog._show_gallery({
            "images": {"image-0": self._png_bytes()},
            "errors": [],
        }, "123")

        thumbnail = dialog.gallery_layout.itemAt(0).widget()
        self.assertIsNotNone(thumbnail.pixmap())
        self.assertFalse(thumbnail.pixmap().isNull())
        self.assertEqual(
            dialog.gallery_hint.text(), "Click an image to view it larger.")
        dialog.close()

    def test_search_result_preview_icon_is_populated(self):
        dialog = GameBananaCatalogDialog(None, object())
        dialog.results.setRowCount(1)
        dialog.results.setItem(0, 0, QTableWidgetItem("Loading…"))
        title = QTableWidgetItem("Test mod")
        title.setData(Qt.UserRole, "123")
        dialog.results.setItem(0, 1, title)
        dialog._search_generation = 2

        dialog._show_search_images({
            "images": {"123": QImage.fromData(self._png_bytes())},
            "errors": [],
        }, 2)

        self.assertFalse(dialog.results.item(0, 0).icon().isNull())
        self.assertEqual(
            dialog.results.rowHeight(0),
            PREVIEW_SIZE.height() + PREVIEW_ROW_MARGIN)
        dialog.close()

    def test_result_columns_are_resizable_and_readable_by_default(self):
        dialog = GameBananaCatalogDialog(None, object())
        dialog.show()
        self.app.processEvents()

        header = dialog.results.horizontalHeader()
        self.assertEqual(dialog.results.columnCount(),
                         len(DEFAULT_COLUMN_WIDTHS))
        self.assertEqual(
            [dialog.results.horizontalHeaderItem(column).text()
             for column in range(dialog.results.columnCount())],
            ["Preview", "Mod", "ID", "Updated"])
        self.assertTrue(all(
            header.sectionResizeMode(column)
            == QHeaderView.ResizeMode.Interactive
            for column in range(dialog.results.columnCount())))
        self.assertEqual(
            [dialog.results.columnWidth(column)
             for column in range(dialog.results.columnCount())],
            list(DEFAULT_COLUMN_WIDTHS))
        self.assertLessEqual(
            sum(dialog.results.columnWidth(column)
                for column in range(dialog.results.columnCount())),
            dialog.results.viewport().width())
        self.assertFalse(dialog.results.horizontalScrollBar().isVisible())
        self.assertGreaterEqual(
            dialog.results.viewport().width(),
            PREVIEW_SIZE.width() + DEFAULT_COLUMN_WIDTHS[1]
            + DEFAULT_COLUMN_WIDTHS[2] + DEFAULT_COLUMN_WIDTHS[3])
        dialog.close()

    def test_description_renders_safe_html_tables_and_formatting(self):
        dialog = GameBananaCatalogDialog(None, object())
        dialog._selected_mod_id = "746222"
        markup = (
            "<strong>World's Strongest</strong><br><br>"
            "<table><tr><th>Vanilla</th><th>Mod</th></tr>"
            "<tr><td>x1.25</td><td>x1.5</td></tr></table>"
            "<ul><li><code>MHGU Recomp</code></li></ul>"
            "<script>unsafe()</script>"
            "<img src='https://example.com/image.png'>"
        )

        dialog._show_profile({
            "name": "Worlds strongest",
            "mod_id": "746222",
            "text": markup,
            "description": "Short summary",
            "screenshot_urls": [],
            "files": [],
        }, "746222")
        self.app.processEvents()

        rendered = dialog.description.toPlainText()
        self.assertIn("World's Strongest", rendered)
        self.assertIn("Vanilla", rendered)
        self.assertIn("x1.25", rendered)
        self.assertIn("MHGU Recomp", rendered)
        self.assertNotIn("unsafe()", rendered)
        self.assertNotIn("example.com", dialog.description.toHtml())
        self.assertIn("table", dialog.description.toHtml().lower())
        dialog.close()


if __name__ == "__main__":
    unittest.main()


class QueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _show(self, dialog, mod_id, files):
        dialog._selected_mod_id = mod_id
        dialog._profile = {"name": "Mod %s" % mod_id}
        dialog.files.clear()
        for index, file_id in enumerate(files):
            item = QListWidgetItem("file %s" % file_id, dialog.files)
            item.setData(Qt.UserRole, file_id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if index == 0 else Qt.Unchecked)
        dialog._update_download_state()

    def test_add_emits_request_and_clears_checks(self):
        dialog = GameBananaCatalogDialog(None, object())
        requests = []
        dialog.add_requested.connect(
            lambda mod_id, files: requests.append((mod_id, files)))
        self.assertFalse(dialog.queue_btn.isEnabled())
        self._show(dialog, "1", ["10", "11"])
        self.assertTrue(dialog.queue_btn.isEnabled())

        dialog._add_to_queue()

        self.assertEqual(requests, [("1", ["10"])])
        self.assertFalse(dialog.queue_btn.isEnabled())

    def test_start_button_follows_the_app_queue_count(self):
        dialog = GameBananaCatalogDialog(None, object())
        self.assertFalse(dialog.download_btn.isEnabled())
        dialog.set_queued_count(2)
        self.assertTrue(dialog.download_btn.isEnabled())
        self.assertIn("2", dialog.queue_label.text())
        dialog.set_queued_count(0)
        self.assertFalse(dialog.download_btn.isEnabled())

    def test_start_closes_the_dialog_as_accepted(self):
        dialog = GameBananaCatalogDialog(None, object())
        dialog.set_queued_count(1)
        dialog.download_btn.click()
        self.assertEqual(dialog.result(), dialog.DialogCode.Accepted)

    def test_button_order(self):
        dialog = GameBananaCatalogDialog(None, object())
        texts = [button.text() for button in dialog.findChildren(QPushButton)
                 if button.text() in ("Add to queue",
                                      "Start download queue", "Close")]
        self.assertEqual(
            texts, ["Add to queue", "Start download queue", "Close"])


class DisposeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_dispose_waits_for_running_threads_before_deleting(self):
        import time
        from PySide6.QtCore import QEventLoop, QTimer
        from shiboken6 import isValid
        from dreamsort.workers.thread_worker import run_in_thread

        dialog = GameBananaCatalogDialog(None, object())
        thread, _worker = run_in_thread(dialog, time.sleep, 0.4)
        dialog.dispose()

        self.assertTrue(isValid(dialog))
        self.assertTrue(thread.isRunning())

        loop = QEventLoop()
        QTimer.singleShot(1500, loop.quit)
        loop.exec()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(isValid(dialog))

    def test_dispose_without_threads_deletes_immediately(self):
        from PySide6.QtCore import QEvent
        from shiboken6 import isValid

        dialog = GameBananaCatalogDialog(None, object())
        dialog.dispose()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(isValid(dialog))
