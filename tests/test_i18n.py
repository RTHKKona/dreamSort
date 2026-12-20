# JSON locale runtime and catalog checks

import json
import pathlib
import unittest

from dreamsort import i18n
from dreamsort.i18n import locales
from dreamsort.i18n.plurals import plural_category, required_categories
from dreamsort.storage import config


class LocaleResolutionTests(unittest.TestCase):
    def test_normalize_locale(self):
        self.assertEqual(locales.normalize_locale("zh_CN"), "zh-Hans")
        self.assertEqual(locales.normalize_locale("zh-SG"), "zh-Hans")
        self.assertEqual(locales.normalize_locale("zh_TW"), "zh-Hant")
        self.assertEqual(locales.normalize_locale("zh-HK"), "zh-Hant")
        self.assertEqual(locales.normalize_locale("zh-Hant"), "zh-Hant")
        self.assertEqual(locales.normalize_locale("fr-CA"), "fr")
        self.assertEqual(locales.normalize_locale("de_DE"), "de")
        self.assertEqual(locales.normalize_locale("ko"), "ko")
        self.assertEqual(locales.normalize_locale("ja"), "")
        self.assertEqual(locales.normalize_locale(""), "")

    def test_resolve_preference(self):
        self.assertEqual(locales.resolve_preference("es", ["de-DE"]), "es")
        self.assertEqual(locales.resolve_preference("auto", ["zh-HK"]), "zh-Hant")
        self.assertEqual(locales.resolve_preference("auto", ["zh-SG"]), "zh-Hans")
        self.assertEqual(locales.resolve_preference("auto", ["de-AT"]), "de")
        self.assertEqual(locales.resolve_preference("auto", ["ja-JP"]), "en")
        self.assertEqual(locales.resolve_preference("bad", ["fr"]), "fr")

    def test_plural_rules(self):
        self.assertEqual(plural_category("en", 0), "other")
        self.assertEqual(plural_category("en", 1), "one")
        self.assertEqual(plural_category("fr", 0), "one")
        self.assertEqual(plural_category("fr", 1), "one")
        self.assertEqual(plural_category("fr", 2), "other")
        self.assertEqual(plural_category("de", 1), "one")
        self.assertEqual(plural_category("zh-Hans", 1), "other")
        self.assertEqual(plural_category("ko", 2), "other")
        self.assertEqual(required_categories("zh-Hant"), ("other",))
        self.assertEqual(required_categories("es"), ("one", "other"))

    def test_language_preference_config(self):
        self.assertEqual(config.language_preference({}), "auto")
        self.assertEqual(config.language_preference({"language": "fr"}), "fr")
        self.assertEqual(config.language_preference({"language": "  "}), "auto")

    def test_qt_locale_mapping(self):
        self.assertEqual(i18n.qt_locale_name("zh-Hans"), "zh_CN")
        self.assertEqual(i18n.qt_locale_name("zh-Hant"), "zh_TW")
        self.assertEqual(i18n.qt_locale_name("de"), "de")


class CatalogRuntimeTests(unittest.TestCase):
    def setUp(self):
        i18n.clear_cache()

    def tearDown(self):
        i18n.clear_cache()

    def test_all_enabled_catalogs_are_complete(self):
        source = json.loads(
            (pathlib.Path(i18n.locales_dir()) / "en.json").read_text(
                encoding="utf-8"))
        source_keys = set(source["strings"])
        for info in i18n.SUPPORTED_LOCALES:
            self.assertTrue(info.enabled)
            data = json.loads(
                (pathlib.Path(i18n.locales_dir()) / (info.code + ".json"))
                .read_text(encoding="utf-8"))
            self.assertEqual(data["meta"]["locale"], info.code)
            self.assertEqual(data["meta"]["name"], info.name)
            self.assertEqual(set(data["strings"]), source_keys)
            for key, value in data["strings"].items():
                self.assertTrue(value, "%s: empty %s" % (info.code, key))

    def test_initialize_and_translate(self):
        self.assertEqual(i18n.initialize("fr"), "fr")
        self.assertIn("Gestionnaire de mods", i18n.t(
            "app.window_title", version="7.6.0"))
        self.assertEqual(i18n.initialize("auto", override="zh-Hant"), "zh-Hant")
        self.assertEqual(i18n.t("overlay.repeated", count=3), "出現 3 次")

    def test_plural_and_fallback(self):
        i18n.set_locale("de")
        self.assertIn("2 Probleme", i18n.t("overlay.title", count=2))
        self.assertIn("1 Problem", i18n.t("overlay.title", count=1))
        i18n.set_locale("zh-Hans")
        self.assertEqual(i18n.t("exit.20.title"), "在移植版自身代码中崩溃")
        self.assertEqual(i18n.t("no.such.key"), "no.such.key")

    def test_missing_translation_falls_back_to_english(self):
        i18n.set_locale("es")
        catalog = i18n._catalogs["es"]
        original = catalog.strings.pop("app.startup_failed")
        try:
            self.assertEqual(i18n.t("app.startup_failed"),
                             "dreamSort could not start.")
        finally:
            catalog.strings["app.startup_failed"] = original

    def test_catalog_check_script(self):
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


if __name__ == "__main__":
    unittest.main()