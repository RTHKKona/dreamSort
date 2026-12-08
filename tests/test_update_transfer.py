import atexit
import hashlib
import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

from dreamsort.app_update import bits, curl, download, feed, jobs, settings
from dreamsort.app_update import transfer

# every updater artifact goes to a throwaway root, so a test run can never
# touch an install's cache, ledger, or BITS queue
_ROOT = os.environ.setdefault("DREAMSORT_UPDATE_ROOT", tempfile.mkdtemp())
atexit.register(shutil.rmtree, _ROOT, True)


def _isolate(test):
    # per-test root: one case cannot see another's ledger, .part, or BITS job
    test.root = tempfile.mkdtemp()
    env = patch.dict(os.environ, {"DREAMSORT_UPDATE_ROOT": test.root})
    env.start()
    test.addCleanup(env.stop)
    test.addCleanup(shutil.rmtree, test.root, True)


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = self.server.payload
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class _Server:
    def __init__(self, payload):
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.payload = payload
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()

    @property
    def url(self):
        return "http://127.0.0.1:%d/payload.bin" % self.httpd.server_port

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class CandidateTests(unittest.TestCase):
    def test_env_override_single_backend(self):
        with patch.dict(os.environ, {transfer.ENV: "urllib"}):
            self.assertEqual(transfer.candidates(), ("urllib",))

    def test_auto_keeps_full_chain(self):
        with patch.dict(os.environ, {transfer.ENV: ""}), \
                patch.object(settings, "read_config",
                             return_value={"app_update": {"backend": "auto"}}):
            self.assertEqual(transfer.candidates(), transfer.ORDER)

    def test_config_backend_honoured(self):
        with patch.dict(os.environ, {transfer.ENV: ""}), \
                patch.object(settings, "read_config",
                             return_value={"app_update": {"backend": "bits"}}):
            # an explicit pick never removes the fallbacks behind it
            self.assertEqual(transfer.candidates(),
                             ("bits", "curl", "urllib"))


class JobLedgerTests(unittest.TestCase):
    def setUp(self):
        _isolate(self)

    def test_round_trip(self):
        jobs.remember("v7.4.1", "u", "AB", "d")
        entry = jobs.peek("v7.4.1")
        self.assertEqual(entry["sha256"], "ab")
        self.assertTrue(jobs.matches("v7.4.1", "u", "ab"))
        self.assertFalse(jobs.matches("v7.4.1", "other", "ab"))
        jobs.clear("v7.4.1")
        self.assertEqual(jobs.peek("v7.4.1"), {})

    def test_corrupt_ledger_is_ignored(self):
        ledger = settings.job_file()
        os.makedirs(os.path.dirname(ledger), exist_ok=True)
        with open(ledger, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        self.assertEqual(jobs.load(), {})
        jobs.remember("v7.4.1", "u", "ab", "d")
        with open(ledger, "r", encoding="utf-8") as handle:
            self.assertIn("v7.4.1", json.load(handle))


class CurlBackendTests(unittest.TestCase):
    def setUp(self):
        if not curl.available():
            self.skipTest("curl not installed")
        _isolate(self)
        self.temp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp, True)

    def _info(self, url, body):
        return feed.UpdateInfo(
            tag="v7.4.1", asset_name="dreamSort-v7.4.1-windows-x64.exe",
            url=url, size=len(body),
            sha256=hashlib.sha256(body).hexdigest(), html_url="",
            published_at="")

    def test_download_and_verify(self):
        body = b"y" * 4096
        server = _Server(body)
        self.addCleanup(server.close)
        dest = download.download_asset(
            self._info(server.url, body), dest_dir=self.temp, backend="curl")
        with open(dest, "rb") as handle:
            self.assertEqual(handle.read(), body)
        self.assertEqual(jobs.peek("v7.4.1"), {})

    def test_resume_discards_foreign_part(self):
        # a part file the ledger never vouched for must not be continued
        body = b"z" * 2048
        server = _Server(body)
        self.addCleanup(server.close)
        part = os.path.join(self.temp,
                            "dreamSort-v7.4.1-windows-x64.exe.part")
        with open(part, "wb") as handle:
            handle.write(b"junk")
        dest = download.download_asset(
            self._info(server.url, body), dest_dir=self.temp, backend="curl")
        with open(dest, "rb") as handle:
            self.assertEqual(handle.read(), body)

    def test_hash_mismatch_fails_closed(self):
        body = b"w" * 1024
        server = _Server(b"different")
        self.addCleanup(server.close)
        with self.assertRaises(download.UpdateVerificationError):
            download.download_asset(
                self._info(server.url, body), dest_dir=self.temp,
                backend="curl")

    def test_progress_reports_size(self):
        body = b"q" * 8192
        server = _Server(body)
        self.addCleanup(server.close)
        seen = []
        download.download_asset(
            self._info(server.url, body), dest_dir=self.temp, backend="curl",
            progress=lambda got, total: seen.append((got, total)))
        self.assertTrue(seen)
        self.assertEqual(seen[-1][1], len(body))


class IsolationTests(unittest.TestCase):
    def setUp(self):
        _isolate(self)

    def test_artifacts_stay_out_of_the_install(self):
        self.assertTrue(settings.state_dir().startswith(self.root))
        self.assertTrue(settings.cache_dir().startswith(self.root))
        self.assertTrue(settings.job_file().startswith(self.root))
        self.assertNotEqual(settings.state_dir(), settings.app_dir())

    def test_bits_job_name_is_scoped_to_the_root(self):
        # two copies on one machine must never share a BITS queue entry
        with patch.dict(os.environ, {"DREAMSORT_UPDATE_ROOT": "/other/root"}):
            other = bits._job_name("payload.part")
        self.assertNotEqual(other, bits._job_name("payload.part"))
        self.assertLessEqual(len(bits._job_name("payload.part")), 60)


class BitsBackendTests(unittest.TestCase):
    def test_available_is_cheap_bool(self):
        self.assertIsInstance(bits.available(), bool)

    def test_bridge_asks_for_foreground(self):
        # idle-priority BITS would be slower than urllib; never let that slip
        self.assertIn("-Priority Foreground", bits.SCRIPT)
        self.assertIn("Complete-BitsTransfer", bits.SCRIPT)


if __name__ == "__main__":
    unittest.main()
