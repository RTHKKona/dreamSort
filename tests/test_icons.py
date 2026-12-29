# bundled icon set and user override resolution

import os
import shutil
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication

from dreamsort.ui import icons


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