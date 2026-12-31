# updater helpers, swap flow, and restart prompt tests

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
import atexit
import hashlib
import shutil
import sys
import tempfile
import unittest

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

from dreamsort import main as app_main
from dreamsort import restart
from dreamsort.app_update import download, feed, helper, settings, swap, transfer
from dreamsort.app_update import version as version_mod
from dreamsort.ui import dialogs
from dreamsort.ui import main_window as mw

# keep every updater write inside a throwaway root, never next to an install
_ROOT = os.environ.setdefault("DREAMSORT_UPDATE_ROOT", tempfile.mkdtemp())
atexit.register(shutil.rmtree, _ROOT, True)


class TransferTests(unittest.TestCase):
    def test_load_returns_real_backends(self):
        self.assertEqual(transfer._load("bits").__name__,
                         "dreamsort.app_update.bits")
        self.assertEqual(transfer._load("curl").__name__,
                         "dreamsort.app_update.curl")
        self.assertEqual(transfer._load("urllib").__name__,
                         "dreamsort.app_update.urllib_backend")

    def test_fetch_skips_missing_backend_module(self):
        seen = []

        class FakeBackend:
            @staticmethod
            def available():
                return True

            @staticmethod
            def download(url, part, total=0, progress=None,
                         cancel_event=None, resume=False):
                seen.append(url)
                return part

        def load(name):
            if name == "bits":
                raise ImportError("No module named 'dreamsort.app_update.bits'")
            return FakeBackend

        with patch.object(transfer, "_load", side_effect=load), \
                patch.object(transfer, "candidates",
                             return_value=["bits", "urllib"]):
            result = transfer.fetch("https://example/a", "part.bin")
        self.assertEqual(result, "part.bin")
        self.assertEqual(seen, ["https://example/a"])

    def test_fetch_fails_cleanly_when_no_backend_loads(self):
        with patch.object(transfer, "_load", side_effect=ImportError("x")), \
                patch.object(transfer, "candidates",
                             return_value=["bits", "curl", "urllib"]):
            with self.assertRaises(transfer.TransferError):
                transfer.fetch("https://example/a", "part.bin")


class VersionTests(unittest.TestCase):
    def test_version_helpers(self):
        self.assertEqual(version_mod.parse_version("v7.4.0"), (7, 4, 0))
        self.assertEqual(version_mod.parse_version("7.4.1"), (7, 4, 1))
        for bad in ("v7.4", "7", "v7.4.0-build.1", "nope"):
            with self.subTest(parse=bad):
                with self.assertRaises(version_mod.VersionError):
                    version_mod.parse_version(bad)

        self.assertTrue(version_mod.is_stable_tag("v7.4.0"))
        self.assertFalse(version_mod.is_stable_tag("v7.4.0-build.12"))
        self.assertFalse(version_mod.is_stable_tag(""))

        self.assertEqual(version_mod.compare("v7.3.9", "v7.4.0"), -1)
        self.assertEqual(version_mod.compare((7, 4, 0), "v7.4.0"), 0)
        self.assertEqual(version_mod.compare("v7.5.0", "v7.4.0"), 1)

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
                {"name": "dreamSort-7.4.1-arm64.exe",
                 "url": "https://example/arm.exe", "size": 10,
                 "digest": "sha256:def"},
                {"name": "dreamSort-7.4.1-x86_64.exe",
                 "url": "https://example/a.exe", "size": 10,
                 "digest": "sha256:abc"},
                {"name": "SHA256SUMS",
                 "url": "https://example/sums", "size": 5},
            ],
        }

    def test_pick_asset_by_platform(self):
        names = ["dreamSort-7.4.1-arm64.AppImage", "dreamSort-7.4.1-arm64.exe",
                 "dreamSort-7.4.1-x86_64.AppImage",
                 "dreamSort-7.4.1-x86_64.exe", "SHA256SUMS",
                 "SHA256SUMS-7.4.1"]
        assets = [{"name": name} for name in names]
        for system, machine, wanted in (
                ("win32", "AMD64", "dreamSort-7.4.1-x86_64.exe"),
                ("win32", "ARM64", "dreamSort-7.4.1-arm64.exe"),
                ("linux", "x86_64", "dreamSort-7.4.1-x86_64.AppImage"),
                ("linux", "aarch64", "dreamSort-7.4.1-arm64.AppImage")):
            with self.subTest(system=system, machine=machine), \
                    patch.object(sys, "platform", system), \
                    patch("platform.machine", return_value=machine):
                self.assertEqual(feed.pick_asset(assets)["name"], wanted)
                self.assertIsNone(feed.pick_asset([{"name": "SHA256SUMS"}]))
        with patch.object(sys, "platform", "darwin"), \
                self.assertRaises(version_mod.VersionError):
            feed.pick_asset(assets)

    def test_evaluate_release_accepts_and_rejects(self):
        self.assertEqual(
            feed._digest_hex({"digest": "sha256:ABCDEF"}), "abcdef")
        self.assertEqual(feed._digest_hex({"digest": ""}), "")
        with patch.object(feed, "platform_key", return_value="-x86_64.exe"):
            info = feed.evaluate(self._release(), (7, 4, 0))
            self.assertIsNotNone(info)
            self.assertEqual(info.tag, "v7.4.1")
            self.assertEqual(info.sha256, "abc")
            self.assertEqual(info.sums_url, "https://example/sums")

            # api asset urls need an Accept header; BITS and curl cannot send one
            assets = [{"name": "dreamSort-7.4.1-x86_64.exe",
                       "url": "https://api/asset/1",
                       "browser_download_url": "https://example/dl/a.exe",
                       "size": 10, "digest": "sha256:abc"},
                      {"name": "SHA256SUMS",
                       "browser_download_url": "https://example/dl/sums"}]
            info = feed.evaluate(self._release(assets=assets), (7, 4, 0))
            self.assertEqual(info.url, "https://example/dl/a.exe")
            self.assertEqual(info.sums_url, "https://example/dl/sums")

            release = self._release()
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

    def test_verify_file_and_refuse_missing_checksum(self):
        body = b"hello world"
        path = self._file(body)
        expected = hashlib.sha256(body).hexdigest()
        self.assertEqual(
            download.verify_file(path, expected, len(body)), expected)
        with self.assertRaises(download.UpdateVerificationError):
            download.verify_file(path, "0" * 64)
        with self.assertRaises(download.UpdateVerificationError):
            download.verify_file(path, expected, len(body) + 1)
        info = feed.UpdateInfo(
            tag="v7.4.1", asset_name="a", url="u", size=1, sha256="",
            html_url="", published_at="")
        with self.assertRaises(download.UpdateVerificationError):
            download.download_asset(info, dest_dir=self.temp)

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

    def test_checksum_and_download_asset_flow(self):
        body_text = "deadbeef  dreamSort-v7.4.1-windows-x64.exe\n" \
                    "cafef00d  other.txt\n"
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = body_text.encode()
        with patch("urllib.request.urlopen", return_value=response):
            hexed = download._checksum_from_sums(
                "https://example/sums",
                "dreamSort-v7.4.1-windows-x64.exe")
        self.assertEqual(hexed, "deadbeef")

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


class SwapTests(unittest.TestCase):
    def test_helper_args_and_linux_raw_staging(self):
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

        temp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, temp, True)
        payload_path = os.path.join(temp, "linux.bin")
        with open(payload_path, "wb") as handle:
            handle.write(b"\x7fELF" + b"bin")
        target = os.path.join(temp, "dreamSort-linux-x64")
        staged = swap._stage_linux_binary(payload_path, target)
        self.assertTrue(staged.endswith(".download"))
        with open(staged, "rb") as handle:
            self.assertEqual(handle.read(), b"\x7fELFbin")
        self.assertTrue(os.access(staged, os.X_OK))

        bad = os.path.join(temp, "bad.bin")
        with open(bad, "wb") as handle:
            handle.write(b"not an elf")
        with self.assertRaises(swap.UpdateSwapError):
            swap._stage_linux_binary(bad, target)
        self.assertFalse(os.path.exists(target + ".download"))

    def test_apply_linux_replaces_binary_and_relaunches(self):
        temp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, temp, True)
        payload = os.path.join(temp, "linux-update")
        with open(payload, "wb") as handle:
            handle.write(b"\x7fELFnew-binary")
        target = os.path.join(temp, "dreamSort")
        with open(target, "wb") as handle:
            handle.write(b"old")
        with patch.object(swap, "target_path", return_value=target), \
                patch.object(swap.os, "execv") as execv:
            swap._apply_linux(payload)
        with open(target, "rb") as handle:
            self.assertEqual(handle.read(), b"\x7fELFnew-binary")
        execv.assert_called_once_with(target, [target])
        self.assertFalse(os.path.exists(payload))
        self.assertFalse(os.path.exists(target + ".download"))


class HelperArgsTests(unittest.TestCase):
    def test_parse_args_and_missing(self):
        values = helper._parse_args([
            "--apply-update", "--pid", "123", "--target", "C:\\t.exe",
            "--payload", "C:\\p.exe", "--platform", "windows-x64"])
        self.assertEqual(values["pid"], 123)
        self.assertEqual(values["target"], "C:\\t.exe")
        self.assertEqual(values["platform"], "windows-x64")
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

class RestartCommandTests(unittest.TestCase):
    def test_restart_command_handles_frozen_and_source_launches(self):
        argv = ["dreamSort.exe", "--lang", "ja", "--lang=ko",
                "drmsrt:gamebanana.com/mods/1", "--dev"]
        with patch.object(restart.sys, "frozen", True, create=True):
            command = restart.restart_command(argv)
        self.assertEqual(command, [
            sys.executable, "--relaunch", str(os.getpid()), "--dev"])

        folder = tempfile.mkdtemp()
        script = os.path.join(folder, "dreamSort.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write("# stub\n")
        with patch.object(restart.sys, "frozen", False, create=True):
            command = restart.restart_command(
                [script, "--lang=pt-BR", "gamebanana.com/mods/9", "--dev"])
            missing = restart.restart_command([os.path.join(folder, "gone.py")])
        self.assertEqual(command, [
            sys.executable, os.path.abspath(script), "--relaunch",
            str(os.getpid()), "--dev"])
        self.assertEqual(missing, [])

    def test_relaunch_spawns_detached_and_reports_failures(self):
        with patch.object(restart, "restart_command",
                          return_value=["prog", "a"]), \
                patch.object(restart.subprocess, "Popen") as popen:
            self.assertTrue(restart.relaunch())
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["prog", "a"])
        self.assertTrue(kwargs["close_fds"])
        with patch.object(restart, "restart_command", return_value=[]):
            self.assertFalse(restart.relaunch())
        with patch.object(restart, "restart_command", return_value=["prog"]), \
                patch.object(restart.subprocess, "Popen",
                             side_effect=OSError("no")):
            self.assertFalse(restart.relaunch())

    def test_main_takes_the_relaunch_pid_out_of_argv(self):
        pid, kept = app_main._take_relaunch_arg(
            ["dreamSort.py", "--relaunch", "4321", "--dev"])
        self.assertEqual(pid, "4321")
        self.assertEqual(kept, ["dreamSort.py", "--dev"])
        pid, kept = app_main._take_relaunch_arg(["dreamSort.py", "--dev"])
        self.assertEqual(pid, "")
        self.assertEqual(kept, ["dreamSort.py", "--dev"])
        # --lang still gets stripped by its own parser afterwards
        _pid, rest = app_main._take_relaunch_arg(
            ["dreamSort.py", "--relaunch", "5", "--lang", "ja"])
        override, rest = app_main._take_lang_arg(rest)
        self.assertEqual((override, rest), ("ja", ["dreamSort.py"]))

    def test_wait_for_exit_polls_until_the_old_pid_is_gone(self):
        states = iter([True, True, False])
        calls = []

        def alive(pid):
            calls.append(pid)
            return next(states)

        with patch.object(app_main, "_pid_alive", side_effect=alive), \
                patch.object(app_main.time, "sleep") as sleep:
            app_main._wait_for_exit(1234, timeout=5.0)
        self.assertEqual(calls, [1234, 1234, 1234])
        self.assertEqual(sleep.call_count, 2)
        with patch.object(app_main, "_pid_alive", return_value=True), \
                patch.object(app_main.time, "sleep"):
            app_main._wait_for_exit(1234, timeout=0.0)


class RestartDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _answer_with(self, wanted_text):
        seen = {}

        def click():
            for widget in QApplication.topLevelWidgets():
                if not isinstance(widget, QDialog) or not widget.isVisible():
                    continue
                buttons = {button.text(): button
                           for button in widget.findChildren(QPushButton)}
                seen["labels"] = set(buttons)
                seen["primary"] = [button.text()
                                   for button in buttons.values()
                                   if button.objectName() == "primaryBtn"]
                seen["title"] = widget.windowTitle()
                if wanted_text in buttons:
                    buttons[wanted_text].click()

        QTimer.singleShot(20, click)
        return seen

    def test_restart_dialog_accepts_and_declines(self):
        seen = self._answer_with("Restart now")
        self.assertTrue(dialogs.ask_restart(
            None, "Language",
            "Language set to Deutsch. Restart dreamSort to apply it.",
            "Restart now", "Later"))
        self.assertEqual(seen["labels"], {"Restart now", "Later"})
        self.assertEqual(seen["primary"], ["Restart now"])
        self.assertEqual(seen["title"], "Language")

        seen = self._answer_with("Later")
        self.assertFalse(dialogs.ask_restart(
            None, "Language", "Language set to Deutsch.", "Restart now",
            "Later"))
        self.assertEqual(seen["labels"], {"Restart now", "Later"})

    def test_change_language_prompts_and_quits_only_after_relaunch(self):
        window = mw.MainWindow.__new__(mw.MainWindow)
        window.view = SimpleNamespace(save_config=Mock())
        calls = {"answer": True}

        def ask_restart(parent, title, text, restart_label="", later_label=""):
            calls["ask"] = (title, text, restart_label, later_label)
            return calls["answer"]

        fake_i18n = Mock()
        fake_i18n.normalize_locale.side_effect = lambda code: code
        fake_i18n.resolve_preference.side_effect = lambda code: code
        fake_i18n.language_name.side_effect = lambda code: "Name-" + code
        fake_i18n.t.side_effect = lambda key, **kw: "[%s]" % key
        with patch.object(mw, "language_preference", return_value="en"), \
                patch.object(mw, "set_language_preference") as setter, \
                patch.object(mw, "i18n", fake_i18n), \
                patch.object(mw.dialogs, "ask_restart",
                             side_effect=ask_restart), \
                patch.object(mw.dialogs, "info") as info, \
                patch.object(mw, "relaunch", return_value=True) as relaunch, \
                patch.object(mw, "QApplication") as qapp:
            mw.MainWindow._change_language(window, "de")
            setter.assert_called_once_with("de")
            self.assertEqual(calls["ask"], (
                "[dialog.language.title]",
                "[dialog.language.restart]",
                "[dialog.language.restart_now]",
                "[dialog.language.later]"))
            window.view.save_config.assert_called_once()
            relaunch.assert_called_once()
            qapp.quit.assert_called_once()
            info.assert_not_called()

            # Later: the preference stays saved, nothing restarts
            qapp.quit.reset_mock()
            relaunch.reset_mock()
            window.view.save_config.reset_mock()
            calls["answer"] = False
            mw.MainWindow._change_language(window, "fr")
            setter.assert_called_with("fr")
            relaunch.assert_not_called()
            qapp.quit.assert_not_called()

            # same language again: no prompt
            fake_i18n.normalize_locale.side_effect = None
            fake_i18n.normalize_locale.return_value = "en"
            calls["ask"] = None
            mw.MainWindow._change_language(window, "en")
            self.assertIsNone(calls["ask"])

            # spawn failure: tell the user to restart by hand
            fake_i18n.normalize_locale.side_effect = lambda code: code
            calls["answer"] = True
            relaunch.reset_mock()
            relaunch.return_value = False
            qapp.quit.reset_mock()
            mw.MainWindow._change_language(window, "ja")
            relaunch.assert_called_once()
            info.assert_called_once()
            qapp.quit.assert_not_called()

if __name__ == "__main__":
    unittest.main()
