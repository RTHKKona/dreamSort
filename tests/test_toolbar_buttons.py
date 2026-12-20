# toolbar action row stays aligned across UI scale changes

import json
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort.storage import config
from dreamsort.ui import scale, theme
from dreamsort.ui.main_window import DreamSortView


class ToolbarButtonAlignmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.old_scale = scale.current_percent()
        scale._percent = 100
        theme.apply_theme(self.app, False)
        tmp = tempfile.mkdtemp()
        self.path = os.path.join(tmp, "config.json")
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"logging_enabled": False, "mode": "recomp"}, handle)
        self.old_path = config.config_path
        config.config_path = lambda: self.path
        self.view = DreamSortView("recomp")
        self.view.run_scan = lambda: None
        self.view.resize(1700, 750)
        self.view.show()
        self.app.processEvents()
        self.app.processEvents()

    def tearDown(self):
        config.config_path = self.old_path
        self.view.shutdown(1000)
        self.view.hide()
        self.view.deleteLater()
        scale.apply_scale(self.old_scale, self.app)
        self.app.processEvents()

    def test_popup_buttons_match_action_row_height_at_every_scale(self):
        for percent in (100, 125, 150):
            with self.subTest(percent=percent):
                if scale.current_percent() != percent:
                    scale.apply_scale(percent, self.app)
                self.app.processEvents()
                refresh = self.view.refresh_btn
                for button in (self.view.cheat_btn, self.view.more_btn):
                    self.assertEqual(button.geometry().top(),
                                     refresh.geometry().top())
                    self.assertEqual(button.height(), refresh.height())
                    self.assertGreater(button.maximumHeight(), 1000)

    def test_popup_button_click_opens_its_menu(self):
        self.view.cheat_menu.popup = (
            lambda *_args: setattr(self, "_menu_popped", True))
        self._menu_popped = False
        self.view.cheat_btn.click()
        self.assertTrue(self._menu_popped)


if __name__ == "__main__":
    unittest.main()
