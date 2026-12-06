import unittest
from unittest.mock import patch

from dreamsort.workers.download import DownloadWorker


class DownloadWorkerTests(unittest.TestCase):
    def test_progress_emission_is_throttled_and_final_update_is_forced(self):
        worker = DownloadWorker({
            "url": "https://example.com/archive.zip",
            "dest": "/tmp/archive.zip",
            "entry_id": 7,
            "label": "Example archive",
        })
        updates = []
        worker.progress.connect(updates.append)

        with patch("dreamsort.workers.download.time.monotonic",
                   side_effect=(1.0, 1.05, 1.11, 1.12)):
            worker._emit_progress(10, 100)
            worker._emit_progress(20, 100)
            worker._emit_progress(30, 100)
            worker._emit_progress(100, 100, force=True)

        self.assertEqual([update["received"] for update in updates],
                         [10, 30, 100])
        self.assertTrue(all(update["entry_id"] == 7 for update in updates))


if __name__ == "__main__":
    unittest.main()
