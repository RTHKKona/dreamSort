# hidden download debug snapshot, masking, and Shift+Help reveal

import json
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit

from dreamsort import i18n
from dreamsort.storage import config
from dreamsort.ui.download_debug import (
    DownloadDebugDialog, REVEAL_SECONDS, SecretValueField,
    collect_download_debug,
)


def write_file(path, content=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)


def rows_by_label(sections):
    return {row["label"]: row for section in sections
            for row in section["rows"]}


def all_rows(sections):
    return [row for section in sections for row in section["rows"]]


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.previous_locale = i18n.current_locale()
        i18n.set_locale("en")
        self.root = tempfile.mkdtemp()
        self.config_file = os.path.join(self.root, "config.json")
        self.mods = os.path.join(self.root, "mods")
        mod = os.path.join(self.mods, "CoolMod")
        write_file(os.path.join(mod, ".dreamsort.json"), json.dumps({
            "title": "CoolMod", "gb_mod_id": 123,
            "page_url": "https://gamebanana.com/mods/123",
        }))
        write_file(os.path.join(self.root, "downloads", "alpha.zip"), "zip")
        write_file(os.path.join(self.root, "update_cache", "gb-abc.json"),
                   json.dumps({"checked_at": 1700000000,
                               "pages": {"1": {"profile": {}}}}))
        write_file(os.path.join(self.root, "update_cache", "transfers.json"),
                   json.dumps({"v9": {"dest": "C:/Users/Secret/app.exe"}}))
        self.log_file = os.path.join(self.root, "dreamsort.log")
        write_file(self.log_file, "log")
        self.cfg = {
            "mode": "recomp",
            "github_token": "ghp_secret_token",
            "github_sources": ["RTHKKona/custom"],
            "mod_folders": {"recomp|" + self.mods: {"assignments": {}}},
            "download_view": {"layout": "cards3"},
            "update_prefs": {"ignored": ["1"]},
            "app_update": {"check_on_start": True},
            "remember_mode": True,
            "logging_enabled": False,
        }
        write_file(self.config_file, json.dumps(self.cfg))

    def tearDown(self):
        i18n.set_locale(self.previous_locale)

    def test_snapshot_includes_queue_records_files_cache_and_marks_private(self):
        entry = {
            "id": 7, "label": "CoolMod", "status": "downloading",
            "filename": "cool.zip", "received": 500, "total": 1000,
            "speed": 2048, "dest": os.path.join("C:/Users/Secret", "cool.zip"),
            "context": {"update_dir": "C:/Users/Secret/tmp"},
            "worker": object(),
        }

        class FakeService:
            def entries(self):
                return [entry]

            def active_count(self):
                return 1

            def waiting_count(self):
                return 0

        class FakeWindow:
            view = None
            github = mock.Mock(token="ghp_secret_token")
            gb_service = FakeService()

        with mock.patch(
                "dreamsort.ui.download_debug.demo_enabled", return_value=False), \
                mock.patch("dreamsort.ui.download_debug.app_logging.log_path",
                           return_value=self.log_file):
            sections = collect_download_debug(
                FakeWindow(), config=self.cfg,
                config_file=self.config_file)

        titles = [section["title"] for section in sections]
        self.assertIn("Download queue", titles)
        self.assertIn("Queue entry 7", titles)
        self.assertIn("Installed download records", titles)
        rows = rows_by_label(sections)
        self.assertIn("Record: CoolMod", rows)
        self.assertTrue(rows["Config file"]["secret"])
        self.assertEqual(rows["Config file"]["value"], self.config_file)
        self.assertTrue(rows["GitHub token"]["secret"])
        self.assertEqual(rows["GitHub token"]["value"], "ghp_secret_token")
        self.assertTrue(rows["Destination"]["secret"])
        self.assertTrue(rows["Entry data"]["secret"])
        payload = json.loads(rows["Entry data"]["value"])
        self.assertEqual(payload["id"], 7)
        self.assertNotIn("worker", payload)
        self.assertTrue(rows["Folder"]["secret"])
        self.assertEqual(rows["Folder"]["value"], os.path.join(
            self.mods, "CoolMod"))
        record = json.loads(rows["Record: CoolMod"]["value"])
        self.assertEqual(record["gb_mod_id"], 123)
        files = rows["Files"]["value"]
        self.assertIn("alpha.zip", files)
        self.assertNotIn(self.root, files)
        cache = rows["Cache files"]["value"]
        self.assertIn("gb-abc.json", cache)
        self.assertIn("pages=1", cache)
        self.assertTrue(rows["App update transfer ledger"]["secret"])
        self.assertIn("Secret", rows["App update transfer ledger"]["value"])
        self.assertFalse(rows["Label"]["secret"])

    def test_empty_sections_have_no_private_markers_when_nothing_is_set(self):
        cfg = {
            "mode": "recomp", "mod_folders": {},
            "logging_enabled": False,
        }
        with mock.patch(
                "dreamsort.ui.download_debug.demo_enabled", return_value=False), \
                mock.patch("dreamsort.ui.download_debug.app_logging.log_path",
                           return_value=""):
            sections = collect_download_debug(config=cfg,
                                              config_file=self.config_file)
        rows = rows_by_label(sections)
        self.assertIn("Not signed in", rows["GitHub token"]["value"])
        self.assertFalse(rows["GitHub token"]["secret"])
        self.assertEqual(rows["Proxy environment"]["value"], "System default")
        self.assertFalse(rows["Proxy environment"]["secret"])
        self.assertEqual(rows["Configured mod roots"]["value"], "None")


class DialogMaskingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.previous_locale = i18n.current_locale()
        i18n.set_locale("en")

    def tearDown(self):
        i18n.set_locale(self.previous_locale)

    def test_secret_rows_use_password_echo_and_eye_temporarily_reveals(self):
        sections = [
            {"title": "Storage", "rows": [
                {"label": "Config file", "value": "C:/Users/Secret/config.json",
                 "secret": True},
                {"label": "Label", "value": "Plain value", "secret": False},
            ]},
            {"title": "Queue entry 1", "rows": [
                {"label": "Entry data", "value": '{"token": "abc"}',
                 "secret": True},
            ]},
            {"title": "Empty", "rows": []},
        ]
        dialog = DownloadDebugDialog(sections)
        try:
            self.assertEqual(len(dialog.secret_fields), 2)
            field = dialog.secret_fields[0]
            self.assertIsInstance(field, SecretValueField)
            self.assertEqual(field.edit.echoMode(), QLineEdit.EchoMode.Password)
            self.assertEqual(field.edit.text(), "C:/Users/Secret/config.json")
            self.assertFalse(field.revealed)
            self.assertFalse(field._timer.isActive())
            field.eye.click()
            self.assertTrue(field.revealed)
            self.assertEqual(field.edit.echoMode(), QLineEdit.EchoMode.Normal)
            self.assertTrue(field._timer.isActive())
            self.assertEqual(field._timer.interval(), REVEAL_SECONDS * 1000)
            field.eye.click()
            self.assertFalse(field.revealed)
            self.assertEqual(field.edit.echoMode(), QLineEdit.EchoMode.Password)
            self.assertEqual(field.edit.cursorPosition(), 0)
            self.assertFalse(field._timer.isActive())
            field.eye.click()
            self.assertTrue(field.revealed)
            field.hide_value()
            self.assertEqual(field.edit.echoMode(), QLineEdit.EchoMode.Password)
            self.assertFalse(field.revealed)
            texts = [label.text() for label in
                     dialog.findChildren(QLabel)]
            self.assertIn("Plain value", texts)
            self.assertIn("None", texts)
            hint = [text for text in texts if "Sensitive values" in text]
            self.assertEqual(len(hint), 1)
            self.assertIn(str(REVEAL_SECONDS), hint[0])
        finally:
            dialog.deleteLater()
            self.app.processEvents()


class HelpMenuHiddenEntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.previous_locale = i18n.current_locale()
        i18n.set_locale("en")
        self.root = tempfile.mkdtemp()
        self.path = os.path.join(self.root, "config.json")
        write_file(self.path, json.dumps({
            "remember_mode": True, "mode": "recomp",
            "logging_enabled": False,
        }))
        self.old_path = config.config_path
        config.config_path = lambda: self.path

    def tearDown(self):
        config.config_path = self.old_path
        i18n.set_locale(self.previous_locale)

    def test_debug_submenu_hidden_until_shift_is_held(self):
        from dreamsort.ui.main_window import MainWindow
        w = MainWindow()
        w.view.run_scan = lambda: None
        try:
            self.assertTrue(w.help_debug_menu.menuAction().isVisible() is False)
            self.assertEqual(w.help_debug_menu.title(), "Debug")
            self.assertEqual(
                [action.text() for action in w.help_debug_menu.actions()],
                ["Download Debug…"])
            self.assertFalse(w._set_help_debug_visible(Qt.NoModifier))
            self.assertFalse(w.help_debug_menu.menuAction().isVisible())
            self.assertTrue(w._set_help_debug_visible(Qt.ShiftModifier))
            self.assertTrue(w.help_debug_menu.menuAction().isVisible())
            with mock.patch.object(
                    QApplication, "keyboardModifiers",
                    return_value=Qt.ShiftModifier):
                w._sync_help_debug_menu()
            self.assertTrue(w.help_debug_menu.menuAction().isVisible())
            with mock.patch.object(
                    QApplication, "keyboardModifiers",
                    return_value=Qt.NoModifier):
                w._sync_help_debug_menu()
            self.assertFalse(w.help_debug_menu.menuAction().isVisible())
        finally:
            w.view.shutdown(1000)
            w.hide()
            w.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
