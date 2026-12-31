import os
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort.gamebanana.service import GameBananaService


class QueueTestBase(unittest.TestCase):
    # shared fixture only, so subclasses do not rerun each other's tests

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.service = GameBananaService()
        self.service._pump = Mock()

    def _enqueue(self, file_id, hold):
        pending = {
            "profile": {"name": "Mod", "mod_id": "1"},
            "file": {"id": file_id, "name": "a%s.zip" % file_id,
                     "url": "http://localhost/x", "size": 1},
            "context": {"hold": True} if hold else None,
        }
        self.service._start_download(pending)


class HeldQueueTests(QueueTestBase):
    def test_held_and_normal_queue_entries(self):
        self._enqueue("0", hold=False)
        self.assertEqual(self.service.waiting_count(), 0)
        self.service = GameBananaService()
        self.service._pump = Mock()
        self._enqueue("1", hold=True)
        self._enqueue("2", hold=True)
        self.assertEqual(self.service.waiting_count(), 2)
        self.assertTrue(self.service.has_active_file("1"))

        self.service.start_waiting()

        self.assertEqual(self.service.waiting_count(), 0)
        self.assertEqual(
            [entry["status"] for entry in self.service.entries()],
            ["queued", "queued"])

    def test_waiting_entry_can_be_canceled(self):
        self._enqueue("1", hold=True)
        entry_id = self.service.entries()[0]["id"]
        self.service.cancel_download(entry_id)
        self.assertEqual(self.service.waiting_count(), 0)
        self.assertFalse(self.service.has_active_file("1"))

    def test_proceed_uses_the_given_pending_request(self):
        first = {"profile": {"name": "A"}, "file": {"id": "1", "name": "a.zip",
                 "url": "u"}, "context": {"hold": True}}
        second = {"profile": {"name": "B"}, "file": {"id": "2", "name": "b.zip",
                  "url": "u"}, "context": {"hold": True}}
        self.service._pending = second
        self.service.proceed_download(first)
        self.assertEqual(self.service.entries()[0]["label"], "A")
        self.assertIs(self.service._pending, second)


class RemoveTests(QueueTestBase):
    def test_remove_drops_waiting_and_finished_but_not_running(self):
        self._enqueue("1", hold=True)
        self._enqueue("2", hold=True)
        first, second = [entry["id"] for entry in self.service.entries()]
        self.assertTrue(self.service.remove_download(first))
        self.assertEqual(self.service.waiting_count(), 1)

        self.service.entries()[0]["status"] = "downloading"
        self.assertFalse(self.service.remove_download(second))
        self.assertEqual(len(self.service.entries()), 1)

        self.service.entries()[0]["status"] = "error"
        self.assertTrue(self.service.remove_download(second))
        self.assertEqual(self.service.entries(), [])


class CatalogBatchTests(unittest.TestCase):
    # several files of one mod must not install as separate mods

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.service = GameBananaService()
        self.service._pump = Mock()
        self.pumped = []
        self.emitted = []
        self.service.archive_ready.connect(self.emitted.append)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)

    def test_selection_becomes_one_held_batch_with_retained_names(self):
        files = [{"id": str(index), "name": name, "size": 1, "md5": "",
                  "date": "", "url": "https://example/%d" % index}
                 for index, name in enumerate(
                     ("main.zip", "monsters.zip", "layout.zip"))]
        profile = {"mod_id": "737441", "name": "HD Project", "files": files}
        with patch("dreamsort.gamebanana.service.config_path",
                   return_value=os.path.join(self.temporary.name,
                                             "config.json")):
            self.service._on_catalog_profile(profile,
                                             [f["id"] for f in files])

        entries = self.service.entries()
        self.assertEqual(len(entries), 3)
        self.assertTrue(all(entry["status"] == "waiting" for entry in entries))
        # every row keeps its own GameBanana file name
        for name in ("main.zip", "monsters.zip", "layout.zip"):
            self.assertTrue(
                any(entry["label"].endswith(name) for entry in entries))
        # nothing reaches the installer until the whole batch is in
        self.assertEqual(self.emitted, [])
        for entry in entries:
            self.service._on_download_done({
                "dest": entry["dest"], "job": {
                    "profile": entry["profile"], "file": entry["file"],
                    "context": entry["context"], "entry_id": entry["id"]}})
        self.assertEqual(len(self.emitted), 1)
        self.assertEqual(len(self.emitted[0]["batch_payloads"]), 3)

    def test_update_batch_keeps_each_file_name_without_catalog_flag(self):
        files = [{"id": str(index), "name": name, "size": 1, "md5": "",
                  "date": "", "url": "https://example/%d" % index}
                 for index, name in enumerate(
                     ("combat_cross_v1e.zip",
                      "mhgu_de_experimental-compatibility-patch_alpha01.zip"))]
        profile = {"mod_id": "752694",
                   "name": "New Weapon Type: Combat Cross", "files": files}
        with patch("dreamsort.gamebanana.service.config_path",
                   return_value=os.path.join(self.temporary.name,
                                             "config.json")):
            self.service.proceed_download({
                "profile": profile, "file": files[0], "files": files,
                "context": {"update_mod_id": "combat-cross"}})
        entries = self.service.entries()
        self.assertEqual(
            [entry["label"] for entry in entries],
            ["New Weapon Type: Combat Cross - combat_cross_v1e.zip",
             "New Weapon Type: Combat Cross - "
             "mhgu_de_experimental-compatibility-patch_alpha01.zip"])
        self.assertTrue(all(entry["context"].get("batch_id")
                            for entry in entries))


class ProgressSpeedTests(unittest.TestCase):
    def test_progress_stores_speed_with_timestamp(self):
        self.app = QApplication.instance() or QApplication([])
        service = GameBananaService()
        service._queue = [{"id": 5, "status": "downloading", "received": 0,
                           "total": 0, "text": "", "label": "x"}]
        service._on_download_progress({
            "entry_id": 5, "received": 50, "total": 100, "speed": 4096,
            "text": "x"})
        entry = service.entries()[0]
        self.assertEqual(entry["received"], 50)
        self.assertEqual(entry["speed"], 4096)
        self.assertIsNotNone(entry["speed_at"])


class SaveAssetTests(unittest.TestCase):
    # GitHub app builds and installers are downloaded only

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.service = GameBananaService()
        self.service._pump = Mock()
        self.emitted = []
        self.failed = []
        self.service.archive_ready.connect(self.emitted.append)
        self.service.failed.connect(self.failed.append)

    def test_portable_save_success_failure_and_archive_record(self):
        with patch("dreamsort.gamebanana.service.config_path",
                   return_value=os.path.join(tempfile.gettempdir(),
                                             "ds-config.json")):
            self.service.save_asset(
                "https://example.invalid/dreamSort.exe",
                "dreamSort-v7.4.9-windows-x64.exe", 54_000_000,
                sha256="a" * 64, label="dreamSort v7.4.9 — Portable folder (.7z)",
                portable="dreamSort-v7.4.9-windows-x64-portable.7z",
                context={"hold": True})
        entry = self.service.entries()[0]
        self.assertEqual(entry["status"], "waiting")
        self.assertTrue(entry["context"]["save_only"])
        self.assertEqual(entry["file"]["sha256"], "a" * 64)
        self.assertTrue(entry["portable_dest"].endswith("-portable.7z"))

        dest = os.path.join(tempfile.gettempdir(), "ds-portable-test.7z")
        self.service._on_download_done({"dest": dest, "job": {
            "profile": entry["profile"], "file": entry["file"],
            "context": entry["context"], "entry_id": entry["id"]}})
        entry = self.service.entries()[0]
        self.assertEqual(entry["status"], "ready")
        self.assertEqual(entry["dest"], dest)
        self.assertEqual(self.emitted, [])
        self.assertEqual(self.failed, [])

        self.service = GameBananaService()
        self.service._pump = Mock()
        self.emitted = []
        self.failed = []
        self.service.archive_ready.connect(self.emitted.append)
        self.service.failed.connect(self.failed.append)
        with patch("dreamsort.gamebanana.service.config_path",
                   return_value=os.path.join(tempfile.gettempdir(),
                                             "ds-config.json")):
            self.service.save_asset(
                "https://example.invalid/dreamSort.exe", "dreamSort.exe",
                10, label="dreamSort portable", portable="dreamSort-portable.7z")
        entry = self.service.entries()[0]
        raw = os.path.join(tempfile.gettempdir(), "dreamSort.exe")
        self.service._on_download_done({
            "dest": raw, "bundle_error": "disk full", "job": {
                "profile": entry["profile"], "file": entry["file"],
                "context": entry["context"], "entry_id": entry["id"]}})
        entry = self.service.entries()[0]
        self.assertEqual(entry["status"], "ready")
        self.assertEqual(entry["dest"], raw)
        self.assertTrue(any("portable archive" in message.lower()
                            for message in self.failed))

        self.service = GameBananaService()
        self.service._pump = Mock()
        with patch("dreamsort.gamebanana.service.config_path",
                   return_value=os.path.join(tempfile.gettempdir(),
                                             "ds-config.json")):
            self.service.install_archive(
                "https://example.invalid/all-in-one.zip", "all-in-one.zip",
                123, sha256="b" * 64, context={"hold": True}, record={"github": {
                    "owner": "Scrimas", "repo": "MHGU-Definitive-Edition"}},
                profile={"name": "MHGU Definitive Edition", "version": "v6.0.0"})
        entry = self.service.entries()[0]
        self.assertEqual(entry["status"], "waiting")
        self.assertEqual(entry["file"]["sha256"], "b" * 64)
        self.assertEqual(entry["record"]["github"]["owner"], "Scrimas")


if __name__ == "__main__":
    unittest.main()
