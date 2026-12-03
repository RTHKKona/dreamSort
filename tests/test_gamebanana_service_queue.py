import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication

from dreamsort.gamebanana.service import GameBananaService


class HeldQueueTests(unittest.TestCase):
    def setUp(self):
        self.app = QCoreApplication.instance() or QCoreApplication([])
        self.service = GameBananaService()
        self.pumped = []
        self.service._pump = lambda: self.pumped.append(True)

    def _enqueue(self, file_id, hold):
        pending = {
            "profile": {"name": "Mod", "mod_id": "1"},
            "file": {"id": file_id, "name": "a%s.zip" % file_id,
                     "url": "http://localhost/x", "size": 1},
            "context": {"hold": True} if hold else None,
        }
        self.service._start_download(pending)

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


if __name__ == "__main__":
    unittest.main()


class RemoveTests(HeldQueueTests):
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
