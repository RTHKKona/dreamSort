# JSON locale runtime and catalog checks

import json
import pathlib
import unittest

from dreamsort import i18n
from dreamsort.i18n import locales
from dreamsort.i18n.plurals import plural_category, required_categories
from dreamsort.storage import config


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


if __name__ == "__main__":
    unittest.main()