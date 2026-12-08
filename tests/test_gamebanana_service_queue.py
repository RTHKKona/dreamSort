import os
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication

from dreamsort.gamebanana.service import GameBananaService


class QueueTestBase(unittest.TestCase):
    # shared fixture only, so subclasses do not rerun each other's tests

    def setUp(self):
        self.app = QCoreApplication.instance() or QCoreApplication([])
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
    def test_held_entries_wait_until_started(self):
        self._enqueue("1", hold=True)
        self._enqueue("2", hold=True)
        self.assertEqual(self.service.waiting_count(), 2)
        self.assertTrue(self.service.has_active_file("1"))

        self.service.start_waiting()

        self.assertEqual(self.service.waiting_count(), 0)
        self.assertEqual(
            [entry["status"] for entry in self.service.entries()],
            ["queued", "queued"])

    def test_normal_entries_are_not_held(self):
        self._enqueue("1", hold=False)
        self.assertEqual(self.service.waiting_count(), 0)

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
        self.app = QCoreApplication.instance() or QCoreApplication([])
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


if __name__ == "__main__":
    unittest.main()
