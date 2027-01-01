# UI scale helpers, live geometry, and toolbar alignment tests

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest.mock import patch
import json
import tempfile
import unittest

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from dreamsort.storage import config
from dreamsort.ui import scale
from dreamsort.ui import scale, theme
from dreamsort.ui.main_window import DreamSortView
import dreamsort.storage as storage

def app():
    return QApplication.instance() or QApplication([])


class ScaleMathTests(unittest.TestCase):
    def setUp(self):
        self.old = scale.current_percent()
        scale._records.clear()
        scale._percent = 100

    def tearDown(self):
        scale._percent = self.old

    def test_presets_qss_and_config_round_trip(self):
        self.assertEqual(scale.sanitize_percent("bad"), 100)
        self.assertEqual(scale.sanitize_percent(0), 100)
        self.assertEqual(scale.sanitize_percent(132), 125)
        self.assertEqual(scale.step_percent(100, 1), 110)
        self.assertEqual(scale.step_percent(100, -1), 90)
        self.assertEqual(scale.step_percent(150, 1), 150)
        self.assertEqual(scale.step_percent(75, -1), 75)

        qss = ("QLabel { color: #ffebcd; padding: 4px 10px; "
               "font-size: 10px; border: 1px solid #555555; "
               "background: rgba(20, 20, 20, 170); width: 50%; "
               "image: url(icon_2px.png); }")
        scaled = scale.scale_qss(qss, 1.5)
        self.assertIn("color: #ffebcd", scaled)
        self.assertIn("padding: 6px 15px", scaled)
        self.assertIn("font-size: 15px", scaled)
        self.assertIn("border: 1px solid #555555", scaled)
        self.assertIn("rgba(20, 20, 20, 170)", scaled)
        self.assertIn("url(icon_2px.png)", scaled)

        tmp = tempfile.mkdtemp()
        old_path = config.config_path
        config.config_path = lambda: os.path.join(tmp, "config.json")
        try:
            self.assertEqual(config.ui_scale_preference({}), 100)
            self.assertEqual(config.ui_scale_preference({"ui_scale": 125}), 125)
            self.assertEqual(config.set_ui_scale_preference(132), 125)
            self.assertEqual(config.ui_scale_preference(), 125)
            with open(config.config_path(), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["ui_scale"], 125)
        finally:
            config.config_path = old_path


class ScaleLiveTests(unittest.TestCase):
    def setUp(self):
        self.app = app()
        self.old = scale.current_percent()
        scale._records.clear()
        scale._percent = 100

    def tearDown(self):
        scale.apply_scale(self.old, self.app)
        scale._records.clear()
        scale._percent = self.old

    def test_live_geometry_wheel_filter_and_style_update(self):
        holder = QWidget()
        label = QLabel("test", holder)
        scale.set_fixed(label, w=100, h=24)
        scale.track_style(label, "padding: 2px 6px; color: #ffebcd;")
        self.assertEqual(label.width(), 100)
        self.assertEqual(label.height(), 24)
        scale.apply_scale(150, self.app)
        self.assertEqual(label.width(), 150)
        self.assertEqual(label.height(), 36)
        self.assertIn("padding: 3px 9px", label.styleSheet())
        self.assertIn("#ffebcd", label.styleSheet())
        holder.deleteLater()
        scale.apply_scale(100, self.app)

        seen = []
        filt = scale.WheelScaleFilter(seen.append)
        self.app.installEventFilter(filt)
        try:
            def wheel(delta, mods):
                return QWheelEvent(
                    QPointF(10, 10), QPointF(10, 10), QPoint(0, 0),
                    QPoint(0, delta), Qt.NoButton, mods, Qt.NoScrollPhase,
                    False)
            plain = wheel(120, Qt.NoModifier)
            self.assertFalse(filt.eventFilter(None, plain))
            ctrl = wheel(120, Qt.ControlModifier)
            self.assertTrue(filt.eventFilter(None, ctrl))
            self.assertTrue(ctrl.isAccepted())
            self.assertEqual(filt._pending, 110)
            self.assertTrue(filt.eventFilter(
                None, wheel(120, Qt.ControlModifier)))
            self.assertEqual(filt._pending, 125)
            filt._flush()
            self.assertEqual(seen, [125])
        finally:
            self.app.removeEventFilter(filt)


class MainWindowScaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = app()

    def setUp(self):
        self.old = scale.current_percent()
        scale._percent = 100
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "config.json")
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"remember_mode": True, "mode": "recomp",
                       "logging_enabled": False}, handle)
        self.old_path = config.config_path
        config.config_path = lambda: self.path

    def tearDown(self):
        config.config_path = self.old_path
        scale.apply_scale(self.old, self.app)
        scale._percent = self.old

    def test_menu_zoom_ratio_and_contrast(self):
        from dreamsort.ui import theme
        from dreamsort.ui.main_window import MainWindow
        w = MainWindow()
        w.view.run_scan = lambda: None
        w.show()
        self.app.processEvents()
        self.assertTrue(w._update_check_timer.isActive())
        closed_cleanly = False
        try:
            titles = [action.text().replace("&", "")
                      for action in w.menuBar().actions()]
            self.assertEqual(titles, ["File", "View", "Language", "Help"])
            view_actions = [action.text() for action in
                            w.menuBar().actions()[1].menu().actions()]
            self.assertIn("High Contrast", view_actions)
            self.assertNotIn("Language", view_actions)
            lang_actions = [action.text() for action in
                            w.language_menu.actions()]
            self.assertEqual(lang_actions, [
                "System default", "English", "Deutsch", "Español",
                "Français", "Português (Brasil)", "Simplified Chinese (chS)",
                "Traditional Chinese (chT)", "日本語", "한국어"])
            self.assertEqual(len([a for a in w.language_menu.actions()
                                  if a.isChecked()]), 1)
            self.assertTrue(w.view.list_widget is not None)

            w.view.apply_splitter_layout()
            self.app.processEvents()
            before = list(w.view.splitter.sizes())
            self.assertGreater(before[0], 0)
            self.assertGreater(before[1], 0)
            w.view._status("unsaved order")
            w._apply_ui_scale(150)
            self.app.processEvents()
            self.app.processEvents()
            self.assertEqual(scale.current_percent(), 150)
            self.assertEqual(w.view.status_label.text(), "unsaved order")
            after = list(w.view.splitter.sizes())
            self.assertGreaterEqual(len(after), 2)
            self.assertGreater(after[0], 0)
            self.assertGreater(after[1], 0)
            self.assertEqual(w.view.browse_btn.width(), 66)
            self.assertEqual(w.minimumWidth() <= 800, True)

            w._toggle_high_contrast(True)
            self.assertTrue(theme.high_contrast())
            self.assertIn("#000000", theme.build_qss(theme.tokens(), True))
            w._toggle_high_contrast(False)
            self.assertFalse(theme.high_contrast())
            self.assertIn("#ffebcd", theme.build_qss(
                theme.tokens(), False, 1.0))
            w._reset_ui_scale()
            self.app.processEvents()
            self.app.processEvents()
            self.assertEqual(scale.current_percent(), 100)
            self.assertEqual(w.view.browse_btn.width(), 44)
        finally:
            w.close()
            closed_cleanly = not w._update_check_timer.isActive()
            w.hide()
            w.deleteLater()
            self.app.processEvents()
            self.assertTrue(closed_cleanly)

    def test_mode_switch_survives_config_write_failure(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"remember_mode": True, "mode": "ryujinx",
                       "logging_enabled": False}, handle)
        from dreamsort.ui import dialogs
        from dreamsort.ui.main_window import MainWindow
        w = MainWindow()
        w.view.run_scan = lambda: None
        w.show()
        self.app.processEvents()
        old = w.view
        try:
            with patch.object(dialogs.ModeSelectorDialog, "ask",
                              return_value=("eden", True)), \
                    patch("dreamsort.ui.main_window.write_config",
                          side_effect=OSError("blocked")):
                w.prompt_mode_switch()
            self.app.processEvents()
            self.assertIsNot(w.view, old)
            self.assertEqual(w.view.mode, "eden")
            self.assertTrue(w.view.isVisible())
            self.assertIn("Eden", w.windowTitle())
        finally:
            w.close()
            w.hide()
            w.deleteLater()
            self.app.processEvents()


class ConfigFallbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old_cache = storage._config_path_cache
        self.old_writable = storage._writable_directory

    def tearDown(self):
        storage._config_path_cache = self.old_cache
        storage._writable_directory = self.old_writable

    def test_config_falls_back_when_app_folder_is_readonly(self):
        if os.name == "nt":
            env_patch = patch.dict(os.environ, {"LOCALAPPDATA": self.tmp})
            expected = os.path.join(self.tmp, "dreamSort", "config.json")
        else:
            env_patch = patch.dict(
                os.environ, {"XDG_DATA_HOME": self.tmp})
            expected = os.path.join(self.tmp, "dreamsort", "config.json")
        with env_patch:
            storage._config_path_cache = None
            storage._writable_directory = lambda _path: False
            path = storage.config_path()
            self.assertEqual(path, expected)
            storage.write_config({"mode": "eden", "remember_mode": True})
            self.assertEqual(storage.read_config()["mode"], "eden")

    def test_linux_frozen_appimage_uses_xdg_data_dir(self):
        from dreamsort import app_logging
        from dreamsort.app_update import settings as update_settings
        from dreamsort.ui import theme_store
        apps = os.path.join(self.tmp, "Applications")
        os.makedirs(os.path.join(apps, "update_cache"))
        exe = os.path.join(apps, "dreamSort-8.1.4-x86_64.AppImage")
        with open(exe, "w", encoding="utf-8") as handle:
            handle.write("")
        data = os.path.join(self.tmp, "xdg-data")
        extra = {
            "XDG_DATA_HOME": data,
            "XDG_CONFIG_HOME": os.path.join(self.tmp, "xdg-config"),
        }
        with patch.object(storage.os, "name", "posix"), \
                patch.object(storage.sys, "frozen", True, create=True), \
                patch.object(storage.sys, "executable", exe), \
                patch.dict(os.environ, extra, clear=False):
            for key in ("APPDIR", "APPIMAGE", "DREAMSORT_THEMES_DIR",
                        "DREAMSORT_UPDATE_ROOT"):
                os.environ.pop(key, None)
            storage._config_path_cache = None
            path = storage.config_path()
            self.assertEqual(
                path, os.path.join(data, "dreamsort", "config.json"))
            self.assertFalse(os.path.exists(os.path.join(apps, "config.json")))
            self.assertEqual(app_logging.default_log_dir(),
                             os.path.dirname(path))
            self.assertEqual(theme_store.themes_dir(),
                             os.path.join(os.path.dirname(path), "themes"))
            self.assertEqual(update_settings.app_dir(),
                             os.path.dirname(path))
            self.assertEqual(update_settings.state_dir(),
                             os.path.dirname(path))
            storage.write_config({"mode": "ryujinx", "remember_mode": True})
            self.assertTrue(os.path.isfile(path))
            self.assertEqual(storage.read_config()["mode"], "ryujinx")

    def test_linux_frozen_portable_folder_stays_beside_app(self):
        apps = os.path.join(self.tmp, "Portable")
        os.makedirs(os.path.join(apps, "downloads"))
        os.makedirs(os.path.join(apps, "update_cache"))
        exe = os.path.join(apps, "dreamSort-linux-x64")
        with open(exe, "w", encoding="utf-8") as handle:
            handle.write("")
        data = os.path.join(self.tmp, "xdg-data")
        with patch.object(storage.os, "name", "posix"), \
                patch.object(storage.sys, "frozen", True, create=True), \
                patch.object(storage.sys, "executable", exe), \
                patch.dict(os.environ, {"XDG_DATA_HOME": data}, clear=False):
            for key in ("APPDIR", "APPIMAGE"):
                os.environ.pop(key, None)
            storage._config_path_cache = None
            path = storage.config_path()
            self.assertEqual(path, os.path.join(apps, "config.json"))
            self.assertFalse(os.path.exists(
                os.path.join(data, "dreamsort", "config.json")))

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

    def test_popup_buttons_alignment_and_menu_click(self):
        for percent in (100, 125, 150):
            with self.subTest(percent=percent):
                if scale.current_percent() != percent:
                    scale.apply_scale(percent, self.app)
                self.app.processEvents()
                refresh = self.view.refresh_btn
                for button in (self.view.cheat_btn, self.view.more_btn,
                               self.view.auto_sort_btn):
                    self.assertEqual(button.geometry().top(),
                                     refresh.geometry().top())
                    self.assertEqual(button.height(), refresh.height())
                    self.assertGreater(button.maximumHeight(), 1000)
        self.view.cheat_menu.popup = (
            lambda *_args: setattr(self, "_menu_popped", True))
        self._menu_popped = False
        self.view.cheat_btn.click()
        self.assertTrue(self._menu_popped)

if __name__ == "__main__":
    unittest.main()
