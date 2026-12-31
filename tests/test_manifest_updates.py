import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QProgressBar

from dreamsort.gamebanana.links import gamebanana_records, update_record
from dreamsort.gamebanana.service import GameBananaService
from dreamsort.gamebanana.updater.plan import build
from dreamsort.gamebanana.updater.service import Updater
from dreamsort.gamebanana.updates import (
    CHOICE, CURRENT, UNKNOWN, UPDATE, evaluate, resolve_files,
)
from dreamsort.ui.dialogs import UpdatesDialog, _gb_detail
from dreamsort.ui.gamebanana_catalog import GameBananaPackageDialog, GameBananaFilesDialog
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

    def test_record_discovery_sidecar_priority_and_invalid_links(self):
        manual = self.folder / "manual"
        manual.mkdir()
        (manual / "manifest.json").write_text(json.dumps({
            "gamebananalink": "https://gamebanana.com/mods/123",
            "version": "1.0",
        }), encoding="utf-8")
        records = gamebanana_records({"manual": str(manual)})
        self.assertEqual(records["manual"]["gb_mod_id"], "123")
        self.assertFalse((manual / ".dreamsort.json").exists())
        pages = {"123": {"fetched_at": 100, "profile": {
            "name": "Example", "version": "1.1",
            "files": [{"id": "42", "name": "mod.zip"}],
        }}}
        plan = build(records, pages, {}, now=100)
        self.assertEqual(plan["items"]["manual"]["status"], UPDATE)
        self.assertEqual(plan["items"]["manual"]["file"]["id"], "42")
        self.assertEqual(plan["summary"]["updates"], 1)

        sidecar_dir = self.folder / "sidecar"
        sidecar_dir.mkdir()
        (sidecar_dir / "manifest.json").write_text(json.dumps({
            "gamebananalink": "https://gamebanana.com/mods/123",
            "version": "1.0",
        }), encoding="utf-8")
        sidecar = sidecar_dir / ".dreamsort.json"
        sidecar.write_text(json.dumps({
            "gb_mod_id": "456", "gb_file_id": "12",
            "github": {"owner": "author", "repo": "mod"},
        }), encoding="utf-8")
        record = update_record(str(sidecar_dir))
        self.assertEqual(record["gb_mod_id"], "456")
        self.assertNotIn("gb_manifest_version", record)
        sidecar.write_text(json.dumps({
            "github": {"owner": "author", "repo": "mod"},
        }), encoding="utf-8")
        record = update_record(str(sidecar_dir))
        self.assertEqual(record["github"]["repo"], "mod")
        self.assertEqual(record["gb_mod_id"], "123")

        invalid = self.folder / "invalid"
        invalid.mkdir()
        for url in ("https://example.com/mods/123",
                    "https://gamebanana.com/dl/123",
                    "https://[invalid"):
            with self.subTest(url=url):
                (invalid / "manifest.json").write_text(json.dumps({
                    "gamebananalink": url, "version": "1.0",
                }), encoding="utf-8")
                self.assertEqual(gamebanana_records(
                    {"manual": str(invalid)}), {})

    def test_version_evaluation_and_file_choice_cases(self):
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

        page = {"version": "2.0", "files": [
            {"id": "10", "name": "mod.zip", "version": "1.0"},
        ]}
        self.assertEqual(evaluate({"gb_manifest_version": "1.0"}, page)[0],
                         CURRENT)
        self.assertEqual(evaluate({"gb_manifest_version": ""}, page)[0],
                         UNKNOWN)
        self.assertEqual(_gb_detail({"status": UNKNOWN, "knowledge": "fresh"}),
                         "cannot compare versions")

        record = {"gb_mod_id": "123", "gb_file_id": "1", "filename": "old.zip"}
        page = {"files": [{"id": "10", "name": "new.zip"}]}
        status, file, options = evaluate(record, page)
        self.assertEqual(status, UPDATE)
        self.assertEqual(file["id"], "10")
        self.assertEqual(options, [])
        plan = build({"folder": record}, {"123": {
            "fetched_at": 100, "profile": page}}, {}, now=100)
        self.assertEqual(plan["summary"]["updates"], 1)
        self.assertEqual(plan["items"]["folder"]["status"], UPDATE)

        status, _, options = evaluate(
            {"gb_file_id": "1"}, {"files": [
                {"id": "10", "name": "renamed.zip", "version": "2"},
                {"id": "11", "name": "extra.zip", "version": "2"},
            ]})
        self.assertEqual(status, CHOICE)
        self.assertEqual({file["id"] for file in options}, {"10", "11"})

        status, _, options = evaluate(
            {"gb_file_id": "1"}, {"files": [
                {"id": "10", "name": "a.zip", "date": "100"},
                {"id": "11", "name": "b.zip", "date": "110"},
            ]})
        self.assertEqual(status, CHOICE)
        self.assertEqual({file["id"] for file in options}, {"10", "11"})

        record = {"gb_file_id": "1", "gb_file_ids": ["1", "2"],
                  "filename": "part-one.zip"}
        status, _, options = evaluate(record, {"files": [
            {"id": "10", "name": "part-one.zip", "version": "2"},
            {"id": "11", "name": "part-two.zip", "version": "2"},
        ]})
        self.assertEqual(status, CHOICE)
        self.assertEqual({file["id"] for file in options}, {"10", "11"})

        from dreamsort.gamebanana.updater.model import badge
        self.assertEqual(badge(CHOICE, "fresh"), ("update", "update"))
        self.assertEqual(badge(UPDATE, "fresh"), ("update", "update"))
        self.assertEqual(badge("installed_gone", "fresh"),
                         ("page gone", "muted"))

    def test_manual_record_update_commands_and_pinned_part(self):
        self.write_manifest(gamebananalink="https://gamebanana.com/mods/123",
                            version="1.0")
        service = SimpleNamespace(install_from_url=Mock())
        updater = SimpleNamespace(prefs={})
        view = SimpleNamespace(
            mode="eden", _mod_folder=lambda _id: str(self.folder),
            _updates_root=lambda: str(self.folder.parent),
            _emulator_running=lambda: False, window=lambda: SimpleNamespace(
                gb_service=service, updater=updater),
            _status=Mock(), check_updates=Mock(),
        )
        view._mod_record = lambda mod_id: DreamSortView._mod_record(view, mod_id)
        DreamSortView._check_update(view, "manual")
        view.check_updates.assert_called_once_with(force=True, only="123")
        DreamSortView._update_mod(view, "manual", file_id="42")
        service.install_from_url.assert_called_once_with(
            "https://gamebanana.com/mods/123",
            context={"update_mod_id": "manual", "want_file_id": "42",
                     "gb_group_id": "", "update_dir": str(self.folder),
                     "update_root": str(self.folder.parent), "update_mode": "eden",
                     "queue_update": False, "always_replace": False})

        (self.folder / ".dreamsort.json").write_text(json.dumps({
            "gb_mod_id": "123", "gb_file_id": "42",
            "filename": "mod-old.zip"}), encoding="utf-8")
        service = SimpleNamespace(install_from_url=Mock())
        view = SimpleNamespace(
            mode="eden", _mod_folder=lambda _id: str(self.folder),
            _updates_root=lambda: str(self.folder.parent),
            _emulator_running=lambda: False, window=lambda: SimpleNamespace(
                gb_service=service, updater=updater),
            _status=Mock(), check_updates=Mock(),
        )
        view._mod_record = lambda mod_id: DreamSortView._mod_record(view, mod_id)
        DreamSortView._update_mod(view, "manual")
        context = service.install_from_url.call_args.kwargs["context"]
        self.assertEqual(context["want_files"],
                         [{"id": "42", "filename": "mod-old.zip"}])

    def test_running_game_warning_names_recomp_and_emulator(self):
        from dreamsort import i18n
        previous = i18n.current_locale()
        i18n.set_locale("en")
        self.addCleanup(i18n.set_locale, previous)
        view = SimpleNamespace(
            mode="recomp", _emulator_running=lambda: True,
            _mod_record=lambda _id: {"gb_mod_id": "123"})
        with patch("dreamsort.ui.view.links.dialogs.warn") as warn:
            DreamSortView._update_mod(view, "manual")
        warn.assert_called_once_with(
            view, "MHGU Recomp Running",
            "Close MHGU Recomp before updating this mod.")
        with patch("dreamsort.ui.view.install.dialogs.warn") as warn:
            DreamSortView._install_downloaded(view, "mod.zip", {})
        warn.assert_called_once_with(
            view, "MHGU Recomp Running",
            "Close MHGU Recomp before installing this mod.")
        view.mode = "ryujinx"
        with patch("dreamsort.ui.view.links.dialogs.warn") as warn:
            DreamSortView._update_mod(view, "manual")
        warn.assert_called_once_with(
            view, "Emulator Running",
            "Close the emulator before updating this mod.")

    def test_update_folder_replacement_and_missing_folder_rejection(self):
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

        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            staging = folder / "staging"
            (staging / "romfs").mkdir(parents=True)
            job = {"dest": str(staging), "commit": {
                "target_dir": str(folder), "dest_name": "missing",
                "install_kind": "mod", "replace_existing": True,
            }}
            with self.assertRaises(FileNotFoundError):
                worker._commit_job(job)
            self.assertFalse((folder / "missing").exists())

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

    def test_unknown_version_redownload_flows(self):
        record = {"gb_mod_id": "123", "gb_manifest_version": ""}
        files = [{"id": "42", "name": "mod.zip"}]
        plan = build({"manual": record}, {"123": {
            "fetched_at": 100, "profile": {"files": files},
        }}, {}, now=100)
        updater = SimpleNamespace(
            items=plan["items"], summary=plan["summary"], error="",
            on_launch=lambda: True, statuses_ready=Mock(), prefs={})
        dialog = UpdatesDialog(None, updater)
        row = dialog._shown[0]
        buttons = dialog.list.itemWidget(dialog.list.item(0)).findChildren(QPushButton)
        self.assertEqual(buttons[0].text(), "Redownload\u2026")
        with patch("dreamsort.ui.dialogs.confirm", return_value=False):
            dialog._on_update_clicked(row)
        self.assertIsNone(dialog.request)
        with patch("dreamsort.ui.dialogs.confirm", return_value=True):
            dialog._on_update_clicked(row)
        self.assertEqual(dialog.request, ("gamebanana", "manual", "42"))
        dialog.close()

        item = {"status": UNKNOWN, "options": [
            {"id": "10", "name": "a.zip"}, {"id": "11", "name": "b.zip"},
        ]}
        row = UpdatesDialog._gb_row(item)
        self.assertTrue(row["redownload"])
        self.assertTrue(row["actionable"])
        self.assertEqual(len(row["options"]), 2)

    def test_update_all_selection_and_cancel(self):
        options = [{"id": "10", "name": "a.zip"}, {"id": "11", "name": "b.zip"}]
        updater = SimpleNamespace(
            items={
                "first": {"folder_id": "first", "name": "First",
                          "status": CHOICE, "options": options},
                "second": {"folder_id": "second", "name": "Second",
                           "status": UPDATE, "file": {"id": "12"}},
                "unknown": {"folder_id": "unknown", "status": UNKNOWN,
                            "options": [{"id": "13"}]},
            }, summary={}, error="", on_launch=lambda: True,
            statuses_ready=Mock(), prefs={})
        github = SimpleNamespace(
            items={"second": {"folder_id": "second", "status": UPDATE,
                              "asset": {"url": "https://example.com/a.zip"}}},
            summary={}, error="", statuses_ready=Mock())
        dialog = UpdatesDialog(None, updater, github=github)
        picker = Mock()
        picker.exec.return_value = QDialog.Accepted
        picker.selected_ids = ["10", "11"]
        with patch("dreamsort.ui.gamebanana_catalog.GameBananaFilesDialog",
                   return_value=picker):
            dialog._on_update_all()
        self.assertEqual(dialog.requests, [
            ("gamebanana", "second", "12"),
            ("gamebanana", "first", ["10", "11"])])
        picker.exec.assert_called_once()
        dialog.close()

        updater = SimpleNamespace(items={
            "first": {"folder_id": "first", "status": CHOICE,
                      "options": [{"id": "10"}, {"id": "11"}]},
        }, summary={}, error="", on_launch=lambda: True,
            statuses_ready=Mock(), prefs={})
        dialog = UpdatesDialog(None, updater)
        picker = Mock()
        picker.exec.return_value = QDialog.Rejected
        picker.selected_ids = []
        with patch("dreamsort.ui.gamebanana_catalog.GameBananaFilesDialog",
                   return_value=picker):
            dialog._on_update_all()
        self.assertEqual(dialog.requests, [])
        self.assertNotEqual(dialog.result(), QDialog.Accepted)
        dialog.close()

    def test_queued_downloads_unique_paths_and_cancel_isolation(self):
        service = GameBananaService()
        service._pump = Mock()
        with patch("dreamsort.gamebanana.service.config_path",
                   return_value=str(self.folder / "config.json")):
            for mod_id in ("first", "second"):
                service.install_archive("https://example.com/mod.zip", "mod.zip",
                                        context={"update_mod_id": mod_id})
        self.assertNotEqual(service.entries()[0]["dest"],
                            service.entries()[1]["dest"])

        service = GameBananaService()
        service._pump = Mock()
        with patch("dreamsort.gamebanana.service.config_path",
                   return_value=str(self.folder / "config.json")):
            for mod_id in ("first", "second"):
                service.install_archive("https://example.com/mod.zip", "mod.zip",
                                        context={"update_mod_id": mod_id})
        first, second = service.entries()
        service.cancel_download(first["id"])
        self.assertEqual(first["status"], "canceled")
        self.assertEqual(second["status"], "queued")

    def test_row_buttons_act_on_their_own_mod(self):
        updater = SimpleNamespace(items={
            "first": {"folder_id": "first", "name": "First", "status": UPDATE,
                      "file": {"id": "10", "name": "first.zip"}},
            "second": {"folder_id": "second", "name": "Second", "status": UPDATE,
                       "file": {"id": "11", "name": "second.zip"}},
        }, summary={}, error="", on_launch=lambda: True, statuses_ready=Mock(),
            prefs={}, ignore=Mock(return_value=False))
        dialog = UpdatesDialog(None, updater)
        widget = dialog.list.itemWidget(dialog.list.item(1))
        buttons = widget.findChildren(QPushButton)
        buttons[1].click()
        updater.ignore.assert_called_once_with("second")
        buttons[0].click()
        self.assertEqual(dialog.requests, [("gamebanana", "second", "11")])
        dialog.close()

    def test_resolve_package_groups_guards_and_always_replace(self):
        group = {"id": "mod:new", "name": "New", "install_kind": "mod",
                 "has_manifest": True}
        view = SimpleNamespace(mode="eden", _updates_root=lambda: "/other",
                               _install_downloaded=Mock())
        window = SimpleNamespace(view=view, _choose_gb_groups=Mock(
            return_value=[group]))
        payload = {"context": {"update_mod_id": "mod", "always_replace": True,
                               "update_dir": str(self.folder),
                               "update_mode": "eden", "update_root": "/original"},
                   "update_dir": str(self.folder), "archive": "x.zip"}
        with patch("dreamsort.ui.main_window.dialogs.warn") as warn:
            MainWindow._resolve_gb_package_groups(window, payload, [group])
        warn.assert_called_once()
        view._install_downloaded.assert_not_called()

        view = SimpleNamespace(mode="eden", _install_downloaded=Mock())
        window = SimpleNamespace(view=view, _choose_gb_groups=Mock(
            return_value=[group]))
        payload = {"context": {"update_mod_id": "mod"},
                   "update_dir": str(self.folder), "archive": "x.zip"}
        with patch("dreamsort.ui.main_window.dialogs.confirm",
                   return_value=False):
            MainWindow._resolve_gb_package_groups(window, payload, [group])
        view._install_downloaded.assert_not_called()

        save = Mock()
        updater = Updater(Mock(), {}, save)
        dialog = UpdatesDialog(None, updater)
        dialog.replace_box.setChecked(True)
        self.assertTrue(updater.prefs["always_replace"])
        save.assert_called_once()
        view = SimpleNamespace(mode="eden", _install_downloaded=Mock())
        window = SimpleNamespace(view=view, _choose_gb_groups=Mock(
            return_value=[group]))
        payload = {"context": {"update_mod_id": "mod", "always_replace": True},
                   "update_dir": str(self.folder), "archive": "x.zip"}
        with patch("dreamsort.ui.main_window.dialogs.confirm") as confirm:
            MainWindow._resolve_gb_package_groups(window, payload, [group])
        confirm.assert_not_called()
        view._install_downloaded.assert_called_once()
        dialog.close()

    def test_service_download_records_and_profile_checks(self):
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

        service = GameBananaService()
        errors = []
        service.failed.connect(errors.append)
        service._on_profile({
            "name": "Mod", "files": [{"id": "10", "name": "mod.zip"}],
        }, context={"want_file_id": "42"})
        self.assertIn("no longer available", errors[0])

        service = GameBananaService()
        received = []
        service.profile_ready.connect(received.append)
        files = [{"id": "1", "name": "a.zip", "date": "10"},
                 {"id": "2", "name": "b.zip", "date": "11"}]
        service._on_profile({"files": files},
                            context={"update_mod_id": "mod"})
        self.assertEqual(
            {item["id"] for item in received[0]["pending"]["options"]},
            {"1", "2"})

    def test_content_and_file_picker_selection_validation(self):
        dialog = GameBananaPackageDialog({}, [
            {"name": "A", "install_kind": "mod", "has_manifest": True},
            {"name": "B", "install_kind": "mod", "has_manifest": True},
        ], single_selection=True)
        checked = [c for c in dialog.group_checks if c.isChecked()]
        self.assertEqual(len(checked), 1)

        dialog.group_checks[1].setChecked(True)
        self.assertFalse(dialog.group_checks[0].isChecked())
        self.assertTrue(dialog.group_checks[1].isChecked())
        self.assertTrue(all(c.isEnabled() for c in dialog.group_checks))

        dialog.select_none()
        self.assertFalse(any(c.isChecked() for c in dialog.group_checks))
        dialog._accept_selection()
        self.assertNotEqual(dialog.result(), QDialog.Accepted)

        dialog.select_all_btn.click()
        checked = [i for i, c in enumerate(dialog.group_checks) if c.isChecked()]
        self.assertEqual(len(checked), 1)
        dialog.select_none_btn.click()
        self.assertEqual(dialog.status.text(), "")
        dialog.group_checks[1].setChecked(True)
        dialog._accept_selection()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(len(dialog.selected_groups), 1)
        dialog.close()

        multi = GameBananaPackageDialog({}, [
            {"name": "Part 1", "install_kind": "mod", "has_manifest": True},
            {"name": "Part 2", "install_kind": "mod", "has_manifest": True},
        ], single_selection=False)
        multi.select_all()
        self.assertTrue(all(c.isChecked() for c in multi.group_checks))
        multi.select_none()
        self.assertFalse(any(c.isChecked() for c in multi.group_checks))
        multi.close()

        from PySide6.QtCore import Qt
        dialog = GameBananaFilesDialog([{"id": "1", "name": "a.zip"},
                                        {"id": "2", "name": "b.zip"}])
        dialog._accept_selection()
        self.assertNotEqual(dialog.result(), QDialog.Accepted)
        dialog.select_all()
        self.assertEqual(
            [dialog.files.item(i).checkState() for i in range(2)],
            [Qt.Checked, Qt.Checked])
        dialog.select_none_btn.click()
        dialog._accept_selection()
        self.assertNotEqual(dialog.result(), QDialog.Accepted)
        dialog.select_all_btn.click()
        dialog._accept_selection()
        self.assertEqual(dialog.selected_ids, ["1", "2"])
        self.assertEqual(dialog.result(), QDialog.Accepted)
        dialog.close()

    def test_prompt_resume_and_updater_progress(self):
        view = SimpleNamespace(_scanning=False, current_state="idle")
        window = SimpleNamespace(view=view, _gb_prompting=False,
                                 _pending_archives=[{}],
                                 _resolve_gb_package_groups=Mock(),
                                 _flush_pending_archives=Mock())
        with patch("dreamsort.ui.main_window.QTimer.singleShot") as schedule:
            MainWindow._on_gb_package_groups(window, {}, [])
        self.assertFalse(window._gb_prompting)
        schedule.assert_called_once_with(250, window._flush_pending_archives)

        view = SimpleNamespace(updates_btn=QPushButton(),
                               updates_progress_label=QLabel(),
                               updates_progress=QProgressBar())
        gb = SimpleNamespace(busy=lambda: False)
        gh = SimpleNamespace(busy=lambda: True)
        window = SimpleNamespace(view=view, updater=gb, github=gh)
        MainWindow._on_updater_busy(window, True)
        self.assertFalse(view.updates_btn.isEnabled())
        self.assertFalse(view.updates_progress.isHidden())
        self.assertFalse(view.updates_progress_label.isHidden())
        gh.busy = lambda: False
        MainWindow._on_updater_busy(window, False)
        self.assertTrue(view.updates_btn.isEnabled())
        self.assertTrue(view.updates_progress.isHidden())

    def test_missing_group_asks_user_for_replacement(self):
        window = SimpleNamespace()
        payload = {"context": {"update_mod_id": "mod", "gb_group_id": "mod:old"}}
        groups = [{"id": "mod:new", "name": "New", "install_kind": "mod",
                   "has_manifest": True}]
        picker = Mock()
        picker.exec.return_value = QDialog.Accepted
        picker.selected_groups = groups
        with patch("dreamsort.ui.main_window.dialogs.info") as info, \
                patch("dreamsort.ui.main_window.GameBananaPackageDialog",
                      return_value=picker):
            self.assertEqual(MainWindow._choose_gb_groups(window, payload, groups),
                             groups)
        info.assert_called_once()

    def test_commit_failures_restore_old_mod(self):
        from dreamsort.install.commit import commit_mod
        for label, target, kwargs in (
                ("journal", "dreamsort.install.commit._write_journal", {}),
                ("sidecar", "dreamsort.install.commit.write_sidecar",
                 {"record": {"gb_mod_id": "123"}})):
            with self.subTest(case=label), \
                    tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                existing = root / "mod"
                existing.mkdir()
                (existing / "old.txt").write_text("old")
                staging = root / "staging"
                staging.mkdir()
                (staging / "new.txt").write_text("new")
                with patch(target, side_effect=OSError("disk full")):
                    with self.assertRaises(OSError):
                        commit_mod(str(staging), str(root), "mod",
                                   preserve_name=True, **kwargs)
                self.assertEqual((existing / "old.txt").read_text(), "old")

    def test_combined_update_failures_are_atomic(self):
        with self.subTest(case="conflict"), \
                tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            existing = root / "mod"
            existing.mkdir()
            (existing / "old.txt").write_text("old")

            def component(name, content):
                path = root / (name + ".zip")
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("romfs/file.bin", content)
                return {"kind": "zip", "src": str(path),
                        "dest": str(root / (name + "-stage"))}

            first = component("one", "first")
            second = component("two", "second")
            job = {"kind": "combined", "components": [first, second],
                   "dest": str(root / "combined"), "label": "mod",
                   "commit": {"target_dir": str(root), "dest_name": "mod",
                              "replace_existing": True}}
            worker = InstallWorker([job])
            results = []
            worker.finished.connect(results.append)
            worker.work()
            self.assertTrue(results[0]["errors"])
            self.assertEqual((existing / "old.txt").read_text(), "old")

        with self.subTest(case="broken_second"), \
                tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            existing = root / "mod"
            existing.mkdir()
            (existing / "old.txt").write_text("old")
            archive = root / "one.zip"
            with zipfile.ZipFile(archive, "w") as handle:
                handle.writestr("romfs/file.bin", "new")
            broken = root / "broken.zip"
            broken.write_text("not a zip")
            components = [
                {"kind": "zip", "src": str(path),
                 "dest": str(root / ("stage%d" % index))}
                for index, path in enumerate((archive, broken))]
            job = {"kind": "combined", "components": components,
                   "dest": str(root / "combined"), "label": "mod",
                   "commit": {"target_dir": str(root), "dest_name": "mod",
                              "replace_existing": True}}
            worker = InstallWorker([job])
            results = []
            worker.finished.connect(results.append)
            worker.work()
            self.assertTrue(results[0]["errors"])
            self.assertEqual((existing / "old.txt").read_text(), "old")

    def test_combined_update_installs_all_files_in_one_swap(self):
        existing = self.folder / "mod"
        existing.mkdir()
        (existing / "old.txt").write_text("old")
        components = []
        for name in ("one", "two"):
            archive = self.folder / (name + ".zip")
            with zipfile.ZipFile(archive, "w") as handle:
                handle.writestr("romfs/%s.bin" % name, name)
            components.append({"kind": "zip", "src": str(archive),
                               "dest": str(self.folder / (name + "-stage"))})
        job = {"kind": "combined", "components": components,
               "dest": str(self.folder / "combined"), "label": "mod",
               "commit": {"target_dir": str(self.folder), "dest_name": "mod",
                          "replace_existing": True}}
        worker = InstallWorker([job])
        results = []
        worker.finished.connect(results.append)
        worker.work()
        self.assertFalse(results[0]["errors"])
        self.assertEqual((existing / "romfs/one.bin").read_text(), "one")
        self.assertEqual((existing / "romfs/two.bin").read_text(), "two")
        self.assertFalse((existing / "old.txt").exists())

    def test_batch_download_payloads_and_cancel_aborts(self):
        files = [{"id": "1", "name": "a.zip", "url": "https://example/a"},
                 {"id": "2", "name": "b.zip", "url": "https://example/b"}]
        profile = {"mod_id": "123", "name": "Mod", "files": files}

        def new_service():
            service = GameBananaService()
            service._pump = Mock()
            emitted = []
            service.archive_ready.connect(emitted.append)
            return service, emitted

        def finish(service, entry):
            service._on_download_done({
                "dest": entry["dest"], "job": {
                    "profile": entry["profile"], "file": entry["file"],
                    "context": entry["context"], "entry_id": entry["id"]}})

        with patch("dreamsort.gamebanana.service.config_path",
                   return_value=str(self.folder / "config.json")):
            service, emitted = new_service()
            service.proceed_download({"profile": profile, "file": files[0],
                                      "files": files, "context": {
                                          "update_mod_id": "mod"}})
            entries = service.entries()
            finish(service, entries[0])
            self.assertEqual(emitted, [])
            service.cancel_download(entries[1]["id"])
            finish(service, entries[1])
            self.assertEqual(emitted, [])
            self.assertEqual(entries[0]["status"], "canceled")

            service, emitted = new_service()
            service.proceed_download({"profile": profile, "file": files[0],
                                      "files": files, "context": {
                                          "update_mod_id": "mod"}})
            for entry in service.entries():
                finish(service, entry)
            self.assertEqual(len(emitted), 1)
            self.assertEqual(len(emitted[0]["batch_payloads"]), 2)
            self.assertEqual(emitted[0]["record"]["gb_file_ids"], ["1", "2"])

            service, emitted = new_service()
            service.proceed_download({"profile": profile, "file": files[0],
                                      "files": files,
                                      "context": {"auto_confirm": True}})
            for entry in service.entries():
                finish(service, entry)
            self.assertEqual(emitted[0]["record"]["gb_file_ids"], ["1", "2"])
            self.assertNotIn("gb_file_ids",
                             emitted[0]["batch_payloads"][0]["record"])

    def test_batch_install_jobs_commit_all_archives_together(self):
        existing = self.folder / "mod"
        existing.mkdir()
        (existing / "old.txt").write_text("old")
        paths = []
        groups = []
        for name in ("one", "two"):
            archive = self.folder / (name + ".zip")
            with zipfile.ZipFile(archive, "w") as handle:
                handle.writestr("romfs/%s.bin" % name, name)
                handle.writestr("manifest.json", "{}")
            paths.append(str(archive))
            groups.append({"id": "mod:__root__", "name": "Mod principal",
                           "member_prefix": "", "install_kind": "mod",
                           "has_manifest": True})
        view = SimpleNamespace(
            mode="eden", _install_staging=[], progress_header=Mock(),
            progress_detail=Mock(), progress_bar=Mock(),
            _on_install_finished=Mock(), _on_install_error=Mock(),
            _on_install_progress=Mock())
        context = {"items": paths, "target_dir": str(self.folder),
                   "gb_meta": {"update_dir": str(existing),
                               "record": {"gb_mod_id": "123"},
                               "selected_groups": [groups[0]],
                               "batch_groups": groups,
                               "batch_payloads": [{"entry_id": 1},
                                                  {"entry_id": 2}]}}
        with patch("dreamsort.ui.view.install.run_worker") as run:
            DreamSortView._build_install_jobs(view, context)
        worker = run.call_args.args[1]
        results = []
        worker.finished.connect(results.append)
        worker.work()
        self.assertEqual(results[0]["errors"], [])
        self.assertEqual((existing / "romfs/one.bin").read_text(), "one")
        self.assertEqual((existing / "romfs/two.bin").read_text(), "two")
        self.assertEqual(results[0]["done"][0]["entry_ids"], [1, 2])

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

    TITANBREAK_PAGE = {"version": "v1.4", "files": [
        {"id": "1936819", "name": "titanbreak-alldiff-new.7z",
         "date": "1797336885", "version": "v1.4", "md5": "base"},
        {"id": "1943214", "name": "titanbreak-de-compatpatch-alldiff_03559.7z",
         "date": "1797696940", "version": "v1.4.1", "md5": "de-new"},
        {"id": "1926232", "name": "titanbreak-endemicdlc-alldiff.7z",
         "date": "1796795112", "version": "v1.4", "md5": "endemic"},
        {"id": "1472940", "name": "hb_tb_defence_nerf_-OJIDmj.zip",
         "date": "1751866354", "version": "", "md5": "nerf"},
    ]}

    def titanbreak_records(self):
        known = ["1926232", "1936816", "1936819"]
        return {
            "base": {"gb_mod_id": "595757", "gb_file_id": "1936819",
                     "filename": "titanbreak-alldiff-new.7z", "md5": "base",
                     "gb_known_file_ids": known},
            "de": {"gb_mod_id": "595757", "gb_file_id": "1936816",
                   "filename": "titanbreak-de-compatpatch-alldiff.7z",
                   "md5": "de-old", "gb_known_file_ids": known},
            "endemic": {"gb_mod_id": "595757", "gb_file_id": "1926232",
                        "filename": "titanbreak-endemicdlc-alldiff.7z",
                        "md5": "endemic", "gb_known_file_ids": known},
        }

    def test_titanbreak_part_tracking_and_lineage(self):
        plan = build(self.titanbreak_records(), {"595757": {
            "fetched_at": 100, "profile": self.TITANBREAK_PAGE}}, {}, now=100)
        self.assertEqual(plan["items"]["base"]["status"], CURRENT)
        self.assertEqual(plan["items"]["endemic"]["status"], CURRENT)
        self.assertEqual(plan["items"]["de"]["status"], UPDATE)
        self.assertEqual(plan["items"]["de"]["file"]["id"], "1943214")
        self.assertEqual(plan["summary"]["updates"], 1)

        # older batches copied every file id onto the first payload's record
        records = self.titanbreak_records()
        records["base"]["gb_file_ids"] = ["1936819", "1936816", "1926232"]
        self.assertEqual(
            evaluate(records["base"], self.TITANBREAK_PAGE)[0], CURRENT)

        # v1.3 base was titanbreak-alldiff.7z; v1.4 re-uploaded it as -new
        known = ["1926232", "1926234"]
        base = {"gb_file_id": "1926234", "filename": "titanbreak-alldiff.7z",
                "md5": "old", "gb_known_file_ids": known}
        endemic = {"gb_file_id": "1926232",
                   "filename": "titanbreak-endemicdlc-alldiff.7z",
                   "md5": "endemic", "gb_known_file_ids": known}
        status, file, _ = evaluate(base, self.TITANBREAK_PAGE)
        self.assertEqual((status, file["id"]), (UPDATE, "1936819"))
        self.assertEqual(evaluate(endemic, self.TITANBREAK_PAGE)[0], CURRENT)

    def test_mod_set_resolve_and_compare(self):
        files = resolve_files(self.TITANBREAK_PAGE, [
            {"id": "1936819", "filename": "titanbreak-alldiff-new.7z"},
            {"id": "1936816", "filename": "titanbreak-de-compatpatch-alldiff.7z"},
            {"id": "1926232", "filename": "titanbreak-endemicdlc-alldiff.7z"},
        ])
        self.assertEqual([item["id"] for item in files],
                         ["1936819", "1943214", "1926232"])
        self.assertIsNone(resolve_files(
            self.TITANBREAK_PAGE, [{"id": "999", "filename": "gone.zip"}]))

        from dreamsort.gamebanana.profiles import compare, entry_from_record
        records = self.titanbreak_records()
        entries = [entry_from_record(records[key], True, index)
                   for index, key in enumerate(records)]
        installed = [{"record": records[key], "mod_id": key}
                     for key in ("de", "endemic", "base")]
        report = compare(entries, installed)
        self.assertEqual(len(report["matched"]), 3)
        self.assertEqual(report["mismatched"], [])
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["extra"], [])

    def test_mod_set_apply_queues_missing_parts_together(self):
        service = Mock()
        entries = [
            {"gb_mod_id": "595757", "gb_file_id": "1936819",
             "filename": "titanbreak-alldiff-new.7z",
             "page_url": "https://gamebanana.com/mods/595757"},
            {"gb_mod_id": "595757", "gb_file_id": "1936816",
             "filename": "titanbreak-de-compatpatch-alldiff.7z",
             "page_url": "https://gamebanana.com/mods/595757"},
            {"gb_mod_id": "739468", "gb_file_id": "1918342",
             "filename": "monster-health-bar-v51.zip",
             "page_url": "https://gamebanana.com/mods/739468"},
        ]
        view = SimpleNamespace(
            compare_mod_profile=lambda name: {
                "matched": [], "mismatched": [], "extra": [], "missing": entries},
            _reorder_container=lambda: None,
            _apply_manifest_load_order=lambda: None,
            _after_order_change=Mock(),
            window=lambda: SimpleNamespace(gb_service=service))
        DreamSortView.apply_mod_profile(view, "pack")
        calls = service.install_from_url.call_args_list
        self.assertEqual([call.args[0] for call in calls],
                         ["https://gamebanana.com/mods/595757",
                          "https://gamebanana.com/mods/739468"])
        first = calls[0].kwargs["context"]
        self.assertTrue(first["auto_confirm"])
        self.assertEqual([item["id"] for item in first["want_files"]],
                         ["1936819", "1936816"])

    def test_mod_set_apply_downloads_each_part_from_one_batch(self):
        service = GameBananaService()
        service._pump = Mock()
        profile = {"mod_id": "595757", "name": "Titanbreak",
                   "version": "v1.4", "files": [
                       {"id": "1936819", "name": "titanbreak-alldiff-new.7z",
                        "url": "https://example/base", "version": "v1.4"},
                       {"id": "1943214",
                        "name": "titanbreak-de-compatpatch-alldiff_03559.7z",
                        "url": "https://example/de", "version": "v1.4.1"},
                       {"id": "1926232",
                        "name": "titanbreak-endemicdlc-alldiff.7z",
                        "url": "https://example/endemic", "version": "v1.4"},
                   ]}
        with patch("dreamsort.gamebanana.service.config_path",
                   return_value=str(self.folder / "config.json")):
            service._on_profile(profile, context={
                "auto_confirm": True, "profile": "pack",
                "want_files": [
                    {"id": "1936819",
                     "filename": "titanbreak-alldiff-new.7z"},
                    {"id": "1936816",
                     "filename": "titanbreak-de-compatpatch-alldiff.7z"},
                    {"id": "1926232",
                     "filename": "titanbreak-endemicdlc-alldiff.7z"},
                ]})
        entries = service.entries()
        self.assertEqual([entry["file"]["id"] for entry in entries],
                         ["1936819", "1943214", "1926232"])
        self.assertEqual(len({entry["context"].get("batch_id")
                              for entry in entries}), 1)


if __name__ == "__main__":
    unittest.main()
