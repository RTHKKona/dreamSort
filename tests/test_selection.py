# details deselection and keyboard navigation tests

import json
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from dreamsort import i18n
from dreamsort.analyzers.eden import EdenAnalyzer
from dreamsort.analyzers.recomp import RecompAnalyzer
from dreamsort.analyzers.ryujinx import RyujinxAnalyzer
from dreamsort.storage import config
from dreamsort.ui.main_window import DreamSortView
from dreamsort.ui.mod_row import FileRow, ModRow


def write_file(path, data=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(data)


class _ViewCase(unittest.TestCase):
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
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    @staticmethod
    def row_key(row):
        return row.key if isinstance(row, FileRow) else row.mod_id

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


class DetailsDeselectTests(_ViewCase):
    def placeholder_text(self, view):
        widget = view.details._layout.itemAt(0).widget()
        return widget.text() if widget is not None else ""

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

class KeyboardNavTests(_ViewCase):
    def test_recomp_rows_step_with_arrow_keys(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(root, "mods")
        os.makedirs(mods)
        os.makedirs(os.path.join(root, "cheats"))
        write_file(os.path.join(mods, "ContentA", "romfs", "data", "a.bin"))
        write_file(os.path.join(mods, "ContentB", "romfs", "data", "b.bin"))
        write_file(os.path.join(mods, "ContentC", "romfs", "data", "c.bin"))
        write_file(os.path.join(
            mods, "ContentA", "romfs", "nativeNX", "plugins", "alpha.nro"))
        write_file(os.path.join(
            mods, "PluginAlpha", "romfs", "nativeNX", "plugins", "alpha.nro"))
        write_file(os.path.join(mods, "PatchMod", "exefs", "p.pchtxt"), "p")
        write_file(os.path.join(root, "cheats", "SomeCheat.txt"), "cheat\n")
        analyzer = RecompAnalyzer()
        analyzer.set_root(root)
        analyzer.scan()

        view = self.make_view("recomp")
        try:
            view.recomp = analyzer
            view.populate_recomp_list()
            self.app.processEvents()

            rows = view._nav_rows()
            self.assertTrue(rows)
            self.assertTrue(all(isinstance(r, (ModRow, FileRow))
                                for r in rows))
            # the collapsed romFS duplicate view is not part of the walk
            self.assertTrue(view.recomp_romfs_section.collapsed)
            romfs_rows = view.recomp_romfs_section.body.row_widgets()
            self.assertTrue(romfs_rows)
            visible_ids = {id(row) for row in rows}
            for row in romfs_rows:
                self.assertNotIn(id(row), visible_ids)
            self.assertTrue(any(isinstance(r, ModRow) for r in rows))
            self.assertTrue(any(isinstance(r, FileRow) for r in rows))

            # a short window forces the list to scroll
            view.resize(900, 260)
            self.app.processEvents()
            bar = view.list_scroll.verticalScrollBar()
            self.assertGreater(bar.maximum(), 0)

            first = rows[0]
            self.assertIsInstance(first, ModRow)
            QTest.mouseClick(first, Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {first.mod_id})
            self.assertIs(view.focusWidget(), view.list_scroll)

            # down steps through the visible rows in order and moves details
            for index in range(1, len(rows)):
                QTest.keyClick(view.list_scroll, Qt.Key_Down)
                self.app.processEvents()
                target = rows[index]
                self.assertEqual(view.current_details_mod,
                                 self.row_key(target))
                if isinstance(target, FileRow):
                    self.assertEqual(view.selected_files, {target.key})
                    self.assertFalse(view.selected_mods)
                    self.assertTrue(target.property("selected"))
                else:
                    self.assertEqual(view.selected_mods, {target.mod_id})
                    self.assertFalse(view.selected_files)
                    self.assertTrue(target.property("selected"))
                    for other in rows[:index]:
                        if (isinstance(other, ModRow)
                                and other.mod_id != target.mod_id):
                            self.assertFalse(other.property("selected"))
                # the stepped-to row stays inside the viewport
                vp = view.list_scroll.viewport()
                pos = target.mapTo(vp, QPoint(0, 0))
                self.assertGreaterEqual(pos.y(), 0)
                self.assertLessEqual(pos.y() + target.height(), vp.height())

            # the last row clamps
            last = rows[-1]
            QTest.keyClick(view.list_scroll, Qt.Key_Down)
            self.app.processEvents()
            self.assertEqual(view.current_details_mod, self.row_key(last))

            # up walks back, and the first row clamps
            QTest.keyClick(view.list_scroll, Qt.Key_Up)
            self.app.processEvents()
            self.assertEqual(view.current_details_mod,
                             self.row_key(rows[-2]))
            for _ in range(len(rows) + 3):
                QTest.keyClick(view.list_scroll, Qt.Key_Up)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {first.mod_id})
            self.assertEqual(view.current_details_mod, first.mod_id)
            self.assertIs(view.focusWidget(), view.list_scroll)

            # a collapsed section is skipped over
            plugin_section = view.list_widget._items[2]
            plugin_section.toggle()
            self.app.processEvents()
            collapsed = view._nav_rows()
            hidden = {id(row) for row in plugin_section.body.items()
                      if isinstance(row, FileRow)}
            self.assertTrue(hidden)
            self.assertTrue(any(id(row) in hidden
                                for row in view.plugin_rows.values()))
            self.assertEqual([id(row) for row in collapsed],
                             [id(row) for row in rows
                              if id(row) not in hidden])
            split = min(i for i, row in enumerate(rows)
                        if id(row) in hidden)
            before = next(row for row in reversed(collapsed)
                          if id(row) in {id(r) for r in rows[:split]})
            after = collapsed[[id(r) for r in collapsed].index(id(before)) + 1]
            view._on_row_activated(before.mod_id)
            self.app.processEvents()
            QTest.keyClick(view.list_scroll, Qt.Key_Down)
            self.app.processEvents()
            self.assertEqual(view.current_details_mod, self.row_key(after))
        finally:
            self.close_view(view)

    def test_ryujinx_mod_rows_step_with_arrow_keys(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(root, "mods", "contents", "0100770008DD8000")
        os.makedirs(mods)
        write_file(os.path.join(mods, "ModA", "romfs", "data", "a.bin"))
        write_file(os.path.join(mods, "ModB", "romfs", "data", "b.bin"))
        write_file(os.path.join(mods, "ModC", "romfs", "data", "c.bin"))
        analyzer = RyujinxAnalyzer()
        analyzer.set_mods_path(mods)
        analyzer.scan_and_analyze()

        view = self.make_view("ryujinx")
        try:
            view.emulator = analyzer
            view.populate_mod_list()
            self.app.processEvents()
            rows = view._nav_rows()
            self.assertEqual([row.mod_id for row in rows],
                             ["ModA", "ModB", "ModC"])

            QTest.mouseClick(rows[0], Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {"ModA"})
            self.assertIs(view.focusWidget(), view.list_scroll)

            QTest.keyClick(view.list_scroll, Qt.Key_Down)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {"ModB"})
            self.assertEqual(view.current_details_mod, "ModB")
            self.assertTrue(rows[1].property("selected"))
            self.assertFalse(rows[0].property("selected"))

            QTest.keyClick(view.list_scroll, Qt.Key_Down)
            QTest.keyClick(view.list_scroll, Qt.Key_Down)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {"ModC"})

            QTest.keyClick(view.list_scroll, Qt.Key_Up)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {"ModB"})
            self.assertEqual(view.current_details_mod, "ModB")
        finally:
            self.close_view(view)

    def test_eden_mod_and_cheat_rows_step_with_arrow_keys(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(
            root, "eden", "load", "0100770008DD8000")
        os.makedirs(mods)
        write_file(os.path.join(mods, "ModA", "romfs", "data", "a.bin"))
        write_file(os.path.join(mods, "ModB", "romfs", "data", "b.bin"))
        write_file(os.path.join(
            mods, "CheatOne", "cheats", "abc.txt"),
            "[Infinite HP]\n04000000 00000000\n")
        analyzer = EdenAnalyzer()
        analyzer.set_mods_path(mods)
        analyzer.scan_and_analyze()

        view = self.make_view("eden")
        try:
            view.emulator = analyzer
            view.populate_mod_list()
            self.app.processEvents()
            rows = view._nav_rows()
            self.assertEqual(len(rows), 3)
            self.assertIsInstance(rows[0], ModRow)
            self.assertIsInstance(rows[1], ModRow)
            self.assertIsInstance(rows[2], FileRow)
            cheat_row = rows[2]
            self.assertIs(cheat_row, view.eden_cheat_rows["CheatOne"])

            QTest.mouseClick(rows[0], Qt.LeftButton)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {"ModA"})

            QTest.keyClick(view.list_scroll, Qt.Key_Down)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {"ModB"})

            QTest.keyClick(view.list_scroll, Qt.Key_Down)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, set())
            self.assertEqual(view.selected_files, {"CheatOne"})
            self.assertTrue(cheat_row.property("selected"))
            self.assertFalse(rows[1].property("selected"))
            self.assertIsNone(view.current_details_mod)

            QTest.keyClick(view.list_scroll, Qt.Key_Up)
            self.app.processEvents()
            self.assertEqual(view.selected_mods, {"ModB"})
            self.assertEqual(view.selected_files, set())
            self.assertFalse(cheat_row.property("selected"))
            self.assertEqual(view.current_details_mod, "ModB")
        finally:
            self.close_view(view)

class TrimContextMenuTests(_ViewCase):
    def test_trim_action_passes_mod_folder_to_arcbarber(self):
        view = self.make_ryujinx_view()
        try:
            folder = os.path.join(view.emulator.mods_path, "ModA")
            menu = QMenu(view)
            view._build_row_context_menu(menu, "ModA")
            action = next(a for a in menu.actions()
                          if a.text() == i18n.t("menu.trim"))
            calls = []

            class FakeDialog:
                def __init__(self, parent=None, game_root="", mode="trim",
                             sources=None):
                    calls.append((mode, list(sources or [])))

                def exec(self):
                    return 0

                def deleteLater(self):
                    pass

            with patch("dreamsort.ui.view.scanning.ArcBarberDialog",
                       FakeDialog):
                action.trigger()
            self.assertEqual(calls, [("trim", [folder])])
        finally:
            self.close_view(view)

    def test_trim_dialog_starts_in_trim_mode_with_sources(self):
        from dreamsort.ui.arcbarber_dialog import ArcBarberDialog
        view = self.make_ryujinx_view()
        try:
            folder = os.path.join(view.emulator.mods_path, "ModA")
            dialog = ArcBarberDialog(view, game_root="", mode="trim",
                                     sources=[folder])
            try:
                self.assertEqual(dialog._current_mode, "trim")
                self.assertEqual(
                    dialog._forms["trim"].values()["mods"], [folder])
            finally:
                dialog.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                self.app.processEvents()
        finally:
            self.close_view(view)

    def test_trim_hidden_for_multi_selection(self):
        view = self.make_ryujinx_view()
        try:
            view.selected_mods = {"ModA", "ModB"}
            menu = QMenu(view)
            view._build_row_context_menu(menu, "ModA")
            texts = [action.text() for action in menu.actions()]
            self.assertNotIn(i18n.t("menu.trim"), texts)
        finally:
            self.close_view(view)

if __name__ == "__main__":
    unittest.main()
