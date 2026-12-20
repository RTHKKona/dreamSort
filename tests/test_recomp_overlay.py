# blurred post-launch findings overlay behavior (offscreen)

import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton

from dreamsort.ui import recomp_issues_overlay
from dreamsort.ui.recomp_issues_overlay import (
    RecompIssuesOverlay, blur_pixmap,
)


class OverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QMainWindow()
        self.window.resize(920, 620)
        self.container = QLabel("background content", self.window)
        self.window.setCentralWidget(self.container)
        self.menu = self.window.menuBar().addMenu("File")
        self.action = self.menu.addAction("Exit")
        self.button = QPushButton("Behind", self.container)
        self.window.show()
        self.app.processEvents()
        self.overlay = RecompIssuesOverlay(self.window,
                                           log_folder=tempfile.gettempdir())
        self.closed = []
        self.open_folder = []
        self.overlay.closed.connect(lambda: self.closed.append(True))
        self.overlay.open_folder_requested.connect(
            lambda: self.open_folder.append(True))
        self.findings = [
            {"id": "forge.load_failed", "severity": "error",
             "params": {"plugin": "Breaky"}, "line": "Failed to load plugin",
             "line_number": 4, "count": 1, "notify": True, "include": True},
            {"id": "crash.fatal", "severity": "critical", "params": {},
             "line": "FATAL: boom", "line_number": 5, "count": 3,
             "notify": True, "include": True},
            {"id": "forge.builtin_plugin", "severity": "info",
             "params": {"plugin": "Builtin"}, "line": "built in",
             "line_number": 2, "count": 1, "notify": False, "include": True},
        ]

    def tearDown(self):
        try:
            if self.overlay.is_active():
                self.overlay.dismiss()
        except RuntimeError:
            pass
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_blur_pixmap(self):
        source = QPixmap(160, 120)
        source.fill(Qt.red)
        blurred = blur_pixmap(source, factor=2, radius=3)
        self.assertFalse(blurred.isNull())
        self.assertEqual(blurred.size(), source.size())

    def test_present_blocks_background_and_escape_does_not_close(self):
        self.overlay.present(self.findings, None, tempfile.gettempdir())
        self.assertTrue(self.overlay.is_active())
        self.assertTrue(self.overlay.isVisible())
        self.assertEqual(self.overlay.geometry(), self.window.rect())
        self.assertIsNotNone(self.overlay._background)
        self.assertFalse(self.overlay._background.isNull())
        self.assertFalse(self.container.isEnabled())
        self.assertFalse(self.action.isEnabled())
        self.assertFalse(self.button.isEnabled())
        # three findings, severity sorted; the count line is translated
        self.assertEqual(
            self.overlay.title_label.text(), "Found 3 issues")
        self.assertIn("MHGU Recomp is still running",
                      self.overlay.lead_label.text())
        self.assertTrue(self.overlay.exit_label.isHidden())
        # Escape and outside mouse clicks are swallowed
        QTest.keyClick(self.overlay.close_btn, Qt.Key_Escape)
        self.assertTrue(self.overlay.is_active())
        QTest.mouseClick(self.overlay, Qt.LeftButton, Qt.NoModifier,
                         QPoint(5, 5))
        self.assertTrue(self.overlay.is_active())
        # Tab cycles only between the two footer buttons
        self.overlay._cycle_focus()
        # Close restores the UI and emits once
        self.overlay.close_btn.click()
        self.assertFalse(self.overlay.is_active())
        self.assertFalse(self.overlay.isVisible())
        self.assertTrue(self.container.isEnabled())
        self.assertTrue(self.action.isEnabled())
        self.assertTrue(self.button.isEnabled())
        self.assertEqual(self.closed, [True])
        self.overlay.close_btn.click()
        self.assertEqual(self.closed, [True])

    def test_set_report_updates_exit_and_open_folder_signal(self):
        self.overlay.present(self.findings[:1], None,
                             tempfile.gettempdir())
        exit_info = {"code": "20", "title": "Crashed in the port's own code",
                     "meaning": "runtime"}
        self.overlay.set_report(self.findings[:2], exit_info,
                                tempfile.gettempdir())
        self.assertEqual(self.overlay.title_label.text(), "Found 2 issues")
        self.assertEqual(self.overlay.exit_label.text(),
                         "Exit code 20 — Crashed in the port's own code")
        self.assertIn("has closed", self.overlay.lead_label.text())
        self.assertFalse(self.overlay.exit_label.isHidden())
        self.overlay.open_btn.click()
        self.assertEqual(self.open_folder, [True])

    def test_localized_overlay_labels(self):
        from dreamsort import i18n
        i18n.clear_cache()
        i18n.set_locale("de")
        try:
            overlay = RecompIssuesOverlay(self.window, log_folder="")
            overlay.present(self.findings[:2], None, "")
            self.assertEqual(overlay.title_label.text(),
                             "2 Probleme gefunden")
            self.assertIn("MHGU Recomp läuft noch",
                          overlay.lead_label.text())
            overlay.dismiss()
            overlay.deleteLater()
        finally:
            i18n.set_locale("en")


if __name__ == "__main__":
    unittest.main()