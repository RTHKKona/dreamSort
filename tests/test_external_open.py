# external opener tests: PyInstaller environment cleanup and logging

import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from dreamsort.helpers import files


class ExternalOpenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ds_test_open_")
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_external_env_restores_host_library_path(self):
        bundle = os.path.join(self.tmp, "_internal")
        bundled_plugins = os.path.join(bundle, "PySide6", "Qt", "plugins")
        host_plugins = os.path.join(self.tmp, "host-plugins")
        original = {
            "LD_LIBRARY_PATH": bundled_plugins,
            "LD_LIBRARY_PATH_ORIG": "/usr/lib/host",
            "QT_PLUGIN_PATH": os.pathsep.join([bundled_plugins, host_plugins]),
            "QT_QPA_PLATFORM_PLUGIN_PATH": bundled_plugins,
            "KEEP": "yes",
        }
        with patch.dict(files.os.environ, original, clear=True), \
                patch.object(files.sys, "platform", "linux"), \
                patch.object(files.sys, "_MEIPASS", bundle, create=True):
            result = files.external_env()
        self.assertEqual(result["LD_LIBRARY_PATH"], "/usr/lib/host")
        self.assertNotIn("LD_LIBRARY_PATH_ORIG", result)
        self.assertEqual(result["QT_PLUGIN_PATH"], host_plugins)
        self.assertNotIn("QT_QPA_PLATFORM_PLUGIN_PATH", result)
        self.assertEqual(result["KEEP"], "yes")

    def test_external_env_drops_bundled_library_path_without_orig(self):
        original = {"LD_LIBRARY_PATH": "/tmp/.mount_abc/_internal"}
        with patch.dict(files.os.environ, original, clear=True), \
                patch.object(files.sys, "platform", "linux"):
            result = files.external_env()
        self.assertNotIn("LD_LIBRARY_PATH", result)

    def test_open_folder_uses_sanitized_env(self):
        folder = os.path.join(self.tmp, "mods")
        os.makedirs(folder)
        calls = []

        def fake_run(command, **kwargs):
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, 0, b"", b"")

        with patch.dict(files.os.environ, {
                    "LD_LIBRARY_PATH": "/tmp/.mount_abc/_internal",
                    "LD_LIBRARY_PATH_ORIG": "/usr/lib/host"},
                clear=False), \
                patch.object(files.sys, "platform", "linux"), \
                patch.object(files.subprocess, "run", fake_run):
            self.assertTrue(files.open_in_file_explorer(folder))
        self.assertEqual(calls[0][0], ["xdg-open", folder])
        self.assertEqual(calls[0][1]["env"]["LD_LIBRARY_PATH"], "/usr/lib/host")

    def test_missing_xdg_open_falls_back_to_gio(self):
        url = "https://gamebanana.com/mods/1"
        calls = []

        def fake_run(command, **kwargs):
            calls.append(command)
            if command[0] == "xdg-open":
                raise FileNotFoundError(command[0])
            return subprocess.CompletedProcess(command, 0, b"", b"")

        with patch.dict(files.os.environ, {}, clear=False), \
                patch.object(files.sys, "platform", "linux"), \
                patch.object(files.subprocess, "run", fake_run):
            self.assertTrue(files.open_external_url(url))
        self.assertEqual(calls, [["xdg-open", url], ["gio", "open", url]])

    def test_opener_failure_logs_details(self):
        folder = os.path.join(self.tmp, "mods")
        os.makedirs(folder)

        def fake_run(command, **kwargs):
            kwargs["stdout"].write(b"no handler")
            return subprocess.CompletedProcess(command, 1, b"", b"")

        with patch.dict(files.os.environ, {}, clear=False), \
                patch.object(files.sys, "platform", "linux"), \
                patch.object(files.subprocess, "run", fake_run):
            with self.assertLogs("dreamsort.helpers.files", level="WARNING") as logs:
                self.assertFalse(files.open_in_file_explorer(folder))
        output = "\n".join(logs.output)
        self.assertIn("xdg-open", output)
        self.assertIn("gio", output)
        self.assertIn("no handler", output)

    def test_open_external_path_opens_files(self):
        path = os.path.join(self.tmp, "dreamsort.log")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("log")
        with patch.dict(files.os.environ, {}, clear=False), \
                patch.object(files.sys, "platform", "linux"), \
                patch.object(files.subprocess, "run",
                             return_value=subprocess.CompletedProcess([], 0)):
            self.assertTrue(files.open_external_path(path))


if __name__ == "__main__":
    unittest.main()
