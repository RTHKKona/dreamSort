# filtered reorder mapping and mod row drag handles

import json
import os
import tempfile
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from dreamsort import mod_folders
from dreamsort.storage import config
from dreamsort.ui import reorder
from dreamsort.ui import theme
from dreamsort.ui.main_window import DreamSortView
from dreamsort.ui.mod_list import ModListWidget
from dreamsort.ui.mod_row import ModRow, drag_ghost_pixmap


class ReorderProjectionTests(unittest.TestCase):
    def test_reorder_projection_cases(self):
        full = ["A", "B", "C", "D"]
        self.assertEqual(
            reorder.project_subset_move(full, full, "A", 2),
            ["B", "A", "C", "D"])
        self.assertEqual(
            reorder.project_subset_move(full, full, "B", 0),
            ["B", "A", "C", "D"])
        self.assertEqual(
            reorder.project_subset_move(full, full, "D", 0),
            ["D", "A", "B", "C"])
        self.assertEqual(
            reorder.project_subset_move(full, full, "A", 4),
            ["B", "C", "D", "A"])

        full = ["A", "X", "B", "Y", "C"]
        visible = ["A", "B", "C"]
        # inserting before C lands just before C, after the hidden Y
        self.assertEqual(
            reorder.project_subset_move(full, visible, "A", 2),
            ["X", "B", "Y", "A", "C"])
        self.assertEqual(
            reorder.project_subset_move(full, visible, "C", 0),
            ["C", "A", "X", "B", "Y"])

        state = mod_folders.new_state()
        fid = mod_folders.create_folder(state, "Group", None, ["B"])
        full = ["A", "B", "C"]
        visible = ["A", "B", "C"]
        anchor, after = reorder.target_for_move(visible, "C", 0)
        moved = mod_folders.move_mod(
            state, full, "C", state["assign"].get(anchor),
            anchor_id=anchor, anchor_after=after)
        self.assertEqual(moved, ["C", "A", "B"])
        self.assertEqual(state["assign"].get("C"), None)
        # moving C just before its own old slot drops after B and adopts B's folder
        anchor, after = reorder.target_for_move(visible, "C", 2)
        moved = mod_folders.move_mod(
            state, full, "C", state["assign"].get(anchor),
            anchor_id=anchor, anchor_after=after)
        self.assertEqual(moved, ["A", "B", "C"])
        self.assertEqual(state["assign"].get("C"), fid)


class ReorderWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_list(self, ids):
        widget = ModListWidget()
        for item in ids:
            row = ModRow(item, item, checkbox=True, draggable=True)
            widget.add_row(row)
        return widget

    def test_mod_row_name_elides_then_restores_full_text(self):
        name = "A very long mod name " * 6
        row = ModRow("long", name, checkbox=True, draggable=True)
        row.resize(240, max(30, row.sizeHint().height()))
        row.show()
        self.app.processEvents()
        label = row.name_label
        self.assertEqual(label.fullText(), name)
        self.assertTrue(label.text().endswith("\u2026"))
        self.assertEqual(label.toolTip(), name)
        row.resize(4000, row.height())
        self.app.processEvents()
        self.assertEqual(label.text(), name)
        self.assertEqual(label.toolTip(), "")
        row.deleteLater()

    def test_drag_starts_after_threshold_and_uses_compact_ghost(self):
        pinned = ModRow("b", "B", checkbox=True, draggable=False)
        self.assertIsNone(pinned.handle)
        pinned.deleteLater()
        row = ModRow("a", "Alpha", checkbox=True, draggable=True)
        self.assertIsNotNone(row.handle)
        row.resize(320, max(30, row.sizeHint().height()))
        row.show()
        self.app.processEvents()
        calls = []
        row._start_drag = lambda: calls.append(1)
        press_pos = row.handle.geometry().center()
        press = QMouseEvent(
            QEvent.MouseButtonPress, QPointF(press_pos),
            QPointF(row.mapToGlobal(press_pos)), Qt.LeftButton,
            Qt.LeftButton, Qt.NoModifier)
        row.mousePressEvent(press)
        self.assertEqual(calls, [])
        self.assertIsNotNone(row._drag_origin)
        move_pos = press_pos - QPoint(30, 0)
        move = QMouseEvent(
            QEvent.MouseMove, QPointF(move_pos),
            QPointF(row.mapToGlobal(move_pos)), Qt.NoButton,
            Qt.LeftButton, Qt.NoModifier)
        row.mouseMoveEvent(move)
        self.assertEqual(calls, [1])
        self.assertIsNone(row._drag_origin)

        pixmap = drag_ghost_pixmap(
            "A very long mod name " * 8, row.name_label.font(),
            max_width=180, device_pixel_ratio=1.0)
        self.assertFalse(pixmap.isNull())
        self.assertLessEqual(pixmap.width(), 182)
        self.assertGreater(pixmap.height(), 0)
        image = pixmap.toImage()
        self.assertGreater(image.pixelColor(
            max(1, image.width() // 2), image.height() // 2).alpha(), 0)

        row._set_dragging(True)
        self.assertEqual(row.property("dragging"), "true")
        row._set_dragging(False)
        self.assertEqual(row.property("dragging"), "false")
        self.assertIn("QFrame#dropIndicator",
                      theme.build_qss(theme.tokens(), False))

        idle = ModRow("b", "Beta", checkbox=True, draggable=True)
        idle.resize(320, max(30, idle.sizeHint().height()))
        idle.show()
        self.app.processEvents()
        idle_calls = []
        idle._start_drag = lambda: idle_calls.append(1)
        pos = idle.handle.geometry().center()
        idle.mousePressEvent(QMouseEvent(
            QEvent.MouseButtonPress, QPointF(pos),
            QPointF(idle.mapToGlobal(pos)), Qt.LeftButton,
            Qt.LeftButton, Qt.NoModifier))
        idle.mouseReleaseEvent(QMouseEvent(
            QEvent.MouseButtonRelease, QPointF(pos),
            QPointF(idle.mapToGlobal(pos)), Qt.LeftButton,
            Qt.NoButton, Qt.NoModifier))
        self.assertIsNone(idle._drag_origin)
        idle.mouseMoveEvent(QMouseEvent(
            QEvent.MouseMove, QPointF(pos - QPoint(30, 0)),
            QPointF(idle.mapToGlobal(pos - QPoint(30, 0))), Qt.NoButton,
            Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(idle_calls, [])
        row.deleteLater()
        idle.deleteLater()

    def test_visible_reorder_updates_both_sections(self):
        root = self.make_list(["A", "B", "C", "D"])
        romfs = self.make_list(["A", "C", "D"])
        fake = SimpleNamespace(
            mode="recomp", mod_rows={}, mod_folders={},
            recomp_mods_section=SimpleNamespace(body=root),
            recomp_romfs_section=SimpleNamespace(body=romfs))
        fake._reorder_container = lambda: root
        fake._recomp_order_ids = lambda: root.order_ids()
        fake._folder_state = lambda: mod_folders.new_state()
        fake._after_order_change = lambda _msg=None: (
            DreamSortView._sync_recomp_romfs_order(fake))
        fake._apply_recomp_visible_move = lambda mod, idx, cont: (
            DreamSortView._apply_recomp_visible_move(fake, mod, idx, cont))
        DreamSortView._apply_recomp_visible_move(fake, "D", 0, romfs)
        self.assertEqual(root.order_ids(), ["D", "A", "B", "C"])
        self.assertEqual(romfs.order_ids(), ["D", "A", "C"])
        DreamSortView._move_recomp_visible(fake, "D", "down", romfs)
        # hidden B stays before C; visible order is A, D, C
        self.assertEqual(root.order_ids(), ["A", "B", "D", "C"])
        self.assertEqual(romfs.order_ids(), ["A", "D", "C"])
        root.deleteLater()
        romfs.deleteLater()

    def test_rescan_keeps_romfs_section_and_scroll(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "config.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"logging_enabled": False}, handle)
        old_path = config.config_path
        config.config_path = lambda: path
        view = DreamSortView("recomp")
        view.run_scan = lambda: None
        try:
            ordered = [("Mod%02d" % i, {"enabled": True,
                                       "has_romfs": i % 2 == 0})
                       for i in range(30)]
            view.recomp = SimpleNamespace(
                get_ordered_mods=lambda: ordered,
                plugins=[], patches=[], cheats={}, modules={},
                engine_modules_path="", mods_path=tmp)
            view._recomp_recolor_all = lambda: None
            view._renumber_mod_rows = lambda: None
            view.resize(700, 480)
            view.show()
            self.app.processEvents()
            view.populate_recomp_list()
            self.app.processEvents()

            romfs = view.recomp_romfs_section
            self.assertTrue(romfs.collapsed)
            romfs.toggle()
            self.app.processEvents()
            bar = view.list_scroll.verticalScrollBar()
            self.assertGreater(bar.maximum(), 0)
            bar.setValue(min(romfs.y(), bar.maximum()))
            self.app.processEvents()
            saved = bar.value()
            self.assertGreater(saved, 0)

            view.populate_recomp_list()
            self.app.processEvents()
            self.assertFalse(view.recomp_romfs_section.collapsed)
            self.assertGreater(view.list_scroll.verticalScrollBar().value(), 0)
            self.assertEqual(view.list_scroll.verticalScrollBar().value(), saved)

            # section collapse state also survives when it is the user's view
            view.recomp_mods_section.toggle()
            self.app.processEvents()
            view.populate_recomp_list()
            self.app.processEvents()
            self.assertTrue(view.recomp_mods_section.collapsed)
            self.assertFalse(view.recomp_romfs_section.collapsed)
        finally:
            config.config_path = old_path
            view.shutdown(1000)
            view.hide()
            view.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()