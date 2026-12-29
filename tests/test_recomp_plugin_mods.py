# recomp plugin-only mods: user order, with manifest rules still on top

import json
import os
import queue
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu

from dreamsort import mod_folders
from dreamsort.analyzers.recomp import RecompAnalyzer
from dreamsort.storage import config
from dreamsort.ui.main_window import DreamSortView


def write_file(path, data=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(data)


def make_root():
    root = tempfile.mkdtemp()
    os.makedirs(os.path.join(root, "mods"))
    os.makedirs(os.path.join(root, "cheats"))
    return root


def drain(messages):
    out = []
    while True:
        try:
            out.append(messages.get_nowait())
        except queue.Empty:
            return out


class RecompPluginOrderingAnalyzerTests(unittest.TestCase):
    def test_scan_classifies_and_apply_writes_tail(self):
        root = make_root()
        mods = os.path.join(root, "mods")
        write_file(os.path.join(mods, "Content", "romfs", "data", "foo.bin"))
        write_file(os.path.join(mods, "Bundled", "romfs", "data", "foo.bin"))
        write_file(os.path.join(
            mods, "Bundled", "romfs", "nativeNX", "plugins", "bundle.nro"))
        write_file(os.path.join(
            mods, "PluginOnly", "romfs", "nativeNX", "plugins", "only.nro"))
        write_file(os.path.join(
            mods, "PatchMod", "exefs", "patch.pchtxt"), "patch")
        write_file(os.path.join(
            mods, "PatchMod", "romfs", "nativeNX", "plugins", "patch.nro"))
        write_file(os.path.join(
            mods, "DisabledPlugin", "romfs", "nativeNX", "plugins",
            "disabled", "off.nro"))
        write_file(os.path.join(
            mods, "FontPlugin", "romfs", "nativeNX", "forge", "fonts",
            "font.ttf"))
        write_file(os.path.join(
            mods, "FontPlugin", "romfs", "nativeNX", "plugins", "font.nro"))
        analyzer = RecompAnalyzer()
        analyzer.set_root(root)
        analyzer.scan()
        expected = {
            "Content": (True, False),
            "Bundled": (True, False),
            "PluginOnly": (False, True),
            "PatchMod": (True, False),
            "DisabledPlugin": (False, True),
            "FontPlugin": (True, False),
        }
        for name, (orderable, plugin_only) in expected.items():
            data = analyzer.mods[name]
            self.assertEqual(data["orderable"], orderable, name)
            self.assertEqual(data["plugin_only"], plugin_only, name)
        plugin_mods = {entry["mod"]: entry["filename"]
                       for entry in analyzer.plugins}
        self.assertEqual(plugin_mods["Bundled"], "bundle.nro")
        self.assertEqual(plugin_mods["PatchMod"], "patch.nro")
        self.assertEqual(plugin_mods["FontPlugin"], "font.nro")

        root = make_root()
        mods = os.path.join(root, "mods")
        write_file(os.path.join(mods, "B", "romfs", "data", "b.bin"))
        # same-named plugin bundled in content and standalone plugin tail
        write_file(os.path.join(
            mods, "B", "romfs", "nativeNX", "plugins", "shared.nro"))
        write_file(os.path.join(mods, "A", "romfs", "data", "a.bin"))
        write_file(os.path.join(
            mods, "aa_plugin", "romfs", "nativeNX", "plugins", "shared.nro"))
        write_file(os.path.join(
            mods, "zz_plugin", "romfs", "nativeNX", "plugins", "zz.nro"))
        analyzer = RecompAnalyzer()
        analyzer.set_root(root)
        analyzer.scan()
        messages = queue.Queue()
        analyzer.apply_changes_threaded(
            ["B", "A"],
            {"A": True, "B": True, "aa_plugin": True, "zz_plugin": False},
            {}, {}, {}, messages)
        self.assertFalse([m for m in drain(messages)
                          if m.get("type") == "error"])
        lines = []
        with open(analyzer.load_order_path, encoding="utf-8") as handle:
            lines = [line.strip() for line in handle if line.strip()]
        enabled = [line for line in lines if not line.startswith("#")]
        self.assertEqual(enabled, ["B", "A", "aa_plugin"])
        self.assertIn("# off: zz_plugin", lines)
        analyzer.scan()
        self.assertTrue(analyzer.mods["aa_plugin"]["enabled"])
        self.assertFalse(analyzer.mods["zz_plugin"]["enabled"])

        # toggling plugin-only state keeps content order and moves tail state
        analyzer.apply_changes_threaded(
            ["B", "A"],
            {"A": True, "B": True, "aa_plugin": False, "zz_plugin": True},
            {}, {}, {}, queue.Queue())
        with open(analyzer.load_order_path, encoding="utf-8") as handle:
            lines = [line.strip() for line in handle if line.strip()]
        enabled = [line for line in lines if not line.startswith("#")]
        self.assertEqual(enabled, ["B", "A", "zz_plugin"])
        self.assertIn("# off: aa_plugin", lines)


class RecompPluginOrderingViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = make_root()
        mods = os.path.join(self.root, "mods")
        write_file(os.path.join(mods, "ContentA", "romfs", "data", "a.bin"))
        write_file(os.path.join(mods, "ContentB", "romfs", "data", "b.bin"))
        write_file(os.path.join(
            mods, "Bundled", "romfs", "data", "bundle.bin"))
        write_file(os.path.join(
            mods, "Bundled", "romfs", "nativeNX", "plugins", "bundle.nro"))
        write_file(os.path.join(
            mods, "PluginAlpha", "romfs", "nativeNX", "plugins", "alpha.nro"))
        write_file(os.path.join(
            mods, "PluginZeta", "romfs", "nativeNX", "plugins", "zeta.nro"))
        write_file(os.path.join(mods, "PatchMod", "exefs", "p.pchtxt"), "p")
        write_file(os.path.join(
            mods, "ContentA", "manifest.json"),
            json.dumps({
                "manifest_version": 3,
                "id": "tester/content-a",
                "version": "1.0.0",
                "name": "Content A",
                "requires": {"tester/plugin-alpha": "*"},
                "load_after": ["tester/plugin-alpha"],
            }))
        write_file(os.path.join(
            mods, "PluginAlpha", "manifest.json"),
            json.dumps({
                "manifest_version": 3,
                "id": "tester/plugin-alpha",
                "version": "1.0.0",
                "name": "Plugin Alpha",
            }))
        self.analyzer = RecompAnalyzer()
        self.analyzer.set_root(self.root)
        self.analyzer.scan()

        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "config.json")
        write_file(path, json.dumps({
            "remember_mode": True, "mode": "recomp",
            "logging_enabled": False,
        }))
        self.old_path = config.config_path
        config.config_path = lambda: path
        self.view = DreamSortView("recomp")
        self.view.run_scan = lambda: None
        self.view.recomp = self.analyzer
        self.view.resize(700, 480)
        self.view.show()
        self.app.processEvents()
        self.view.populate_recomp_list()
        self.app.processEvents()

    def tearDown(self):
        config.config_path = self.old_path
        self.view.shutdown(1000)
        self.view.hide()
        self.view.deleteLater()
        self.app.processEvents()

    def test_unified_list_structure_context_rules_and_toggle(self):
        order_section = self.view.recomp_mods_section
        body = order_section.body
        unified = ["Bundled", "ContentA", "ContentB", "PatchMod",
                   "PluginAlpha", "PluginZeta"]
        self.assertEqual(body.order_ids(), unified)
        self.assertEqual(self.view._recomp_order_ids(), unified)
        self.assertEqual(self.view._recomp_load_order_ids(), unified)
        self.assertEqual(
            self.view.recomp_romfs_section.body.order_ids(),
            ["Bundled", "ContentA", "ContentB"])
        for mod_id, number in (("PluginAlpha", 5), ("PluginZeta", 6)):
            row = self.view.mod_rows[mod_id]
            self.assertTrue(row.draggable)
            self.assertEqual(row.variant, "plugin")
            self.assertEqual(row._index, number)
            self.assertEqual(row.chip_labels[0].text(), "forge")
        numbers = self.view._load_numbers()
        self.assertEqual(numbers["PluginAlpha"], 5)
        self.assertEqual(numbers["PluginZeta"], 6)
        self.assertEqual(numbers["ContentA"], 2)

        menu = QMenu()
        self.view._build_row_context_menu(menu, "PluginAlpha")
        actions = [action.text() for action in menu.actions()]
        self.assertIn("Move up", actions)
        self.assertIn("Move down", actions)
        self.assertIn("Move to top", actions)
        self.assertIn("Move to bottom", actions)
        self.assertIn("New folder\u2026", actions)
        self.assertIn("Open mod folder", actions)

        menu = QMenu()
        self.view._build_row_context_menu(menu, "ContentA")
        actions = [action.text() for action in menu.actions()]
        self.assertIn("Move up", actions)
        self.assertIn("New folder\u2026", actions)

        installed, enabled, _rules, _aliases, _folders = (
            self.view._rules_snapshot())
        self.assertIn("tester/plugin-alpha", installed)
        self.assertIn("tester/plugin-alpha", enabled)
        before = self.view._rule_violations()
        self.assertEqual(
            [(v.kind, v.severity, v.mod) for v in before],
            [("ORDER_VIOLATION", "warning", "tester/content-a")])
        self.assertTrue(self.view._apply_manifest_load_order())
        self.assertEqual(
            body.order_ids(),
            ["Bundled", "ContentB", "PatchMod", "PluginAlpha", "ContentA",
             "PluginZeta"])
        self.assertEqual(self.view._recomp_load_order_ids(), body.order_ids())
        self.assertEqual(self.view._rule_violations(), [])

        adjusted = body.order_ids()
        self.view.mod_rows["PluginAlpha"].checkbox.setChecked(False)
        self.app.processEvents()
        self.assertEqual(body.order_ids(), adjusted)
        self.assertFalse(self.view._is_mod_enabled("PluginAlpha"))

    def test_plugin_drag_reorder_feeds_load_order(self):
        body = self.view.recomp_mods_section.body
        self.view._on_reorder_requested("PluginAlpha", 1, body)
        self.assertEqual(
            body.order_ids(),
            ["Bundled", "PluginAlpha", "ContentA", "ContentB", "PatchMod",
             "PluginZeta"])
        self.assertEqual(self.view._recomp_load_order_ids(), body.order_ids())
        self.assertEqual(self.view._rule_violations(), [])

        # moving a plugin after its dependent leaves a rule warning
        self.view._move_recomp_visible("PluginAlpha", "bottom", body)
        self.assertEqual(
            body.order_ids(),
            ["Bundled", "ContentA", "ContentB", "PatchMod", "PluginZeta",
             "PluginAlpha"])
        self.assertEqual(self.view._recomp_load_order_ids(), body.order_ids())
        warnings = self.view._rule_violations()
        self.assertEqual(
            [(v.kind, v.severity, v.mod) for v in warnings],
            [("ORDER_VIOLATION", "warning", "tester/content-a")])

        # manifest rules sort the unified list back into a valid order
        self.assertTrue(self.view._apply_manifest_load_order())
        self.assertEqual(
            body.order_ids(),
            ["Bundled", "ContentB", "PatchMod", "PluginZeta", "PluginAlpha",
             "ContentA"])
        self.assertEqual(self.view._rule_violations(), [])

    def test_folder_assignments_and_layout_profile(self):
        key = self.view._folder_key()
        state = mod_folders.new_state()
        fid = mod_folders.create_folder(
            state, "Group", None, ["ContentA", "PluginAlpha"])
        self.view.mod_folders[key] = state
        kept = self.view._folder_state()
        self.assertEqual(kept["assign"].get("ContentA"), fid)
        self.assertEqual(kept["assign"].get("PluginAlpha"), fid)
        self.assertEqual(len(kept["folders"]), 1)

        self.view.profiles["p"] = {
            "ContentB": True, "ContentA": True,
            "PluginAlpha": False, "PluginZeta": True,
        }
        self.view.load_profile("p", refresh_combo=False)
        self.assertEqual(
            self.view.recomp_mods_section.body.order_ids()[:2],
            ["ContentB", "ContentA"])
        self.assertFalse(self.view._is_mod_enabled("PluginAlpha"))
        self.assertTrue(self.view._is_mod_enabled("PluginZeta"))
        self.assertEqual(self.view._layout_snapshot()["PluginAlpha"], False)
        self.assertEqual(self.view._layout_snapshot()["PluginZeta"], True)


class RecompPluginRuleOrderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_kat_plugin_only_mods_order_by_manifest_and_apply(self):
        root = make_root()
        mods = os.path.join(root, "mods")
        # buggy raw tail order from older builds
        write_file(os.path.join(mods, "load_order.txt"),
                   "KatSmithy\nBetterBox\nKatEquipmentBox\n00_KatLib\n")
        katlib = {
            "manifest_version": 1, "id": "katt404/katlib",
            "version": "1.1.0", "name": "KatLib", "requires": {},
            "load": {"after": [], "before": []},
        }
        smithy = {
            "manifest_version": 1, "id": "katt404/katsmithy",
            "version": "1.6.1", "name": "KatSmithy",
            "requires": {"katt404/katlib": ">=1.1.0"},
            "load": {"after": ["katt404/katlib"], "before": []},
        }
        box = {
            "manifest_version": 1, "id": "katt404/katequipmentbox",
            "version": "1.0.47", "name": "KatEquipmentBox",
            "requires": {"katt404/katlib": ">=1.1"},
            "load": {"after": ["katt404/katlib"], "before": []},
        }
        for folder, manifest, plugin in (
                ("00_KatLib", katlib, "katlib.nro"),
                ("KatSmithy", smithy, "katsmithy.nro"),
                ("KatEquipmentBox", box, "katequipmentbox.nro")):
            write_file(os.path.join(mods, folder, "manifest.json"),
                       json.dumps(manifest))
            write_file(os.path.join(
                mods, folder, "romfs", "nativeNX", "plugins", plugin))
        # fonts/strings make KatSmithy an orderable content mod
        write_file(os.path.join(
            mods, "KatSmithy", "romfs", "nativeNX", "KatSmithy",
            "strings_eng.tsv"), "")
        write_file(os.path.join(
            mods, "BetterBox", "romfs", "nativeNX", "plugins",
            "betterbox.nro"))
        analyzer = RecompAnalyzer()
        analyzer.set_root(root)
        analyzer.scan()
        self.assertEqual(
            sorted(k for k, v in analyzer.mods.items()
                   if v.get("orderable", True)), ["KatSmithy"])
        self.assertEqual(
            sorted(k for k, v in analyzer.mods.items()
                   if not v.get("orderable", True)),
            ["BetterBox", "KatEquipmentBox", "KatLib"])
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "config.json")
        write_file(path, json.dumps({
            "remember_mode": True, "mode": "recomp",
            "logging_enabled": False,
        }))
        old_path = config.config_path
        config.config_path = lambda: path
        view = DreamSortView("recomp")
        view.run_scan = lambda: None
        view.recomp = analyzer
        view.resize(700, 480)
        view.show()
        self.app.processEvents()
        try:
            view.populate_recomp_list()
            self.app.processEvents()
            body = view.recomp_mods_section.body
            raw_rows = ["KatSmithy", "BetterBox", "KatEquipmentBox", "KatLib"]
            # existing load_order.txt is preserved; manifest rules move KatLib
            self.assertEqual(body.order_ids(), raw_rows)
            self.assertEqual(view._recomp_load_order_ids(), raw_rows)
            self.assertTrue(view._apply_manifest_load_order())
            unified_order = [
                "BetterBox", "KatLib", "KatSmithy", "KatEquipmentBox"]
            self.assertEqual(body.order_ids(), unified_order)
            self.assertEqual(view._recomp_load_order_ids(), unified_order)
            self.assertEqual(view._rule_violations(), [])
            # scan rebuild preserves the adjusted order
            for index, clean in enumerate(view._recomp_load_order_ids()):
                analyzer.mods[clean]["order"] = index
            view.populate_recomp_list()
            self.assertEqual(
                view.recomp_mods_section.body.order_ids(), unified_order)
            messages = queue.Queue()
            analyzer.apply_changes_threaded(
                view._recomp_load_order_ids(),
                {name: True for name in analyzer.mods}, {}, {}, {}, messages)
            self.assertFalse([m for m in drain(messages)
                              if m.get("type") == "error"])
            with open(analyzer.load_order_path, encoding="utf-8") as handle:
                enabled = [line.strip() for line in handle
                           if line.strip() and not line.startswith("#")]
            self.assertEqual(
                enabled,
                ["BetterBox", "00_KatLib", "KatSmithy",
                 "KatEquipmentBox"])
            analyzer.scan()
            for clean in ("BetterBox", "KatLib", "KatSmithy",
                          "KatEquipmentBox"):
                self.assertTrue(analyzer.mods[clean]["enabled"])
        finally:
            config.config_path = old_path
            view.shutdown(1000)
            view.hide()
            view.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()