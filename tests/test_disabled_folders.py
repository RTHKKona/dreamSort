# disabled mods keep their list position and folder membership

import json
import os
import queue
import tempfile
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort import mod_folders
from dreamsort.analyzers.recomp import RecompAnalyzer
from dreamsort.storage import config
from dreamsort.ui.main_window import DreamSortView


class DisabledFolderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _make_view(self, mode, mods, folders):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "config.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({
                "logging_enabled": False,
                "mode": mode,
                "mod_folders": folders,
            }, handle)
        old = config.config_path
        config.config_path = lambda: path
        self.addCleanup(lambda: setattr(config, "config_path", old))
        view = DreamSortView(mode)
        view.run_scan = lambda: None
        view.refresh_update_badges = lambda: None
        view.resize(700, 480)
        view.show()
        self.app.processEvents()
        self.addCleanup(view.deleteLater)
        self.addCleanup(view.hide)
        return view, path

    def _folder_key(self, mode, mods):
        norm = os.path.normcase(os.path.abspath(mods)).replace("\\", "/")
        return "%s|%s" % (mode, norm)

    def test_recomp_disabled_mod_stays_in_folder_after_apply(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(root, "mods")
        for name in ("Alpha", "Beta", "Gamma"):
            os.makedirs(os.path.join(mods, name, "romfs"))
            with open(os.path.join(mods, name, "romfs", f"{name}.bin"),
                      "w", encoding="utf-8") as handle:
                handle.write(name)
        with open(os.path.join(mods, "load_order.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write("# dreamSort load order\nAlpha\nBeta\nGamma\n")
        analyzer = RecompAnalyzer()
        analyzer.set_root(root)
        analyzer.scan()
        key = self._folder_key("recomp", mods)
        folders = {
            key: {
                "folders": [{"id": "f1", "name": "Custom",
                             "parent": None, "collapsed": False}],
                "assign": {"Alpha": "f1", "Beta": "f1", "Gamma": "f1"},
            },
        }
        view, _path = self._make_view("recomp", mods, folders)
        view.recomp = analyzer
        view.populate_recomp_list()
        self.assertEqual(view.recomp_mods_section.body.order_ids(),
                         ["Alpha", "Beta", "Gamma"])

        view.mod_rows["Beta"].checkbox.setChecked(False)
        self.assertFalse(view._is_mod_enabled("Beta"))
        messages = queue.Queue()
        analyzer.apply_changes_threaded(
            view._recomp_load_order_ids(),
            {name: view._is_mod_enabled(name) for name in analyzer.mods},
            {}, {}, {}, messages)
        self.assertFalse([m for m in queue_drain(messages)
                          if m.get("type") == "error"])

        view.populate_recomp_list()
        state = view._folder_state()
        self.assertEqual(state["assign"].get("Beta"), "f1")
        self.assertEqual(view.recomp_mods_section.body.order_ids(),
                         ["Alpha", "Beta", "Gamma"])

        # raw list also keeps the disabled line slot
        view.switch_view("raw")
        self.assertEqual(view.raw_widget.order_ids(),
                         ["Alpha", "Beta", "Gamma"])

    def test_emulator_disabled_mod_stays_in_folder(self):
        root = tempfile.mkdtemp()
        mods = os.path.join(root, "mods")
        for name in ("Alpha", "Beta", "Gamma"):
            os.makedirs(os.path.join(mods, name, "romfs"))
        key = self._folder_key("ryujinx", mods)
        folders = {
            key: {
                "folders": [{"id": "f1", "name": "Custom",
                             "parent": None, "collapsed": False}],
                "assign": {"Alpha": "f1", "Beta": "f1", "Gamma": "f1"},
            },
        }
        view, _path = self._make_view("ryujinx", mods, folders)
        states = {"Alpha": True, "~Beta": False, "Gamma": True}
        view.emulator = SimpleNamespace(
            load_order=["Alpha", "Gamma", "~Beta"],
            special_cheats_folder_name="",
            cheat_only_mods=set(),
            mod_labels={},
            mods_path=mods,
            conflicts={},
            strip_prefix=lambda name: (name[1:] if name.startswith("~")
                                       else name),
            mods_json_path="",
            is_mod_enabled=lambda name: states.get(name, True),
        )
        view.populate_mod_list()
        state = view._folder_state()
        self.assertEqual(state["assign"].get("~Beta"), "f1")
        ids = view.mod_section.body.order_ids()
        rows = mod_folders.flatten(state, ids)
        beta = next(row for row in rows if row.get("mod_id") == "~Beta")
        self.assertEqual(beta["depth"], 1)


def queue_drain(messages):
    items = []
    while True:
        try:
            items.append(messages.get_nowait())
        except queue.Empty:
            return items


if __name__ == "__main__":
    unittest.main()