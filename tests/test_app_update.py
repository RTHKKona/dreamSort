import atexit
import hashlib
import os
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from dreamsort.app_update import download, feed, helper, settings, swap
from dreamsort.app_update import version as version_mod

# keep every updater write inside a throwaway root, never next to an install
_ROOT = os.environ.setdefault("DREAMSORT_UPDATE_ROOT", tempfile.mkdtemp())
atexit.register(shutil.rmtree, _ROOT, True)


class VersionTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(version_mod.parse_version("v7.4.0"), (7, 4, 0))
        self.assertEqual(version_mod.parse_version("7.4.1"), (7, 4, 1))
        for bad in ("v7.4", "7", "v7.4.0-build.1", "nope"):
            with self.assertRaises(version_mod.VersionError):
                version_mod.parse_version(bad)

    def test_stable_tag(self):
        self.assertTrue(version_mod.is_stable_tag("v7.4.0"))
        self.assertFalse(version_mod.is_stable_tag("v7.4.0-build.12"))
        self.assertFalse(version_mod.is_stable_tag(""))

    def test_compare(self):
        self.assertEqual(version_mod.compare("v7.3.9", "v7.4.0"), -1)
        self.assertEqual(version_mod.compare((7, 4, 0), "v7.4.0"), 0)
        self.assertEqual(version_mod.compare("v7.5.0", "v7.4.0"), 1)

    def test_is_newer_against_current(self):
        # the release job bumps VERSION before the tests run, so pin it here
        with patch.object(version_mod, "VERSION", "v7.4.0"):
            self.assertTrue(version_mod.is_newer("v7.4.1"))
            self.assertFalse(version_mod.is_newer("v7.3.0"))
            self.assertFalse(version_mod.is_newer("v7.4.0"))
            self.assertFalse(version_mod.is_newer("not-a-version"))


class FeedTests(unittest.TestCase):
    def _release(self, tag="v7.4.1", assets=None):
        return {
            "tag": tag,
            "html_url": "https://example/release",
            "published_at": "2026-12-08",
            "assets": assets if assets is not None else [
                {"name": "dreamSort-v7.4.1-windows-x64.exe",
                 "url": "https://example/a.exe", "size": 10,
                 "digest": "sha256:abc"},
                {"name": "SHA256SUMS.txt",
                 "url": "https://example/sums", "size": 5},
            ],
        }

    def test_pick_asset_windows(self):
        with patch.object(feed, "platform_key", return_value="windows-x64"), \
                patch.object(feed, "_wanted_extension", return_value=".exe"):
            asset = feed.pick_asset(self._release()["assets"])
        self.assertEqual(asset["name"],
                         "dreamSort-v7.4.1-windows-x64.exe")

    def test_pick_asset_linux_and_mac(self):
        assets = [
            {"name": "dreamSort-v7.4.1-linux-x64.tar.gz", "url": "l"},
            {"name": "dreamSort-v7.4.1-macos-x64.zip", "url": "m"},
        ]
        with patch.object(feed, "platform_key", return_value="linux-x64"), \
                patch.object(feed, "_wanted_extension",
                             return_value=".tar.gz"):
            self.assertTrue(feed.pick_asset(assets)["name"].endswith(
                "tar.gz"))
        with patch.object(feed, "platform_key", return_value="macos-x64"), \
                patch.object(feed, "_wanted_extension", return_value=".zip"):
            self.assertTrue(feed.pick_asset(assets)["name"].endswith(".zip"))

    def test_digest_hex(self):
        self.assertEqual(
            feed._digest_hex({"digest": "sha256:ABCDEF"}), "abcdef")
        self.assertEqual(feed._digest_hex({"digest": ""}), "")

    def test_evaluate_accepts_stable_newer(self):
        with patch.object(feed, "platform_key", return_value="windows-x64"), \
                patch.object(feed, "_wanted_extension", return_value=".exe"):
            info = feed.evaluate(self._release(), (7, 4, 0))
        self.assertIsNotNone(info)
        self.assertEqual(info.tag, "v7.4.1")
        self.assertEqual(info.sha256, "abc")
        self.assertEqual(info.sums_url, "https://example/sums")

    def test_prefers_browser_download_url(self):
        # api asset urls need an Accept header; BITS and curl cannot send one
        assets = [{"name": "dreamSort-v7.4.1-windows-x64.exe",
                   "url": "https://api/asset/1",
                   "browser_download_url": "https://example/dl/a.exe",
                   "size": 10, "digest": "sha256:abc"},
                  {"name": "SHA256SUMS.txt",
                   "browser_download_url": "https://example/dl/sums"}]
        with patch.object(feed, "platform_key", return_value="windows-x64"), \
                patch.object(feed, "_wanted_extension", return_value=".exe"):
            info = feed.evaluate(self._release(assets=assets), (7, 4, 0))
        self.assertEqual(info.url, "https://example/dl/a.exe")
        self.assertEqual(info.sums_url, "https://example/dl/sums")

    def test_evaluate_rejects(self):
        release = self._release()
        with patch.object(feed, "platform_key", return_value="windows-x64"), \
                patch.object(feed, "_wanted_extension", return_value=".exe"):
            self.assertIsNone(
                feed.evaluate(self._release(tag="v7.4.0"), (7, 4, 0)))
            self.assertIsNone(
                feed.evaluate(self._release(tag="v7.4.1-build.1"),
                              (7, 4, 0)))
            self.assertIsNone(
                feed.evaluate(release, (7, 4, 0), skipped="v7.4.1"))
            no_assets = self._release(assets=[])
            self.assertIsNone(feed.evaluate(no_assets, (7, 4, 0)))


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp, True)

    def _file(self, body=b"hello"):
        path = os.path.join(self.temp, "payload.bin")
        with open(path, "wb") as handle:
            handle.write(body)
        return path

    def test_verify_file(self):
        body = b"hello world"
        path = self._file(body)
        expected = hashlib.sha256(body).hexdigest()
        self.assertEqual(
            download.verify_file(path, expected, len(body)), expected)
        with self.assertRaises(download.UpdateVerificationError):
            download.verify_file(path, "0" * 64)
        with self.assertRaises(download.UpdateVerificationError):
            download.verify_file(path, expected, len(body) + 1)

    def test_checksum_from_sums(self):
        body = "deadbeef  dreamSort-v7.4.1-windows-x64.exe\n" \
               "cafef00d  other.txt\n"
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = body.encode()
        with patch("urllib.request.urlopen", return_value=response):
            hexed = download._checksum_from_sums(
                "https://example/sums",
                "dreamSort-v7.4.1-windows-x64.exe")
        self.assertEqual(hexed, "deadbeef")

    class _FakeResponse:
        def __init__(self, body):
            self._body = body
            self._at = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, chunk):
            part = self._body[self._at:self._at + chunk]
            self._at += len(part)
            return part

    def test_download_asset_flow(self):
        body = b"x" * 1000
        info = feed.UpdateInfo(
            tag="v7.4.1", asset_name="dreamSort-v7.4.1-windows-x64.exe",
            url="https://example/a", size=len(body),
            sha256=hashlib.sha256(body).hexdigest(), html_url="",
            published_at="")
        with patch("urllib.request.urlopen",
                   return_value=self._FakeResponse(body)):
            dest = download.download_asset(
                info, dest_dir=self.temp, backend="urllib")
        self.assertTrue(os.path.exists(dest))
        with open(dest, "rb") as handle:
            self.assertEqual(handle.read(), body)

    def test_download_refuses_without_checksum(self):
        info = feed.UpdateInfo(
            tag="v7.4.1", asset_name="a", url="u", size=1, sha256="",
            html_url="", published_at="")
        with self.assertRaises(download.UpdateVerificationError):
            download.download_asset(info, dest_dir=self.temp)


class SwapTests(unittest.TestCase):
    def test_helper_args(self):
        exe = os.path.join(tempfile.gettempdir(), "dreamSort.exe")
        payload = os.path.join(tempfile.gettempdir(), "payload.exe")
        with patch.object(sys, "executable", exe):
            args = swap._helper_args(payload, "windows-x64")
        self.assertEqual(args[0], exe)
        self.assertIn("--apply-update", args)
        self.assertEqual(args[args.index("--platform") + 1], "windows-x64")
        self.assertEqual(args[args.index("--target") + 1],
                         os.path.abspath(exe))
        self.assertEqual(args[args.index("--payload") + 1],
                         os.path.abspath(payload))

    def test_linux_extraction(self):
        temp = tempfile.mkdtemp()
        archive_path = os.path.join(temp, "a.tar.gz")
        with tarfile.open(archive_path, "w:gz") as archive:
            binary = os.path.join(temp, "binary-src")
            with open(binary, "wb") as handle:
                handle.write(b"bin")
            archive.add(binary, arcname="dreamSort-v7.4.1-linux-x64")
        out = swap._extract_linux_binary(archive_path, temp)
        self.assertTrue(os.path.exists(out))
        self.assertTrue(os.access(out, os.X_OK))


class HelperArgsTests(unittest.TestCase):
    def test_parse_args(self):
        values = helper._parse_args([
            "--apply-update", "--pid", "123", "--target", "C:\\t.exe",
            "--payload", "C:\\p.exe", "--platform", "windows-x64"])
        self.assertEqual(values["pid"], 123)
        self.assertEqual(values["target"], "C:\\t.exe")
        self.assertEqual(values["platform"], "windows-x64")

    def test_parse_args_missing(self):
        with self.assertRaises(ValueError):
            helper._parse_args(["--pid", "1"])


class SettingsTests(unittest.TestCase):
    def test_defaults_merge(self):
        with patch("dreamsort.app_update.settings.read_config",
                   return_value={"app_update": {"check": False}}):
            prefs = settings.load_settings()
        self.assertFalse(prefs["check"])
        self.assertEqual(prefs["last_check"], 0)
        self.assertEqual(prefs["skipped_version"], "")


if __name__ == "__main__":
    unittest.main()
