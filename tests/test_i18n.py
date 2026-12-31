# locale runtime, catalogs, and localized shell tests

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import pathlib
import tempfile
import unittest

from PySide6.QtWidgets import QApplication, QLabel

from dreamsort import i18n
from dreamsort.analyzers.recomp import RecompAnalyzer
from dreamsort.i18n import locales
from dreamsort.i18n.plurals import plural_category, required_categories
from dreamsort.storage import config
from dreamsort.ui.main_window import DreamSortView
from dreamsort.ui.sections import CollapsibleSection

class LocaleResolutionTests(unittest.TestCase):
    def test_locale_helpers(self):
        self.assertEqual(locales.normalize_locale("zh_CN"), "zh-Hans")
        self.assertEqual(locales.normalize_locale("zh-SG"), "zh-Hans")
        self.assertEqual(locales.normalize_locale("zh_TW"), "zh-Hant")
        self.assertEqual(locales.normalize_locale("zh-HK"), "zh-Hant")
        self.assertEqual(locales.normalize_locale("zh-Hant"), "zh-Hant")
        self.assertEqual(locales.normalize_locale("fr-CA"), "fr")
        self.assertEqual(locales.normalize_locale("de_DE"), "de")
        self.assertEqual(locales.normalize_locale("ko"), "ko")
        self.assertEqual(locales.normalize_locale("ja"), "ja")
        self.assertEqual(locales.normalize_locale("ja-JP"), "ja")
        self.assertEqual(locales.normalize_locale("pt-BR"), "pt-BR")
        self.assertEqual(locales.normalize_locale("pt_BR"), "pt-BR")
        self.assertEqual(locales.normalize_locale("pt"), "pt-BR")
        self.assertEqual(locales.normalize_locale("pt-PT"), "pt-BR")
        self.assertEqual(locales.normalize_locale(""), "")

        self.assertEqual(locales.resolve_preference("es", ["de-DE"]), "es")
        self.assertEqual(locales.resolve_preference("auto", ["zh-HK"]),
                         "zh-Hant")
        self.assertEqual(locales.resolve_preference("auto", ["zh-SG"]),
                         "zh-Hans")
        self.assertEqual(locales.resolve_preference("auto", ["de-AT"]), "de")
        self.assertEqual(locales.resolve_preference("auto", ["ja-JP"]), "ja")
        self.assertEqual(locales.resolve_preference("auto", ["pt-BR"]),
                         "pt-BR")
        self.assertEqual(locales.resolve_preference("bad", ["fr"]), "fr")

        self.assertEqual(plural_category("en", 0), "other")
        self.assertEqual(plural_category("en", 1), "one")
        self.assertEqual(plural_category("fr", 0), "one")
        self.assertEqual(plural_category("fr", 1), "one")
        self.assertEqual(plural_category("fr", 2), "other")
        self.assertEqual(plural_category("de", 1), "one")
        self.assertEqual(plural_category("pt-BR", 0), "one")
        self.assertEqual(plural_category("pt-BR", 1), "one")
        self.assertEqual(plural_category("pt-BR", 2), "other")
        self.assertEqual(plural_category("zh-Hans", 1), "other")
        self.assertEqual(plural_category("ko", 2), "other")
        self.assertEqual(plural_category("ja", 2), "other")
        self.assertEqual(required_categories("zh-Hant"), ("other",))
        self.assertEqual(required_categories("ja"), ("other",))
        self.assertEqual(required_categories("es"), ("one", "other"))
        self.assertEqual(required_categories("pt-BR"), ("one", "other"))

        self.assertEqual(config.language_preference({}), "auto")
        self.assertEqual(config.language_preference({"language": "fr"}), "fr")
        self.assertEqual(config.language_preference({"language": "  "}),
                         "auto")

        self.assertEqual(i18n.qt_locale_name("zh-Hans"), "zh_CN")
        self.assertEqual(i18n.qt_locale_name("zh-Hant"), "zh_TW")
        self.assertEqual(i18n.qt_locale_name("de"), "de")
        self.assertEqual(i18n.qt_locale_name("pt-BR"), "pt_BR")
        self.assertEqual(i18n.qt_locale_name("ja"), "ja_JP")


class CatalogRuntimeTests(unittest.TestCase):
    def setUp(self):
        i18n.clear_cache()

    def tearDown(self):
        i18n.clear_cache()

    def test_all_enabled_catalogs_are_complete_and_check_script_passes(self):
        from dreamsort.errors import ERROR_FALLBACK_KEY, ErrorCode
        source = json.loads(
            (pathlib.Path(i18n.locales_dir()) / "en.json").read_text(
                encoding="utf-8"))
        source_keys = set(source["strings"])
        source_errors = set(source["errors"])
        self.assertEqual(source_errors,
                         {code.name for code in ErrorCode} | {ERROR_FALLBACK_KEY})
        for info in i18n.SUPPORTED_LOCALES:
            self.assertTrue(info.enabled)
            data = json.loads(
                (pathlib.Path(i18n.locales_dir()) / (info.code + ".json"))
                .read_text(encoding="utf-8"))
            self.assertEqual(data["meta"]["locale"], info.code)
            self.assertEqual(data["meta"]["name"], info.name)
            self.assertEqual(data["meta"]["version"], i18n.CATALOG_VERSION)
            self.assertEqual(set(data["strings"]), source_keys)
            for key, value in data["strings"].items():
                self.assertTrue(value, "%s: empty %s" % (info.code, key))
                if isinstance(value, dict):
                    self.assertEqual(set(value), set(required_categories(info.code)),
                                     (info.code, key))
            self.assertEqual(set(data["errors"]), source_errors)
            for name, value in data["errors"].items():
                self.assertTrue(value, "%s: empty error %s" % (info.code, name))

        import importlib.util
        root = pathlib.Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location(
            "locale_check", root / "scripts" / "locales.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        import io
        stream = io.StringIO()
        self.assertTrue(module.check(strict=True, stream=stream))
        self.assertIn("0 error(s), 0 warning(s)", stream.getvalue())

    def test_initialize_translate_plural_and_fallback(self):
        self.assertEqual(i18n.initialize("fr"), "fr")
        self.assertIn("Gestionnaire de mods", i18n.t(
            "app.window_title", version="7.6.0"))
        self.assertEqual(i18n.initialize("auto", override="zh-Hant"), "zh-Hant")
        self.assertEqual(i18n.t("overlay.repeated", count=3), "出現 3 次")

        i18n.set_locale("de")
        self.assertIn("2 Probleme", i18n.t("overlay.title", count=2))
        self.assertIn("1 Problem", i18n.t("overlay.title", count=1))
        i18n.set_locale("zh-Hans")
        self.assertEqual(i18n.t("exit.20.title"), "在移植版自身代码中崩溃")
        self.assertEqual(i18n.t("no.such.key"), "no.such.key")
        i18n.set_locale("pt-BR")
        self.assertIn("Gerenciador de Mods",
                      i18n.t("app.window_title", version="7.6.0"))
        self.assertIn("2 problemas", i18n.t("overlay.title", count=2))
        self.assertEqual(i18n.t("locale.name.ja"), "日本語")
        i18n.set_locale("ja")
        self.assertEqual(i18n.t("overlay.repeated", count=3), "3 回発生")
        self.assertEqual(i18n.t("locale.name.pt-BR"), "Português (Brasil)")

    def test_missing_translation_falls_back_to_english(self):
        i18n.set_locale("es")
        catalog = i18n._catalogs["es"]
        original = catalog.strings.pop("app.startup_failed")
        try:
            self.assertEqual(i18n.t("app.startup_failed"),
                             "dreamSort could not start.")
        finally:
            catalog.strings["app.startup_failed"] = original


class ErrorCatalogTests(unittest.TestCase):
    def setUp(self):
        i18n.clear_cache()

    def tearDown(self):
        i18n.clear_cache()
        i18n.set_locale("en")

    def test_error_catalog_follows_locale_and_keeps_code_prefix(self):
        from dreamsort.errors import DreamSortError, ErrorCode, default_message
        i18n.set_locale("en")
        self.assertEqual(default_message(ErrorCode.ARCHIVE_PASSWORD),
                         "The archive is password protected")
        i18n.set_locale("zh-Hans")
        self.assertEqual(
            str(DreamSortError(ErrorCode.ARCHIVE_PASSWORD, context="x.zip")),
            "[E22] 该压缩包受密码保护: x.zip")
        i18n.set_locale("ja")
        self.assertIn("パスワード", default_message(ErrorCode.ARCHIVE_PASSWORD))
        i18n.set_locale("pt-BR")
        self.assertIn("senha", default_message(ErrorCode.ARCHIVE_PASSWORD))
        self.assertEqual(i18n.error_text("UNCATALOGUED"), "Erro não catalogado")
        self.assertIsNone(i18n.error_text("NO_SUCH_ERROR"))

    def test_missing_error_translation_falls_back_to_english(self):
        from dreamsort.errors import ErrorCode, default_message
        i18n.set_locale("fr")
        catalog = i18n._catalogs["fr"]
        original = catalog.errors.pop("ARCHIVE_PASSWORD")
        try:
            self.assertEqual(default_message(ErrorCode.ARCHIVE_PASSWORD),
                             "The archive is password protected")
        finally:
            catalog.errors["ARCHIVE_PASSWORD"] = original

    def test_english_error_catalog_matches_error_specs(self):
        from dreamsort import errors as E
        i18n.set_locale("en")
        for code in E.ErrorCode:
            self.assertEqual(i18n.error_text(code.name), E._SPECS[code][0])
        self.assertEqual(i18n.error_text("UNCATALOGUED"), E._FALLBACK_SPEC[0])

    def test_config_notices_render_in_active_locale(self):
        from dreamsort.ui import dialogs
        i18n.set_locale("ja")
        text = dialogs._config_notice_text(("restored", "config.json.bad"))
        self.assertIn("バックアップ", text)
        self.assertIn("config.json.bad", text)
        self.assertEqual(dialogs._config_notice_text("plain notice"),
                         "plain notice")


# keys whose translation must differ from English in every other locale
TRANSLATED_SWEEP = [
    "tree.column.item", "tree.you",
    "menu.move_to_folder", "menu.new_folder", "menu.rename",
    "menu.open_mod_folder", "menu.move_up", "menu.move_down",
    "menu.delete_mod", "profile.menu.save", "profile.menu.load",
    "profile.menu.delete", "profile.menu.mod_sets",
    "profile.status.grouping", "details.copy_path", "details.show_more",
    "details.show_less", "dialog.folder.use_this",
    "dialog.import.heading", "dialog.import.tip",
    "dialog.cheat.import_title", "dialog.updates.always_replace",
    "dialog.updates.check_now", "dialog.updates.unignore",
    "dialog.risk.title", "dialog.risk.body", "dialog.risk.confirm",
    "dialog.risk.install_anyway", "dialog.trimmed.title",
    "dialog.trimmed.body", "dialog.forge_recomp.title",
    "dialog.forge_recomp.head", "dialog.forge_recomp.body",
    "dialog.rules.title", "dialog.rules.body",
    "dialog.rules.run_anyway", "dialog.pack.body", "dialog.pack.mute",
    "dl.loading", "dl.image.open_failed", "dl.gb.search",
    "dl.gb.kind.tools", "dl.gb.category.all", "dl.gb.sort.updated",
    "dl.gb.select_images", "dl.gb.status.searching", "dl.gb.prompt.install",
    "dl.gb.no_mods", "dl.gb.available",
    "dl.options.heading", "dl.page.status", "dl.desc.expand",
    "dl.desc.minimise", "dl.gh.add_repo", "dl.gh.notes",
    "dl.gh.no_releases", "dl.layout.cards2", "dl.title.demo",
    "dl.queue.add", "dl.queue.start", "dl.queue.clear",
    "dl.state.waiting", "dl.state.queued",
    "dl.state.downloading", "dl.state.error",
    "structure.recomp.missing", "structure.recomp.selected_mods",
    "structure.recomp.selected_cheats", "structure.recomp.selected_disabled",
    "structure.recomp.not_recomp", "structure.ryujinx.title_id",
    "structure.ryujinx.selected_contents", "structure.ryujinx.selected_mods",
    "structure.ryujinx.not_ryujinx", "structure.eden.title_id",
    "structure.eden.selected_load", "structure.eden.selected_root",
    "structure.eden.not_eden", "structure.invalid.recomp",
    "structure.invalid.mods", "structure.try",
    "structure.ryujinx.mods_json_skipped",
    "structure.ryujinx.mods_json_warning", "structure.eden.no_folder",
    "structure.eden.write_failed", "structure.eden.ini_mismatch",
    "structure.eden.enabled_set",
]


def write_file(path, data=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(data)


class ShellCatalogTests(unittest.TestCase):

    def test_english_source_text_is_unchanged(self):
        en = i18n.catalog_strings("en")
        self.assertEqual(en["shell.section.mods"], "Mods ({count})")
        self.assertEqual(en["shell.section.engine_modules"],
                         "Engine Modules ({count})")
        self.assertEqual(en["shell.profile.none"], "(no profile)")
        self.assertEqual(en["shell.placeholder.select"],
                         "Select a mod to see its details.")
        self.assertEqual(
            en["status.loaded.recomp"],
            "Loaded {mods} mods, {cheats} cheats, {plugins} plugins, "
            "{patches} patches, {modules} engine modules.")
        self.assertEqual(en["shell.updates_badge"],
                         {"one": "{count} update", "other": "{count} updates"})

    def test_templates_format_cleanly_in_every_locale(self):
        samples = (
            ("shell.section.mods", {"count": 2}),
            ("shell.updates_badge", {"count": 1}),
            ("shell.updates_badge", {"count": 3}),
            ("shell.check_updates.linked", {"count": 0}),
            ("status.loaded.recomp", {"mods": 5, "cheats": 0, "plugins": 5,
                                      "patches": 0, "modules": 2}),
            ("status.loaded.eden", {"mods": 2, "conflicts": 1, "cheats_on": 3,
                                    "cheats_total": 4, "variant": "V2"}),
            ("status.scan_failed", {"error": "boom"}),
        )
        previous = i18n.current_locale()
        try:
            for info in i18n.SUPPORTED_LOCALES:
                i18n.set_locale(info.code)
                for key, params in samples:
                    text = i18n.t(key, **params)
                    self.assertTrue(text, (info.code, key))
                    self.assertNotIn("{", text, (info.code, key, text))
                    self.assertNotEqual(text, key, (info.code, key))
        finally:
            i18n.set_locale(previous)

    def test_non_english_locales_do_not_fall_back_to_english(self):
        en = i18n.catalog_strings("en")
        for info in i18n.SUPPORTED_LOCALES:
            if info.code == "en":
                continue
            strings = i18n.catalog_strings(info.code)
            for key in ("shell.profile.none", "shell.placeholder.select",
                        "status.loaded.recomp", "shell.section.engine_modules"):
                self.assertNotEqual(strings[key], en[key], (info.code, key))
            for key in TRANSLATED_SWEEP:
                self.assertNotEqual(strings[key], en[key], (info.code, key))



class ShellLocaleWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.previous_locale = i18n.current_locale()
        i18n.set_locale("ko")
        self.root = tempfile.mkdtemp()
        mods = os.path.join(self.root, "mods")
        write_file(os.path.join(mods, "ContentA", "romfs", "data", "a.bin"))
        write_file(os.path.join(mods, "ContentB", "romfs", "data", "b.bin"))
        write_file(os.path.join(mods, "ContentB", "exefs", "b.pchtxt"), "p")
        write_file(os.path.join(
            mods, "PluginAlpha", "romfs", "nativeNX", "plugins", "alpha.nro"))
        os.makedirs(os.path.join(self.root, "cheats"))
        write_file(os.path.join(self.root, "cheats", "one.txt"),
                   "[One]\n00000000 00000000\n")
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
        self.view.resize(900, 560)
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
        i18n.set_locale(self.previous_locale)

    def test_recomp_sections_and_status_message_follow_locale(self):
        ko = i18n.catalog_strings("ko")
        titles = [widget.title_text for widget in self.view.list_widget._items
                  if isinstance(widget, CollapsibleSection)]
        all_mods = self.analyzer.get_ordered_mods()
        romfs_mods = [(name, data) for name, data in all_mods
                      if data.get("has_romfs")]
        self.assertEqual(titles, [
            ko["shell.section.mods"].format(count=len(all_mods)),
            ko["shell.section.romfs_mods"].format(count=len(romfs_mods)),
            ko["shell.section.forge_plugins"].format(
                count=len(self.analyzer.plugins)),
            ko["shell.section.exefs_patches"].format(
                count=len(self.analyzer.patches)),
            ko["shell.section.cheats"].format(
                count=len(self.analyzer.cheats)),
            ko["shell.section.engine_modules"].format(
                count=len(self.analyzer.modules)),
        ])
        self.assertIn("\ubaa8\ub4dc (", titles[0])
        self.assertNotIn("Mods (", titles[0])
        empty_labels = [label.text() for label in
                        self.view.list_widget.findChildren(QLabel)]
        self.assertIn(ko["shell.empty.engine_modules_folder"], empty_labels)
        self.assertNotIn("(none: no engine_modules/ folder in this install)",
                         empty_labels)

        self.view.save_config = lambda: None
        self.view._maybe_check_updates = lambda: None
        self.view._check_pack = lambda: None
        self.view._refresh_structure_sign = lambda: None
        self.view._apply_manifest_load_order = lambda: False
        self.view._on_recomp_scanned(True)
        self.app.processEvents()
        expected = ko["status.loaded.recomp"].format(
            mods=len(self.analyzer.mods),
            cheats=len(self.analyzer.cheats),
            plugins=len(self.analyzer.plugins),
            patches=len(self.analyzer.patches),
            modules=len(self.analyzer.modules))
        self.assertEqual(self.view.status_label.text(), expected)
        self.assertNotIn("Loaded", self.view.status_label.text())

    def test_updates_button_profile_combo_and_placeholder_follow_locale(self):
        ko = i18n.catalog_strings("ko")
        self.view._refresh_updates_btn()
        self.assertEqual(self.view.updates_btn.text(),
                         ko["shell.check_updates"])
        self.assertEqual(
            self.view.updates_btn.toolTip(),
            ko["shell.check_updates.linked"]["other"].format(count=0))
        self.view._refresh_profile_menu()
        self.assertEqual(self.view.profile_combo.itemText(0),
                         ko["shell.profile.none"])
        self.view.details.placeholder()
        labels = [label.text() for label in
                  self.view.details._body.findChildren(QLabel)]
        self.assertIn(ko["shell.placeholder.select"], labels)

    def test_emulator_status_templates_follow_locale(self):
        ko = i18n.catalog_strings("ko")
        self.assertEqual(
            i18n.t("status.loaded.mods_ok", mods=3),
            ko["status.loaded.mods_ok"].format(mods=3))
        self.assertEqual(
            i18n.t("status.loaded.mods_conflicts", mods=3, conflicts=1),
            ko["status.loaded.mods_conflicts"].format(mods=3, conflicts=1))

    def test_tree_header_and_row_menu_follow_locale(self):
        ko = i18n.catalog_strings("ko")
        header = self.view.tree.headerItem()
        self.assertEqual(header.text(0), ko["tree.column.item"])
        self.assertEqual(header.text(1), ko["tree.column.status"])
        from PySide6.QtWidgets import QMenu
        menu = QMenu()
        self.view._build_row_context_menu(menu, "ContentA")
        labels = [action.text() for action in menu.actions()
                  if not action.isSeparator()]
        self.assertIn(ko["menu.open_mod_folder"], labels)
        self.assertIn(ko["menu.link_gb"], labels)
        self.assertIn(ko["menu.new_folder"], labels)
        self.assertNotIn("Open Mod Folder", labels)

    def test_dialogs_follow_locale(self):
        from types import SimpleNamespace
        from dreamsort.ui import dialogs
        ko = i18n.catalog_strings("ko")

        import_dialog = dialogs.ImportModsDialog()
        self.assertEqual(import_dialog.windowTitle(), ko["shell.import"])

        risk = dialogs.ScriptRiskDialog([{"name": "evil.bat",
                                         "risks": ["runs shell code"]}])
        self.assertEqual(risk.windowTitle(), ko["dialog.risk.title"])
        self.assertEqual(risk.install_btn.text(),
                         ko["dialog.risk.install_anyway"])
        self.assertEqual(risk.cancel_btn.text(), ko["dialog.common.cancel"])
        self.assertEqual(risk.confirm_box.text(), ko["dialog.risk.confirm"])
        self.assertEqual(risk.head.text(),
                         ko["dialog.risk.head"]["other"].format(count=1))

        violation = SimpleNamespace(mod="ContentA", message="needs X",
                                    kind="requirement")
        rules = dialogs.RuleGateDialog([violation])
        self.assertEqual(rules.windowTitle(), ko["dialog.rules.title"])
        self.assertEqual(rules.run_btn.text(), ko["dialog.rules.run_anyway"])

        finding = {"name": "Known Pack", "signals": ["name match"],
                   "note": "", "where": "mods"}
        pack = dialogs.PackWarningDialog([finding], install=True,
                                         action="Launch")
        expected = ko["dialog.pack.anyway"].format(
            action=ko["dialog.pack.action.launch"])
        self.assertEqual(pack.install_btn.text(), expected)
        self.assertEqual(pack.windowTitle(), ko["dialog.pack.title"])

        trimmed = dialogs.TrimmedArcDialog([{"where": "mods/a.arc",
                                             "entries": 3,
                                             "partial_of": "a.arc"}])
        self.assertEqual(trimmed.windowTitle(), ko["dialog.trimmed.title"])
        self.assertEqual(trimmed.install_btn.text(),
                         ko["dialog.risk.install_anyway"])

        forge = dialogs.ForgeOnRecompDialog(["forge-v2.0.0.zip"])
        self.assertEqual(forge.windowTitle(),
                         ko["dialog.forge_recomp.title"])
        self.assertEqual(forge.head.text(), ko["dialog.forge_recomp.head"])
        self.assertEqual(forge.body.text(), ko["dialog.forge_recomp.body"])
        self.assertEqual(forge.install_btn.text(),
                         ko["dialog.risk.install_anyway"])

        en = i18n.catalog_strings("en")
        for key in ("profile.menu.save", "profile.menu.export",
                    "profile.menu.import", "profile.menu.mod_sets",
                    "profile.menu.downloads"):
            self.assertNotEqual(ko[key], en[key], key)


class DownloaderLocaleWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.previous_locale = i18n.current_locale()
        i18n.set_locale("ko")

    def tearDown(self):
        i18n.set_locale(self.previous_locale)

    def test_downloader_dialog_follows_locale(self):
        from dreamsort.gamebanana.demo import demo_client
        from dreamsort.ui import download_center
        ko = i18n.catalog_strings("ko")
        dialog = download_center.DownloadCenterDialog(
            None, demo_client(), "",
            prefs={"layout": "cards3", "desc_minimised": False,
                   "gb_kind": "mods", "gh_source": ""},
            save_prefs=lambda _prefs: None)
        dialog.gh_pane.start = lambda: None
        try:
            self.assertEqual(dialog.windowTitle(), ko["dl.title.demo"])
            gb = dialog.gb_pane
            gh = dialog.gh_pane
            self.assertEqual(gb.kind_buttons["mods"].text(),
                             ko["dl.gb.kind.mods"])
            self.assertEqual(gb.kind_buttons["tools"].text(),
                             ko["dl.gb.kind.tools"])
            self.assertEqual(gb.search_edit.placeholderText(),
                             ko["dl.gb.search.demo_mods"])
            self.assertEqual(gb.search_action.toolTip(), ko["dl.gb.search"])
            self.assertEqual(gb.category.itemText(0),
                             ko["dl.gb.category.all"])
            self.assertEqual(gb.category.itemData(0), "")
            self.assertEqual(gb.sort.itemText(0), ko["dl.gb.sort.updated"])
            self.assertEqual(gb.sort.itemData(0), "updated")
            self.assertEqual(gb.blur_nsfw.text(), ko["dl.gb.blur"])
            self.assertEqual(gb.previous_btn.text(), ko["dl.page.previous"])
            self.assertEqual(gb.next_btn.text(), ko["dl.page.next"])
            self.assertEqual(gb.page_label.text(), ko["dl.page.status"].format(
                current=1, total=1))
            self.assertEqual(dialog.queue_btn.text(), ko["dl.queue.add"])
            self.assertEqual(dialog.download_btn.text(), ko["dl.queue.start"])
            self.assertEqual(
                dialog.layout_buttons["list"].toolTip(),
                ko["dl.layout.list"])
            self.assertEqual(gh.add_btn.text(), ko["dl.gh.add_repo"])
            self.assertEqual(gh.pre_releases.text(), ko["dl.gh.prereleases"])
            self.assertEqual(gh._notes_caption.text(), ko["dl.gh.notes"])
            dialog._layout_selected(0)
            self.assertEqual(gh.results.horizontalHeaderItem(0).text(),
                             ko["dl.gh.col.release"])
            self.assertEqual(gb.results.horizontalHeaderItem(0).text(),
                             ko["dl.gb.col.preview"])
            self.assertEqual(gb.results.horizontalHeaderItem(1).text(),
                             ko["dl.gb.col.mod"])
        finally:
            dialog.dispose()
            self.app.processEvents()

    def test_queue_panel_follows_locale(self):
        from PySide6.QtCore import QObject, Signal
        from dreamsort.ui.download_panel import (
            DownloadQueuePanel, DownloadsDialog, state_text,
        )
        from dreamsort.ui import download_panel
        ko = i18n.catalog_strings("ko")

        class _Service(QObject):
            queue_changed = Signal()

            def entries(self):
                return [{"id": 1, "label": "a.zip", "status": "waiting",
                         "total": 10, "received": 2}]

            def active_count(self):
                return 1

            def waiting_count(self):
                return 1

            def start_waiting(self):
                pass

            def clear_finished(self):
                pass

            def remove_download(self, _entry_id):
                pass

            def cancel_download(self, _entry_id):
                pass

        self.assertFalse(hasattr(download_panel, "STATE_TEXT"))
        service = _Service()
        panel = DownloadQueuePanel(service)
        dialog = DownloadsDialog(service)
        try:
            self.assertEqual(panel.title.text(),
                             ko["dl.queue.title.active"].format(count=1))
            self.assertEqual(panel.start_btn.text(),
                             ko["dl.queue.start_count"].format(count=1))
            self.assertEqual(panel.clear_btn.text(), ko["dl.queue.clear"])
            self.assertEqual(panel._rows[1][1][1].text(),
                             ko["dl.state.waiting"])
            self.assertEqual(state_text("installed"),
                             ko["dl.state.installed"])
            self.assertEqual(state_text("custom"), "custom")
            self.assertEqual(dialog.windowTitle(),
                             ko["dl.queue.window_title"])
        finally:
            panel.deleteLater()
            dialog.deleteLater()
            self.app.processEvents()


class StructureLocaleTests(unittest.TestCase):
    def test_structure_messages_follow_locale(self):
        from dreamsort.analyzers.eden import EdenAnalyzer
        from dreamsort.analyzers.recomp import RecompAnalyzer
        from dreamsort.analyzers.ryujinx import RyujinxAnalyzer
        ko = i18n.catalog_strings("ko")
        previous = i18n.current_locale()
        i18n.set_locale("ko")
        try:
            ok, message, suggested = RecompAnalyzer().structure_status(
                os.path.join(tempfile.gettempdir(), "does-not-exist-xyz"))
            self.assertFalse(ok)
            self.assertEqual(message, ko["structure.recomp.missing"])
            self.assertIsNone(suggested)

            ok, message, suggested = RyujinxAnalyzer().structure_status(
                os.path.join(tempfile.gettempdir(), "mods"))
            self.assertFalse(ok)
            self.assertEqual(message, ko["structure.ryujinx.selected_mods"].format(
                title_id=RyujinxAnalyzer.TITLE_ID))
            self.assertIn(RyujinxAnalyzer.TITLE_ID, suggested)

            ok, message, suggested = EdenAnalyzer().structure_status(
                os.path.join(tempfile.gettempdir(), "load"))
            self.assertFalse(ok)
            self.assertEqual(message, ko["structure.eden.selected_load"].format(
                title_id=EdenAnalyzer.TITLE_ID))
            self.assertEqual(suggested, os.path.join(
                os.path.join(tempfile.gettempdir(), "load"),
                EdenAnalyzer.TITLE_ID))

            self.assertEqual(
                i18n.t("structure.invalid.recomp", message=message),
                ko["structure.invalid.recomp"].format(message=message))
            self.assertEqual(
                i18n.t("structure.try", path="Z:\\x"),
                ko["structure.try"].format(path="Z:\\x"))

            from dreamsort.analyzers import eden_config
            ok, message = eden_config.set_enabled("", "0100770008DD8000", True)
            self.assertFalse(ok)
            self.assertEqual(message, ko["structure.eden.no_folder"])
        finally:
            i18n.set_locale(previous)

if __name__ == "__main__":
    unittest.main()
