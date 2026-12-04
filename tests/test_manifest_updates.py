import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog

from dreamsort.gamebanana.links import gamebanana_records, update_record
from dreamsort.gamebanana.service import GameBananaService
from dreamsort.gamebanana.updater.plan import build
from dreamsort.gamebanana.updater.service import Updater
from dreamsort.gamebanana.updates import (
    CHOICE, CURRENT, UNKNOWN, UPDATE, evaluate,
)
from dreamsort.ui.dialogs import UpdatesDialog, _gb_detail
from dreamsort.ui.gamebanana_catalog import GameBananaPackageDialog
from dreamsort.ui.main_window import DreamSortView, MainWindow
from dreamsort.workers.install import InstallWorker


class ManifestUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)

    def write_manifest(self, **fields):
        (self.folder / "manifest.json").write_text(json.dumps(fields),
                                                   encoding="utf-8")

    def test_manual_install_is_discovered_and_checked_without_sidecar(self):
        self.write_manifest(gamebananalink="https://gamebanana.com/mods/123",
                            version="1.0")
        records = gamebanana_records({"manual": str(self.folder)})
        self.assertEqual(records["manual"]["gb_mod_id"], "123")
        self.assertFalse((self.folder / ".dreamsort.json").exists())
        pages = {"123": {"fetched_at": 100, "profile": {
            "name": "Example", "version": "1.1",
            "files": [{"id": "42", "name": "mod.zip"}],
        }}}
        plan = build(records, pages, {}, now=100)
        self.assertEqual(plan["items"]["manual"]["status"], UPDATE)
        self.assertEqual(plan["items"]["manual"]["file"]["id"], "42")
        self.assertEqual(plan["summary"]["updates"], 1)

    def test_sidecar_has_priority_and_github_link_is_preserved(self):
        self.write_manifest(gamebananalink="https://gamebanana.com/mods/123",
                            version="1.0")
        sidecar = self.folder / ".dreamsort.json"
        sidecar.write_text(json.dumps({
            "gb_mod_id": "456", "gb_file_id": "12",
            "github": {"owner": "author", "repo": "mod"},
        }), encoding="utf-8")
        record = update_record(str(self.folder))
        self.assertEqual(record["gb_mod_id"], "456")
        self.assertNotIn("gb_manifest_version", record)
        sidecar.write_text(json.dumps({
            "github": {"owner": "author", "repo": "mod"},
        }), encoding="utf-8")
        record = update_record(str(self.folder))
        self.assertEqual(record["github"]["repo"], "mod")
        self.assertEqual(record["gb_mod_id"], "123")

    def test_invalid_or_unrelated_links_do_not_create_records(self):
        for url in ("https://example.com/mods/123",
                    "https://gamebanana.com/dl/123",
                    "https://[invalid"):
            with self.subTest(url=url):
                self.write_manifest(gamebananalink=url, version="1.0")
                self.assertEqual(gamebanana_records(
                    {"manual": str(self.folder)}), {})

    def test_version_comparison_and_ambiguous_files(self):
        record = {"gb_mod_id": "123", "gb_manifest_version": "v1.0.0"}
        file = {"id": "10", "name": "mod.zip"}
        cases = (
            ("1.0", CURRENT),
            ("0.9", CURRENT),
            ("1.1", UPDATE),
            ("", UNKNOWN),
            ("latest", UNKNOWN),
        )
        for version, expected in cases:
            with self.subTest(version=version):
                status, _, _ = evaluate(
                    record, {"version": version, "files": [file]})
                self.assertEqual(status, expected)
        status, _, options = evaluate(record, {
            "version": "2.0", "files": [
                {"id": "10", "name": "a.zip", "date": "2"},
                {"id": "11", "name": "b.zip", "date": "2"},
            ]})
        self.assertEqual(status, CHOICE)
        self.assertEqual({item["id"] for item in options}, {"10", "11"})

    def test_file_version_precedes_page_and_missing_installed_is_unknown(self):
        page = {"version": "2.0", "files": [
            {"id": "10", "name": "mod.zip", "version": "1.0"},
        ]}
        self.assertEqual(evaluate({"gb_manifest_version": "1.0"}, page)[0],
                         CURRENT)
        self.assertEqual(evaluate({"gb_manifest_version": ""}, page)[0],
                         UNKNOWN)
        self.assertEqual(_gb_detail({"status": UNKNOWN, "knowledge": "fresh"}),
                         "cannot compare versions")

    def test_manual_record_works_for_context_check_and_update(self):
        self.write_manifest(gamebananalink="https://gamebanana.com/mods/123",
                            version="1.0")
        service = SimpleNamespace(install_from_url=Mock())
        view = SimpleNamespace(
            mode="eden", _mod_folder=lambda _id: str(self.folder),
            _emulator_running=lambda: False, window=lambda: SimpleNamespace(
                gb_service=service), _status=Mock(), check_updates=Mock(),
        )
        view._mod_record = lambda mod_id: DreamSortView._mod_record(view, mod_id)
        DreamSortView._check_update(view, "manual")
        view.check_updates.assert_called_once_with(force=True, only="123")
        DreamSortView._update_mod(view, "manual", file_id="42")
        service.install_from_url.assert_called_once_with(
            "https://gamebanana.com/mods/123",
            context={"update_mod_id": "manual", "want_file_id": "42",
                     "gb_group_id": ""})

    def test_update_replaces_exact_manual_folder_not_archive_folder(self):
        existing_name = "Manual  mod " + "x" * 70
        existing = self.folder / existing_name
        existing.mkdir()
        (existing / "old.txt").write_text("old", encoding="utf-8")
        staging = self.folder / "staging"
        wrapper = staging / "Different Archive Name"
        (wrapper / "romfs").mkdir(parents=True)
        (wrapper / "manifest.json").write_text("{}", encoding="utf-8")
        worker = InstallWorker([])
        job = {"dest": str(staging), "require_manifest": True, "commit": {
            "target_dir": str(self.folder), "dest_name": existing_name,
            "install_kind": "mod", "replace_existing": True,
            "record": {"gb_mod_id": "123", "gb_file_id": "42"},
        }}
        destination = worker._commit_job(job)
        self.assertEqual(destination, str(existing))
        self.assertTrue((existing / "romfs").is_dir())
        self.assertFalse((existing / "old.txt").exists())
        self.assertFalse((self.folder / "Different Archive Name").exists())
        self.assertEqual(json.loads((existing / ".dreamsort.json").read_text(
            encoding="utf-8"))["gb_file_id"], "42")

    def test_update_rejects_missing_original_folder(self):
        staging = self.folder / "staging"
        (staging / "romfs").mkdir(parents=True)
        worker = InstallWorker([])
        job = {"dest": str(staging), "commit": {
            "target_dir": str(self.folder), "dest_name": "missing",
            "install_kind": "mod", "replace_existing": True,
        }}
        with self.assertRaises(FileNotFoundError):
            worker._commit_job(job)
        self.assertFalse((self.folder / "missing").exists())

    def test_force_check_refreshes_cached_manifest_records(self):
        updater = Updater(Mock(), {}, None)
        updater._start = Mock()
        records = {
            "manual": {"gb_mod_id": "123", "gb_manifest_version": "1.0"},
            "sibling": {"gb_mod_id": "123", "gb_manifest_version": "1.0"},
        }
        cache = {"checked_at": 100, "pages": {"123": {
            "fetched_at": 100, "profile": {"version": "1.0", "files": [
                {"id": "10", "name": "mod.zip"},
            ]}}}}
        with patch("dreamsort.gamebanana.updater.service.load",
                   return_value=cache), \
                patch("dreamsort.gamebanana.updater.service.time.time",
                      return_value=100):
            self.assertTrue(updater.check("eden", str(self.folder), records,
                                          force=True))
        updater._start.assert_called_once_with(["123"], 200, True)

    def test_unknown_version_offers_confirmed_redownload(self):
        record = {"gb_mod_id": "123", "gb_manifest_version": ""}
        files = [{"id": "42", "name": "mod.zip"}]
        plan = build({"manual": record}, {"123": {
            "fetched_at": 100, "profile": {"files": files},
        }}, {}, now=100)
        updater = SimpleNamespace(
            items=plan["items"], summary=plan["summary"], error="",
            on_launch=lambda: True, statuses_ready=Mock())
        dialog = UpdatesDialog(None, updater)
        dialog.list.setCurrentRow(0)
        self.assertTrue(dialog.update_btn.isEnabled())
        self.assertEqual(dialog.update_btn.text(), "Redownload\u2026")
        with patch("dreamsort.ui.dialogs.confirm", return_value=False):
            dialog._on_update_clicked()
        self.assertIsNone(dialog.request)
        with patch("dreamsort.ui.dialogs.confirm", return_value=True):
            dialog._on_update_clicked()
        self.assertEqual(dialog.request, ("gamebanana", "manual", "42"))
        dialog.close()

    def test_unknown_version_multiple_files_asks_for_selection(self):
        item = {"status": UNKNOWN, "options": [
            {"id": "10", "name": "a.zip"}, {"id": "11", "name": "b.zip"},
        ]}
        row = UpdatesDialog._gb_row(item)
        self.assertTrue(row["redownload"])
        self.assertTrue(row["actionable"])
        self.assertEqual(len(row["options"]), 2)

    def test_download_records_file_version_and_falls_back_to_page(self):
        service = GameBananaService()
        service._pump = Mock()
        emitted = []
        service.archive_ready.connect(emitted.append)
        for file_version, page_version, expected in (
                ("1.2", "2.0", "1.2"), ("", "2.0", "2.0"),
                ("", "", "")):
            service._on_download_done({
                "dest": "/tmp/mod.zip", "job": {
                    "profile": {"mod_id": "123", "version": page_version,
                                "files": [{"id": "42", "name": "mod.zip"}]},
                    "file": {"id": "42", "name": "mod.zip",
                             "version": file_version},
                }})
            self.assertEqual(emitted[-1]["record"]["version"], expected)
            self.assertEqual(emitted[-1]["record"]["gb_file_id"], "42")

    def test_selected_file_must_still_be_available(self):
        service = GameBananaService()
        errors = []
        service.failed.connect(errors.append)
        service._on_profile({
            "name": "Mod", "files": [{"id": "10", "name": "mod.zip"}],
        }, context={"want_file_id": "42"})
        self.assertIn("no longer available", errors[0])

    def test_update_content_selection_allows_only_one_group(self):
        dialog = GameBananaPackageDialog({}, [
            {"name": "A", "install_kind": "mod", "has_manifest": True},
            {"name": "B", "install_kind": "mod", "has_manifest": True},
        ], single_selection=True)
        dialog._accept_selection()
        self.assertEqual(dialog.status.text(), "Select exactly one content folder.")
        self.assertNotEqual(dialog.result(), QDialog.Accepted)
        dialog.group_checks[1].setChecked(False)
        dialog._accept_selection()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(len(dialog.selected_groups), 1)
        dialog.close()

    def test_existing_github_link_is_preserved_without_reverting_new_tag(self):
        (self.folder / ".dreamsort.json").write_text(json.dumps({
            "github": {"owner": "author", "repo": "mod", "tag": "1.0"},
        }), encoding="utf-8")
        view = SimpleNamespace(
            mode="eden", _mod_folder=lambda _id: str(self.folder),
            _scanning=False, current_state="idle")
        window = SimpleNamespace(view=view, _prepare_gb_package=Mock())
        payload = {"context": {"update_mod_id": "manual"},
                   "record": {"gb_mod_id": "123"}}
        MainWindow._on_gb_archive(window, payload)
        self.assertEqual(payload["record"]["github"]["tag"], "1.0")
        new_release = {"context": {"update_mod_id": "manual"},
                       "record": {"github": {"tag": "2.0"}}}
        MainWindow._on_gb_archive(window, new_release)
        self.assertEqual(new_release["record"]["github"]["tag"], "2.0")

    def test_versionless_redownload_creates_trackable_install_record(self):
        existing = self.folder / "manual"
        existing.mkdir()
        (existing / "manifest.json").write_text(json.dumps({
            "gamebananalink": "https://gamebanana.com/mods/123",
        }), encoding="utf-8")
        file = {"id": "42", "name": "mod.zip", "version": "2.0"}
        profile = {"mod_id": "123", "version": "", "files": [file]}
        service = GameBananaService()
        service._pump = Mock()
        emitted = []
        service.archive_ready.connect(emitted.append)
        service._on_download_done({
            "dest": "/tmp/mod.zip", "job": {"profile": profile, "file": file},
        })
        staging = self.folder / "staging"
        (staging / "romfs").mkdir(parents=True)
        (staging / "manifest.json").write_text("{}", encoding="utf-8")
        InstallWorker([])._commit_job({
            "dest": str(staging), "require_manifest": True, "commit": {
                "target_dir": str(self.folder), "dest_name": "manual",
                "replace_existing": True, "record": emitted[0]["record"],
            }})
        record = gamebanana_records({"manual": str(existing)})["manual"]
        self.assertEqual(record["version"], "2.0")
        self.assertEqual(record["gb_file_id"], "42")
        self.assertEqual(evaluate(record, profile)[0], CURRENT)


if __name__ == "__main__":
    unittest.main()
