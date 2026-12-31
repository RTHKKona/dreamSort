import hashlib
import os
import pathlib
import tempfile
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

    def test_progress_reports_smoothed_speed(self):
        worker = DownloadWorker({
            "url": "https://example.com/archive.zip",
            "dest": "/tmp/archive.zip",
            "entry_id": 7,
            "label": "Example archive",
        })
        updates = []
        worker.progress.connect(updates.append)

        with patch("dreamsort.workers.download.time.monotonic",
                   side_effect=(1.0, 1.5, 2.0)):
            worker._emit_progress(100, 1000)
            worker._emit_progress(1100, 1000)
            worker._emit_progress(2100, 1000)

        self.assertEqual([update["speed"] for update in updates],
                         [0, 2000, 2000])


class DownloadWorkerShaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = os.path.join(self.tmp.name, "source.bin")
        with open(self.source, "wb") as handle:
            handle.write(b"dreamSort test payload")
        self.url = pathlib.Path(self.source).as_uri()

    def test_sha_payloads_and_portable_archive(self):
        digest = hashlib.sha256(b"dreamSort test payload").hexdigest()
        worker = DownloadWorker({
            "url": self.url,
            "dest": os.path.join(self.tmp.name, "out", "source.bin"),
            "expected_sha256": digest,
            "label": "payload",
        })
        done = []
        worker.finished.connect(done.append)
        worker.work()
        self.assertEqual(len(done), 1)
        self.assertTrue(os.path.exists(done[0]["dest"]))

        worker = DownloadWorker({
            "url": self.url,
            "dest": os.path.join(self.tmp.name, "bad", "source.bin"),
            "expected_sha256": "0" * 64,
            "label": "payload",
        })
        errors = []
        done = []
        worker.error.connect(errors.append)
        worker.finished.connect(done.append)
        worker.work()
        self.assertEqual(done, [])
        self.assertEqual(len(errors), 1)
        self.assertFalse(os.path.exists(
            os.path.join(self.tmp.name, "bad", "source.bin")))

        raw = os.path.join(self.tmp.name, "dreamSort-v7.4.9-windows-x64.exe")
        with open(raw, "wb") as handle:
            handle.write(b"MZ" + b"\0" * 128)
        url = pathlib.Path(raw).as_uri()
        out = os.path.join(self.tmp.name, "portable",
                           "dreamSort-v7.4.9-windows-x64-portable.7z")
        worker = DownloadWorker({
            "url": url,
            "dest": os.path.join(self.tmp.name, "portable",
                                 "dreamSort-v7.4.9-windows-x64.exe"),
            "name": "dreamSort-v7.4.9-windows-x64.exe",
            "portable": out,
            "label": "dreamSort portable",
        })
        done = []
        worker.finished.connect(done.append)
        worker.work()
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["dest"], out)
        self.assertEqual(done[0]["bundle_error"], "")
        self.assertTrue(os.path.exists(out))
        self.assertFalse(os.path.exists(os.path.join(
            self.tmp.name, "portable", "dreamSort-v7.4.9-windows-x64.exe")))


if __name__ == "__main__":
    unittest.main()