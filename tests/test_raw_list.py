# raw list view: flat rows mirror load_order.txt

import json
import os
import queue
import tempfile
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPointF
from PySide6.QtWidgets import QApplication

from dreamsort.analyzers.recomp import RecompAnalyzer
from dreamsort.storage import config
from dreamsort.ui.dnd import MOD_ROW_MIME
from dreamsort.ui.main_window import DreamSortView
from dreamsort.ui.mod_folder import ModFolderItem
from dreamsort.ui.mod_row import ModRow


def write_file(path, data=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(data)


def drain(messages):
    out = []
    while True:
        try:
            out.append(messages.get_nowait())
        except queue.Empty:
            return out


class RawListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _config(self, mode):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "config.json")
        write_file(path, json.dumps({
            "remember_mode": True, "mode": mode,
            "logging_enabled": False,
        }))
        old = config.config_path
        config.config_path = lambda: path
        self.addCleanup(lambda: setattr(config, "config_path", old))
        return path

    def test_recomp_raw_list_reads_file_exactly_and_is_interactive(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(root, "mods")
        os.makedirs(mods)
        for name in ("Gamma", "Alpha", "Beta", "Delta"):
            write_file(os.path.join(mods, name, "romfs", "data.bin"), "x")
        write_file(os.path.join(mods, "load_order.txt"),
                   "# dreamSort load order\n"
                   "Gamma\n"
                   "Alpha\n"
                   "# off: Delta\n"
                   "Beta\n")
        analyzer = RecompAnalyzer()
        analyzer.set_root(root)
        analyzer.scan()
        self._config("recomp")
        view = DreamSortView("recomp")
        view.run_scan = lambda: None
        view.recomp = analyzer
        view.refresh_update_badges = lambda: None
        view.resize(700, 480)
        view.show()
        self.app.processEvents()
        self.addCleanup(view.deleteLater)
        self.addCleanup(view.hide)

        self.assertFalse(view.raw_button.isHidden())
        self.assertEqual(view.raw_button.text(), "Raw List")
        self.assertTrue(view.list_button.isChecked())
        self.assertFalse(view.raw_button.isChecked())
        view.populate_recomp_list()
        self.app.processEvents()

        view.switch_view("raw")
        self.assertTrue(view.raw_button.isChecked())
        self.assertIs(view.view_stack.currentWidget(), view.raw_scroll)
        self.assertEqual(view.raw_widget.findChildren(ModFolderItem), [])
        self.assertEqual(view.raw_widget.order_ids(),
                         ["Gamma", "Alpha", "Delta", "Beta"])
        labels = [row.display_name
                  for row in view.raw_widget.row_widgets()
                  if isinstance(row, ModRow)]
        self.assertEqual(labels, ["Gamma", "Alpha", "Delta", "Beta"])
        self.assertFalse(view.raw_rows["Delta"].checkbox.isChecked())
        self.assertTrue(view.raw_rows["Gamma"].checkbox.isChecked())

        # toggling in raw list updates the main row too
        view.raw_rows["Delta"].checkbox.setChecked(True)
        self.assertTrue(view._is_mod_enabled("Delta"))
        self.assertTrue(view.mod_rows["Delta"].checkbox.isChecked())

        # dragging to the top changes the pending load order and main tree
        view._on_raw_reorder_requested("Beta", 0)
        self.assertEqual(view.raw_widget.order_ids(),
                         ["Beta", "Gamma", "Alpha", "Delta"])
        self.assertEqual(view._recomp_load_order_ids(),
                         ["Beta", "Gamma", "Alpha", "Delta"])
        self.assertEqual(view.recomp_mods_section.body.order_ids(),
                         ["Beta", "Gamma", "Alpha", "Delta"])

        messages = queue.Queue()
        analyzer.apply_changes_threaded(
            view._recomp_load_order_ids(),
            {name: True for name in analyzer.mods}, {}, {}, {}, messages)
        self.assertFalse([m for m in drain(messages)
                          if m.get("type") == "error"])
        with open(analyzer.load_order_path, encoding="utf-8") as handle:
            enabled = [line.strip() for line in handle
                       if line.strip() and not line.startswith("#")]
        self.assertEqual(enabled, ["Beta", "Gamma", "Alpha", "Delta"])

    def test_ryujinx_raw_list_has_flat_rows_and_drag_order(self):
        tmp = tempfile.mkdtemp()
        mods = os.path.join(tmp, "mods")
        for name in ("Alpha", "Beta", "Gamma", "Delta"):
            write_file(os.path.join(mods, name, "romfs", "data.bin"), "x")
        self._config("ryujinx")
        view = DreamSortView("ryujinx")
        view.run_scan = lambda: None
        view._load_numbers = lambda: {}
        view.refresh_update_badges = lambda: None
        view.emulator = SimpleNamespace(
            load_order=["Alpha", "Beta", "Gamma", "Delta"],
            special_cheats_folder_name="",
            cheat_only_mods=set(),
            mod_labels={},
            mods_path=mods,
            conflicts={},
            strip_prefix=lambda name: name,
            mods_json_path="",
            is_mod_enabled=lambda name: True,
        )
        view.resize(700, 480)
        view.show()
        self.app.processEvents()
        self.addCleanup(view.deleteLater)
        self.addCleanup(view.hide)
        view.populate_mod_list()
        view.switch_view("raw")
        self.app.processEvents()
        self.assertEqual(view.raw_widget.order_ids(),
                         ["Alpha", "Beta", "Gamma", "Delta"])
        self.assertEqual(view.raw_widget.findChildren(ModFolderItem), [])
        view._on_raw_reorder_requested("Delta", 0)
        self.assertEqual(view.raw_widget.order_ids(),
                         ["Delta", "Alpha", "Beta", "Gamma"])
        self.assertEqual(view._order_ids(), ["Delta", "Alpha", "Beta", "Gamma"])

        # downward drop before Delta should land before it, not after it
        view._on_raw_reorder_requested("Delta", 3)
        self.assertEqual(view.raw_widget.order_ids(),
                         ["Alpha", "Beta", "Gamma", "Delta"])
        entries = view.raw_widget._visible_entries()
        delta_entry = next(entry for entry in entries
                           if entry[1].mod_id == "Delta")
        mime = QMimeData()
        mime.setData(MOD_ROW_MIME, b"Beta")

        class DropEvent:
            def position(self):
                return QPointF(20, delta_entry[2] + 1)

            def mimeData(self):
                return mime

            def acceptProposedAction(self):
                pass

        view.raw_widget.dropEvent(DropEvent())
        self.app.processEvents()
        self.assertEqual(view.raw_widget.order_ids(),
                         ["Alpha", "Gamma", "Beta", "Delta"])
        self.assertEqual(view._order_ids(),
                         ["Alpha", "Gamma", "Beta", "Delta"])

    def test_raw_drag_wins_over_nested_folders_and_syncs_back(self):
        tmp = tempfile.mkdtemp()
        mods = os.path.join(tmp, "mods")
        names = [
            "Forge",
            "Guard Cancelling",
            "360\u00b0 Backroll (Post-Attack Evade Redirection)",
            "7-Star Hub Quest Replacements",
            "Switch Axe Overhaul",
            "Monster Weakness Icons",
            "Mystery",
        ]
        for name in names:
            write_file(os.path.join(mods, name, "romfs", "data.bin"), "x")
        self._config("ryujinx")
        view = DreamSortView("ryujinx")
        view.run_scan = lambda: None
        view._load_numbers = lambda: {}
        view.refresh_update_badges = lambda: None
        view.emulator = SimpleNamespace(
            load_order=list(names),
            special_cheats_folder_name="",
            cheat_only_mods=set(),
            mod_labels={},
            mods_path=mods,
            conflicts={},
            strip_prefix=lambda name: name,
            mods_json_path="",
            is_mod_enabled=lambda name: True,
        )
        view.resize(700, 480)
        view.show()
        self.app.processEvents()
        self.addCleanup(view.deleteLater)
        self.addCleanup(view.hide)
        view.populate_mod_list()
        self.app.processEvents()
        body = view.mod_section.body
        ordered = ["Mystery", "Forge", "Monster Weakness Icons",
                   "Guard Cancelling",
                   "360\u00b0 Backroll (Post-Attack Evade Redirection)",
                   "7-Star Hub Quest Replacements", "Switch Axe Overhaul"]
        self.assertEqual(body.order_ids(), ordered)
        self.assertEqual(view.raw_widget.order_ids(), ordered)

        # drop Mystery between Guard and Backroll: both are in Gameplay, so
        # the loose row joins Gameplay and the folder tree keeps raw order
        view.switch_view("raw")
        view._on_raw_reorder_requested("Mystery", 3)
        expected = ["Forge", "Monster Weakness Icons", "Guard Cancelling",
                    "Mystery",
                    "360\u00b0 Backroll (Post-Attack Evade Redirection)",
                    "7-Star Hub Quest Replacements", "Switch Axe Overhaul"]
        self.assertEqual(view.raw_widget.order_ids(), expected)
        self.assertEqual(body.order_ids(), expected)
        state = view._folder_state()
        gameplay_id = next(folder["id"] for folder in state["folders"]
                           if folder.get("preset") == "gameplay")
        self.assertEqual(state["assign"]["Mystery"], gameplay_id)

        # a main-list drag also updates the raw widget
        view.switch_view("list")
        view._on_reorder_requested("Monster Weakness Icons", 0, body)
        self.assertEqual(body.order_ids()[0], "Monster Weakness Icons")
        self.assertEqual(view.raw_widget.order_ids(), body.order_ids())

        # preset sort changes the order and raw follows it
        view._apply_preset_folders()
        self.assertEqual(view.raw_widget.order_ids(), body.order_ids())

    def test_saved_raw_order_beats_preset_reorder_on_reload(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(root, "mods")
        os.makedirs(mods)
        for name in ("Forge", "KatLib", "Guard Cancelling",
                     "Monster Weakness Icons"):
            write_file(os.path.join(mods, name, "romfs", "data.bin"), "x")
        write_file(os.path.join(mods, "load_order.txt"),
                   "# dreamSort load order\n"
                   "Forge\n"
                   "KatLib\n"
                   "Guard Cancelling\n"
                   "Monster Weakness Icons\n")
        analyzer = RecompAnalyzer()
        analyzer.set_root(root)
        analyzer.scan()
        self._config("recomp")

        def make_view():
            view = DreamSortView("recomp")
            view.run_scan = lambda: None
            view.recomp = analyzer
            view.refresh_update_badges = lambda: None
            view.resize(700, 480)
            view.show()
            self.app.processEvents()
            self.addCleanup(view.deleteLater)
            self.addCleanup(view.hide)
            view.populate_recomp_list()
            self.app.processEvents()
            return view

        first = make_view()
        first.switch_view("raw")
        first._on_raw_reorder_requested("Monster Weakness Icons", 0)
        expected = ["Monster Weakness Icons", "Forge", "KatLib",
                    "Guard Cancelling"]
        self.assertEqual(first.recomp_mods_section.body.order_ids(), expected)
        self.assertEqual(first.raw_widget.order_ids(), expected)
        write_file(analyzer.load_order_path,
                   "# dreamSort load order\n" + "\n".join(expected) + "\n")
        analyzer.scan()
        first.save_config()

        second = make_view()
        body = second.recomp_mods_section.body
        self.assertEqual(body.order_ids(), expected)
        self.assertEqual(second.raw_widget.order_ids(), expected)
        self.assertFalse(second._unapplied)


if __name__ == "__main__":
    unittest.main()