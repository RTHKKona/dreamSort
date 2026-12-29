# details panel follows deselection

import json
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from dreamsort import i18n
from dreamsort.analyzers.recomp import RecompAnalyzer
from dreamsort.analyzers.ryujinx import RyujinxAnalyzer
from dreamsort.storage import config
from dreamsort.ui.main_window import DreamSortView


def write_file(path, data=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(data)


class DetailsDeselectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_view(self, mode):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "config.json")
        write_file(path, json.dumps({
            "remember_mode": True, "mode": mode, "logging_enabled": False,
        }))
        self.old_path = config.config_path
        config.config_path = lambda: path
        view = DreamSortView(mode)
        view.run_scan = lambda: None
        view.resize(900, 600)
        view.show()
        self.app.processEvents()
        return view

    def close_view(self, view):
        config.config_path = self.old_path
        view.shutdown(1000)
        view.hide()
        view.deleteLater()
        self.app.processEvents()

    def placeholder_text(self, view):
        widget = view.details._layout.itemAt(0).widget()
        return widget.text() if widget is not None else ""

    def make_ryujinx_view(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(root, "mods", "contents", "0100770008DD8000")
        os.makedirs(mods)
        write_file(os.path.join(mods, "ModA", "romfs", "data", "a.bin"))
        write_file(os.path.join(mods, "ModB", "romfs", "data", "b.bin"))
        analyzer = RyujinxAnalyzer()
        analyzer.set_mods_path(mods)
        analyzer.scan_and_analyze()
        view = self.make_view("ryujinx")
        view.emulator = analyzer
        view.populate_mod_list()
        self.app.processEvents()
        return view

    def test_clicking_selected_mod_again_clears_details(self):
        view = self.make_ryujinx_view()
        try:
            row = view.mod_rows["ModA"]
            QTest.mouseClick(row, Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {"ModA"})
            self.assertEqual(view.current_details_mod, "ModA")

            QTest.mouseClick(row, Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, set())
            self.assertIsNone(view.current_details_mod)
            self.assertEqual(self.placeholder_text(view),
                             i18n.t("shell.placeholder.ryujinx"))
        finally:
            self.close_view(view)

    def test_clear_selection_button_clears_details(self):
        view = self.make_ryujinx_view()
        try:
            QTest.mouseClick(view.mod_rows["ModA"], Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(view.current_details_mod, "ModA")

            QTest.mouseClick(view.selection_clear_btn, Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, set())
            self.assertIsNone(view.current_details_mod)
            self.assertEqual(self.placeholder_text(view),
                             i18n.t("shell.placeholder.ryujinx"))
        finally:
            self.close_view(view)

    def test_ctrl_click_moves_or_clears_details(self):
        view = self.make_ryujinx_view()
        try:
            row_a = view.mod_rows["ModA"]
            row_b = view.mod_rows["ModB"]
            QTest.mouseClick(row_a, Qt.LeftButton)
            self.app.processEvents()

            QTest.mouseClick(row_b, Qt.LeftButton, Qt.ControlModifier)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {"ModA", "ModB"})
            self.assertEqual(view.current_details_mod, "ModA")

            # the shown mod is deselected: details follow the other one
            QTest.mouseClick(row_a, Qt.LeftButton, Qt.ControlModifier)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {"ModB"})
            self.assertEqual(view.current_details_mod, "ModB")

            QTest.mouseClick(row_b, Qt.LeftButton, Qt.ControlModifier)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, set())
            self.assertIsNone(view.current_details_mod)
            self.assertEqual(self.placeholder_text(view),
                             i18n.t("shell.placeholder.ryujinx"))
        finally:
            self.close_view(view)

    def test_recomp_mod_and_cheat_details_clear_on_deselect(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(root, "mods")
        os.makedirs(mods)
        os.makedirs(os.path.join(root, "cheats"))
        write_file(os.path.join(mods, "ContentA", "romfs", "data", "a.bin"))
        write_file(os.path.join(mods, "ContentB", "romfs", "data", "b.bin"))
        write_file(os.path.join(root, "cheats", "SomeCheat.txt"), "cheat\n")
        analyzer = RecompAnalyzer()
        analyzer.set_root(root)
        analyzer.scan()
        view = self.make_view("recomp")
        try:
            view.recomp = analyzer
            view.populate_recomp_list()
            self.app.processEvents()

            row = view.mod_rows["ContentA"]
            QTest.mouseClick(row, Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(view.current_details_mod, "ContentA")
            QTest.mouseClick(row, Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, set())
            self.assertIsNone(view.current_details_mod)
            self.assertEqual(self.placeholder_text(view),
                             i18n.t("shell.placeholder.recomp"))

            cheat = view.file_rows["SomeCheat"]
            QTest.mouseClick(cheat, Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(view.selected_files, {"SomeCheat"})
            self.assertEqual(view.current_details_mod, "SomeCheat")
            QTest.mouseClick(cheat, Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(view.selected_files, set())
            self.assertIsNone(view.current_details_mod)
            self.assertEqual(self.placeholder_text(view),
                             i18n.t("shell.placeholder.recomp"))
        finally:
            self.close_view(view)


if __name__ == "__main__":
    unittest.main()