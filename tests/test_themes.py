# custom themes and bundled icon override tests

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest.mock import patch
import json
import shutil
import tempfile
import unittest

from PySide6.QtCore import QPoint
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFrame, QLabel, QMainWindow, QPushButton, QVBoxLayout,
    QWidget,
)
from PySide6.QtWidgets import QApplication

from dreamsort.constants import Colors
from dreamsort.storage import config
from dreamsort.ui import icons
from dreamsort.ui import scale, theme, theme_store

def app():
    return QApplication.instance() or QApplication([])


class ThemeStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "themes")
        os.makedirs(self.root)
        self.env = patch.dict(os.environ,
                              {"DREAMSORT_THEMES_DIR": self.root})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def write_json(self, relative, data):
        path = os.path.join(self.root, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            if isinstance(data, str):
                handle.write(data)
            else:
                json.dump(data, handle)
        return path

    def test_discovers_files_and_folders_and_skips_bad_json(self):
        self.write_json("Night.json", {
            "name": "Night",
            "colors": {"window": "#123", "unknown_key": "#fff"},
        })
        self.write_json("Folder Theme/theme.json", {
            "name": "Folder Theme",
            "colors": {"text": "#ABCDEF"},
        })
        self.write_json("Broken.json", "{not json")
        self.write_json("BadColor.json", {"colors": {"window": "red"}})
        entries = theme_store.discover()
        self.assertEqual([(e.id, e.name) for e in entries], [
            ("dreamSort_darkTheme.json", "dreamSort Dark Theme"),
            ("Folder Theme/theme.json", "Folder Theme"),
            ("Night.json", "Night"),
        ])
        night = theme_store.load_theme("Night.json")
        self.assertEqual(night.colors, {"window": "#112233"})
        folder = theme_store.load_theme("Folder Theme/theme.json")
        self.assertEqual(folder.colors, {"text": "#abcdef"})

    def test_rejects_unsafe_paths_and_invalid_fields(self):
        with self.assertRaises(theme_store.ThemeError):
            theme_store.load_theme("../outside.json")
        with self.assertRaises(theme_store.ThemeError):
            theme_store.load_theme("a/b/theme.json")
        self.write_json("BadSize.json", {"font": {"size": 99}})
        with self.assertRaises(theme_store.ThemeError):
            theme_store.load_theme("BadSize.json")
        self.write_json("BadMode.json", {
            "background": {"image": "bg.png", "mode": "zoom"}})
        with self.assertRaises(theme_store.ThemeError):
            theme_store.load_theme("BadMode.json")
        self.write_json("Escape.json", {
            "background": {"image": "../outside.png"}})
        with self.assertRaises(theme_store.ThemeError):
            theme_store.load_theme("Escape.json")

    def test_missing_background_image_keeps_theme_colors(self):
        self.write_json("MissingBg.json", {
            "name": "Missing BG",
            "colors": {"window": "#010203"},
            "background": {"image": "missing.png"},
        })
        spec = theme_store.load_theme("MissingBg.json")
        self.assertEqual(spec.colors["window"], "#010203")
        self.assertEqual(spec.background_image, "")

    def test_ensure_dir_writes_edit_guide_without_overwriting_user_file(self):
        root = os.path.join(self.tmp, "fresh-themes")
        with patch.dict(os.environ, {"DREAMSORT_THEMES_DIR": root}):
            result = theme_store.ensure_dir()
            self.assertEqual(result, root)
            guide = os.path.join(root, "README.txt")
            with open(guide, encoding="utf-8") as handle:
                text = handle.read()
            for heading in ("colors", "font", "background", "cover", "overlay"):
                self.assertIn(heading, text)
            for token in theme_store.COLOR_TOKENS:
                self.assertIn(token, text)
            with open(guide, "w", encoding="utf-8") as handle:
                handle.write("custom notes\n")
            theme_store.ensure_dir()
            with open(guide, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "custom notes\n")

    def test_bundled_dreamsort_dark_theme_ships_as_json_and_is_provisioned(self):
        root = os.path.join(self.tmp, "fresh-default")
        with patch.dict(os.environ, {"DREAMSORT_THEMES_DIR": root}):
            spec = theme_store.default_spec()
            self.assertEqual(spec.name, "dreamSort Dark Theme")
            self.assertEqual(spec.colors, {
                key: theme_store.DEFAULT_TOKENS[key]
                for key in theme_store.COLOR_TOKENS})
            self.assertEqual(
                [(e.id, e.name) for e in theme_store.discover()],
                [("dreamSort_darkTheme.json", "dreamSort Dark Theme")])
            bundled = theme_store.load_theme("dreamSort_darkTheme.json")
            self.assertEqual(bundled.name, "dreamSort Dark Theme")
            self.assertEqual(bundled.colors, spec.colors)

            theme_store.ensure_dir()
            path = os.path.join(root, "dreamSort_darkTheme.json")
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            self.assertEqual(data["name"], "dreamSort Dark Theme")
            self.assertEqual(data["colors"], spec.colors)

            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"name": "Edited Default",
                           "colors": {"window": "#010101"}}, handle)
            theme_store.ensure_dir()
            self.assertEqual(theme_store.load_theme(
                "dreamSort_darkTheme.json").name, "Edited Default")


class ThemeApplyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = app()

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "themes")
        self.folder = os.path.join(self.root, "Aurora")
        os.makedirs(self.folder)
        self.env = patch.dict(os.environ,
                              {"DREAMSORT_THEMES_DIR": self.root})
        self.env.start()
        pix = QPixmap(32, 32)
        pix.fill(QColor("#ff0000"))
        pix.save(os.path.join(self.folder, "background.png"))

    def tearDown(self):
        theme.apply_theme(self.app, False, "")
        self.env.stop()

    def write_theme(self):
        path = os.path.join(self.folder, "theme.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({
                "name": "Aurora",
                "colors": {
                    "window": "#102030",
                    "text": "#00ff00",
                    "primary": "#112233",
                    "success": "#00aa00",
                    "disabled": "#222222",
                    "cheat": "#ff00ff",
                    "chip": "#00ffff",
                },
                "font": {
                    "family": "Courier New",
                    "monoFamily": "Lucida Console",
                    "size": 12,
                    "bold": True,
                },
                "background": {
                    "image": "background.png",
                    "mode": "stretch",
                    "opacity": 1.0,
                    "overlay": 0.0,
                },
            }, handle)
        return path

    def test_apply_colors_fonts_backdrop_and_high_contrast(self):
        self.write_theme()
        theme.apply_theme(self.app, False, "Aurora/theme.json")
        self.assertEqual(theme.current_theme_id(), "Aurora/theme.json")
        self.assertEqual(theme.current_theme_name(), "Aurora")
        self.assertEqual(theme.token("window"), "#102030")
        self.assertEqual(Colors.TEXT, "#00ff00")
        self.assertEqual(Colors.PRIMARY, "#112233")
        self.assertEqual(Colors.RESOLVED_CONFLICT, "#00aa00")
        self.assertEqual(theme.font_family(), "Courier New")
        self.assertEqual(theme.font_family(mono=True), "Lucida Console")
        self.assertEqual(theme.font_size(), 12.0)
        self.assertAlmostEqual(theme.font_scale(), 12.0 / 9.0)
        self.assertTrue(theme.background_active())
        qss = self.app.styleSheet()
        self.assertIn("#102030", qss)
        self.assertIn("QWidget#themeRoot", qss)
        font = scale.make_font()
        self.assertEqual(font.family(), "Courier New")
        self.assertAlmostEqual(font.pointSizeF(), 12.0)
        self.assertTrue(font.bold())
        mono = scale.make_font(mono=True, size=9)
        self.assertEqual(mono.family(), "Lucida Console")
        self.assertAlmostEqual(mono.pointSizeF(), 12.0)

        window = QMainWindow()
        window.resize(240, 160)
        host = QWidget()
        host.setObjectName("themeRoot")
        window.setCentralWidget(host)
        layout = QVBoxLayout(host)
        label = QLabel("Hello", host)
        layout.addWidget(label)
        layout.addWidget(QPushButton("Click", host))
        window.show()
        self.app.processEvents()
        try:
            image = window.grab().toImage()
            self.assertEqual(image.pixelColor(2, 2).name(), "#ff0000")
            self.assertEqual(label.font().family(), "Courier New")
            self.assertAlmostEqual(label.font().pointSizeF(), 12.0)
            self.assertTrue(label.font().bold())
        finally:
            window.hide()
            window.deleteLater()
            self.app.processEvents()

        theme.apply_theme(self.app, True, "Aurora/theme.json")
        self.assertTrue(theme.high_contrast())
        self.assertFalse(theme.background_active())
        self.assertEqual(theme.token("text"), "#ffffff")
        self.assertEqual(Colors.TEXT, "#ffffff")
        # tokens absent from the high-contrast table still use the defaults
        self.assertEqual(theme.token("cheat"), theme_store.DEFAULT_TOKENS["cheat"])
        self.assertEqual(theme.token("chip"), theme_store.DEFAULT_TOKENS["chip"])
        self.assertNotIn("QWidget#themeRoot", self.app.styleSheet())
        theme.apply_theme(self.app, False, "Aurora/theme.json")
        self.assertTrue(theme.background_active())
        self.assertEqual(Colors.TEXT, "#00ff00")

    def test_invalid_saved_theme_falls_back_to_default(self):
        theme.apply_theme(self.app, False, "Missing/theme.json")
        self.assertEqual(theme.current_theme_id(), "")
        self.assertEqual(theme.token("window"), "#2b2b2b")
        self.assertFalse(theme.background_active())

    def test_legend_holder_stays_transparent_under_backdrop(self):
        from dreamsort.ui.view.shell import ViewShellMixin
        self.write_theme()
        theme.apply_theme(self.app, False, "Aurora/theme.json")
        holder = ViewShellMixin._legend_item(None, "wins", "Wins", None)
        try:
            self.assertEqual(holder.objectName(), "legendItem")
            swatch = holder.findChild(QLabel, "legendSwatch")
            label = holder.findChild(QLabel, "legendLabel")
            self.assertEqual(swatch.property("kind"), "wins")
            self.assertEqual(label.text(), "Wins")
            self.assertEqual(swatch.styleSheet(), "")
            self.assertEqual(label.styleSheet(), "")
            self.assertIn("QWidget#legendItem { background: transparent; }",
                          self.app.styleSheet())
            self.assertIn(
                'QLabel#legendSwatch[kind="wins"] { background: #00aa00;',
                self.app.styleSheet())
        finally:
            holder.deleteLater()


class ThemeMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = app()

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "themes")
        os.makedirs(self.root)
        with open(os.path.join(self.root, "Ocean.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"name": "Ocean", "colors": {"window": "#012345"}},
                      handle)
        self.path = os.path.join(self.tmp, "config.json")
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({
                "remember_mode": True,
                "mode": "recomp",
                "logging_enabled": False,
                "theme": "Ocean.json",
            }, handle)
        self.old_path = config.config_path
        config.config_path = lambda: self.path
        self.env = patch.dict(os.environ,
                              {"DREAMSORT_THEMES_DIR": self.root})
        self.env.start()
        theme.apply_theme(self.app, False, "Ocean.json")

    def tearDown(self):
        config.config_path = self.old_path
        theme.apply_theme(self.app, False, "")
        self.env.stop()

    def test_view_theme_menu_lists_and_saves_theme(self):
        from dreamsort.ui.main_window import MainWindow
        window = MainWindow()
        window.view.run_scan = lambda: None
        window.show()
        self.app.processEvents()
        try:
            legend_bar = window.view.findChild(QFrame, "legendBar")
            self.assertIsNotNone(legend_bar)
            self.assertEqual(
                len(legend_bar.findChildren(QWidget, "legendItem")), 5)
            self.assertIn("QFrame#legendBar", self.app.styleSheet())
            labels = [a.text() for a in window.theme_menu.actions()
                      if a.isCheckable()]
            self.assertEqual(labels, ["dreamSort Dark Theme", "Ocean"])
            checked = [a for a in window.theme_menu.actions()
                       if a.isCheckable() and a.isChecked()]
            self.assertEqual([a.text() for a in checked], ["Ocean"])
            theme.apply_theme(self.app, False, "")
            window._refresh_theme_menu()
            checked = [a for a in window.theme_menu.actions()
                       if a.isCheckable() and a.isChecked()]
            self.assertEqual([a.text() for a in checked],
                             ["dreamSort Dark Theme"])
            self.assertEqual(theme.current_theme_name(), "dreamSort Dark Theme")
            theme.apply_theme(self.app, False, "Ocean.json")
            window._refresh_theme_menu()
            default_action = next(
                a for a in window.theme_menu.actions()
                if a.isCheckable() and a.text() == "dreamSort Dark Theme")
            default_action.trigger()
            self.app.processEvents()
            self.assertEqual(theme.current_theme_id(), "dreamSort_darkTheme.json")
            self.assertEqual(theme.token("window"), "#2b2b2b")
            self.assertEqual(window.view.theme, "dreamSort_darkTheme.json")
            with open(self.path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle).get("theme"),
                                 "dreamSort_darkTheme.json")
            window._refresh_theme_menu()
            labels = [a.text() for a in window.theme_menu.actions()
                      if a.isCheckable()]
            self.assertEqual(labels, ["dreamSort Dark Theme", "Ocean"])
        finally:
            window.view.shutdown(1000)
            window.hide()
            window.deleteLater()
            self.app.processEvents()

    def test_live_switch_recolours_legend_swatches_and_labels(self):
        from dreamsort.ui.main_window import MainWindow
        with open(os.path.join(self.root, "Day.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({
                "name": "Day",
                "colors": {
                    "surface": "#363636",
                    "border": "#5f5f5f",
                    "textMuted": "#aabbcc",
                    "success": "#00aa00",
                    "error": "#ff5555",
                    "noConflict": "#3366ff",
                    "selectedBar": "#ffaa00",
                    "disabled": "#444444",
                },
            }, handle)
        window = MainWindow()
        window.view.run_scan = lambda: None
        window.show()
        self.app.processEvents()
        try:
            legend_bar = window.view.findChild(QFrame, "legendBar")
            window._select_theme("Day.json")
            self.app.processEvents()
            image = legend_bar.grab().toImage()
            dpr = image.devicePixelRatio()
            expected = {
                "wins": "#00aa00", "loses": "#ff5555", "loaded": "#3366ff",
                "selected": "#ffaa00", "disabled": "#444444",
            }
            items = legend_bar.findChildren(QWidget, "legendItem")
            self.assertEqual(len(items), 5)
            for item in items:
                swatch = item.findChild(QLabel, "legendSwatch")
                label = item.findChild(QLabel, "legendLabel")
                point = swatch.mapTo(legend_bar, swatch.rect().center())
                self.assertEqual(
                    image.pixelColor(int(point.x() * dpr),
                                     int(point.y() * dpr)).name(),
                    expected[swatch.property("kind")])
                origin = label.mapTo(legend_bar, QPoint(0, 0))
                rect = label.rect()
                ink = {
                    image.pixelColor(int((origin.x() + x) * dpr),
                                     int((origin.y() + y) * dpr)).name()
                    for y in range(rect.top(), rect.bottom() + 1)
                    for x in range(rect.left(), rect.right() + 1)
                }
                self.assertIn("#aabbcc", ink)
        finally:
            window.view.shutdown(1000)
            window.hide()
            window.deleteLater()
            self.app.processEvents()

class IconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.old_dir = os.environ.get("DREAMSORT_ICONS_DIR")
        self.root = tempfile.mkdtemp()
        os.environ["DREAMSORT_ICONS_DIR"] = self.root
        icons.refresh_icons()

    def tearDown(self):
        if self.old_dir is None:
            os.environ.pop("DREAMSORT_ICONS_DIR", None)
        else:
            os.environ["DREAMSORT_ICONS_DIR"] = self.old_dir
        shutil.rmtree(self.root, ignore_errors=True)
        icons.refresh_icons()

    def write_icon(self, filename, text):
        path = os.path.join(self.root, filename)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_every_bundled_symbol_renders(self):
        for name in icons.SYMBOLS:
            if name == "category-folder":
                continue
            self.assertTrue(icons.bundled_icon_path(name), name)
            image = icons.pixmap(name, "#ffebcd", 1.0, size=18).toImage()
            self.assertFalse(image.isNull(), name)
            self.assertEqual((image.width(), image.height()), (18, 18), name)
            visible = 0
            for y in range(image.height()):
                for x in range(image.width()):
                    if image.pixelColor(x, y).alpha() > 0:
                        visible += 1
            self.assertGreater(visible, 0, name)

    def test_current_color_svg_override_follows_requested_colour(self):
        self.write_icon("play.svg",
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                        '<rect x="2" y="2" width="20" height="20" fill="currentColor"/>'
                        '</svg>')
        image = icons.pixmap("play", "#ff0000", 1.0, size=16).toImage()
        colour = image.pixelColor(8, 8)
        self.assertGreater(colour.red(), 220)
        self.assertLess(colour.green(), 40)
        self.assertGreater(colour.alpha(), 200)

    def test_fixed_colour_svg_override_keeps_its_own_colours(self):
        self.write_icon("play.svg",
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
                        '<rect x="2" y="2" width="20" height="20" fill="#00ff00"/>'
                        '</svg>')
        image = icons.pixmap("play", "#ff0000", 1.0, size=16).toImage()
        colour = image.pixelColor(8, 8)
        self.assertGreater(colour.green(), 220)
        self.assertLess(colour.red(), 40)

    def test_png_override_is_used(self):
        source = QPixmap(24, 24)
        source.fill(QColor("#00ff00"))
        self.assertTrue(source.save(os.path.join(self.root, "refresh.png")))
        self.assertTrue(icons.has_custom("refresh"))
        image = icons.pixmap("refresh", "#ff0000", 1.0, size=18).toImage()
        colour = image.pixelColor(9, 9)
        self.assertGreater(colour.green(), 220)
        self.assertLess(colour.red(), 40)

    def test_broken_override_falls_back_to_bundled_icon(self):
        self.write_icon("download.svg", "<svg not valid")
        image = icons.pixmap("download", "#ffebcd", 1.0, size=18).toImage()
        visible = any(image.pixelColor(x, y).alpha() > 0
                      for y in range(image.height()) for x in range(image.width()))
        self.assertTrue(visible)

    def test_icons_folder_readme_is_created_and_not_overwritten(self):
        icons.ensure_dir()
        readme = os.path.join(self.root, icons.README_FILENAME)
        self.assertTrue(os.path.isfile(readme))
        with open(readme, "r", encoding="utf-8") as handle:
            text = handle.read()
        for name in ("import-mods", "play", "category-folder"):
            self.assertIn(name, text)
        with open(readme, "w", encoding="utf-8") as handle:
            handle.write("my own notes\n")
        icons.ensure_dir()
        with open(readme, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "my own notes\n")

    def test_unknown_or_unsafe_names_render_empty(self):
        for name in ("", "../play", "NoSpace", "missing"):
            image = icons.pixmap(name, "#ffebcd", 1.0, size=18).toImage()
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0, name)

if __name__ == "__main__":
    unittest.main()
