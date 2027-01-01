# helper, archive, protocol, and external opener tests

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from dreamsort import helpers
from dreamsort.arcbarber import arctool, service
from dreamsort.gamebanana.updater import cache as gb_cache
from dreamsort.github import cache as gh_cache
from dreamsort.helpers import archive, files
from dreamsort.platform import protocol
from dreamsort.storage import cache as shared_cache

class FormatSizeTests(unittest.TestCase):
    def test_format_size_variants(self):
        self.assertEqual(helpers.format_size(512), "512.0 B")
        self.assertEqual(helpers.format_size(1536), "1.5 KB")
        self.assertEqual(helpers.format_size(5 * 1024 * 1024), "5.0 MB")
        self.assertEqual(helpers.format_size(3 * 1024 ** 3), "3.0 GB")
        self.assertEqual(helpers.format_size(512, whole_bytes=True), "512 B")
        self.assertEqual(helpers.format_size(1024, whole_bytes=True), "1.0 KB")
        self.assertEqual(helpers.format_size(0, zero="0 B", whole_bytes=True),
                         "0 B")
        self.assertEqual(helpers.format_size(0), "")
        self.assertEqual(helpers.format_size(0, zero="0 B"), "0 B")
        self.assertEqual(helpers.format_size(-5, zero="0.0 B"), "0.0 B")
        self.assertEqual(helpers.format_size(None, zero="n/a"), "n/a")
        self.assertEqual(helpers.format_size("bogus", zero="n/a"), "n/a")
        self.assertEqual(helpers.format_size("2048"), "2.0 KB")


class EngineSinkTests(unittest.TestCase):
    def tearDown(self):
        self.assertIsNone(arctool._sink.get())

    def test_print_is_captured_without_swapping_std_streams(self):
        before_out, before_err = sys.stdout, sys.stderr
        seen = {}

        def fake_cut(_ns):
            seen["stdout"] = sys.stdout
            seen["stderr"] = sys.stderr
            arctool._say("line one")
            arctool._say("line two", file=sys.stderr)
            return 0

        got = []
        with patch.object(arctool, "cmd_comb", fake_cut):
            code, lines = service.run("comb", {}, on_line=got.append)
        self.assertEqual(code, 0)
        self.assertEqual(seen["stdout"], before_out)
        self.assertEqual(seen["stderr"], before_err)
        self.assertEqual(lines, ["line one", "line two"])
        self.assertEqual(got, ["line one", "line two"])
        self.assertEqual(arctool._sink.get(), None)

    def test_error_path_is_reported_and_sink_reset(self):
        def fake_cut(_ns):
            arctool._say("working")
            raise RuntimeError("boom")

        with patch.object(arctool, "cmd_comb", fake_cut):
            code, lines = service.run("comb", {})
        self.assertEqual(code, 2)
        self.assertIn("working", lines)
        self.assertTrue(any("RuntimeError: boom" in line for line in lines))
        self.assertEqual(arctool._sink.get(), None)


class RarExtractTests(unittest.TestCase):
    def test_command_line_shape_per_backend(self):
        unrar = archive._rar_command(["C:/tools/unrar.exe"], "a.rar", "out")
        self.assertEqual(unrar, ["C:/tools/unrar.exe", "x", "-y", "a.rar",
                                 "out" + os.sep])
        seven = archive._rar_command(["7z.exe"], "a.rar", "out")
        self.assertEqual(seven, ["7z.exe", "x", "-y", "-oout", "a.rar"])

    def _run_fake_rar(self, files, **kwargs):
        # fake extractor writes `files` into the scratch folder we pass it
        def fake_run(cmd, **_kw):
            scratch = next((arg[2:] for arg in cmd if arg.startswith("-o")), "")
            if not scratch:
                scratch = cmd[-1][:-1]  # unrar style destination
            for rel, data in files.items():
                full = os.path.join(scratch, *rel.split("/"))
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as handle:
                    handle.write(data)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        dest = tempfile.mkdtemp(prefix="ds_test_rar_dest_")
        self.addCleanup(shutil.rmtree, dest, True)
        with patch.object(archive, "rar_backend", lambda: ["7z.exe"]), \
                patch.object(archive.subprocess, "run", fake_run):
            archive._extract_rar("fake.rar", dest, **kwargs)
        return dest

    @staticmethod
    def _landed(dest):
        return sorted(
            os.path.relpath(os.path.join(root, name), dest).replace("\\", "/")
            for root, _dirs, names in os.walk(dest) for name in names)

    def test_member_selection_paths(self):
        dest = self._run_fake_rar({
            "pack/romfs/a.bin": b"A",
            "pack/romfs/sub/b.bin": b"B",
            "pack/readme.txt": b"R",
            "other/c.bin": b"C",
        }, member_prefix="pack/romfs")
        self.assertEqual(self._landed(dest), ["a.bin", "sub/b.bin"])

        files = {"pack/a.bin": b"A", "pack/b.bin": b"B"}
        dest = self._run_fake_rar(files, member_paths=["pack/b.bin"])
        self.assertEqual(self._landed(dest), ["pack/b.bin"])
        dest = self._run_fake_rar(files, member_prefix="pack",
                                  member_paths=["pack/b.bin"])
        self.assertEqual(self._landed(dest), ["b.bin"])

    def test_safety_refusals_and_failures(self):
        with self.assertRaises(archive.ArchiveSafetyError):
            self._run_fake_rar({"pack/evil.exe": b"MZ"})
        with self.assertRaises(archive.ArchiveSafetyError):
            self._run_fake_rar({"other/x.bin": b"x"},
                               member_prefix="pack/romfs")

        def fail(cmd, **_kw):
            return subprocess.CompletedProcess(cmd, 2, "", "bad")

        dest = tempfile.mkdtemp(prefix="ds_test_rar_fail_")
        self.addCleanup(shutil.rmtree, dest, True)
        with patch.object(archive, "rar_backend", lambda: ["7z.exe"]), \
                patch.object(archive.subprocess, "run", fail):
            with self.assertRaises(archive.ArchiveSafetyError):
                archive._extract_rar("fake.rar", dest)


class LinkScreeningTests(unittest.TestCase):
    def test_directory_symlink_is_rejected(self):
        dest = tempfile.mkdtemp(prefix="ds_test_link_")
        self.addCleanup(shutil.rmtree, dest, True)
        os.makedirs(os.path.join(dest, "real"))
        with open(os.path.join(dest, "real", "a.txt"), "w", encoding="utf-8") as handle:
            handle.write("x")
        try:
            os.symlink(os.path.join(dest, "real"), os.path.join(dest, "linkdir"),
                       target_is_directory=True)
        except (OSError, NotImplementedError):
            # windows without symlink privilege: fake the check instead
            os.makedirs(os.path.join(dest, "linkdir"))
            real_islink = os.path.islink

            def fake_islink(path):
                return os.path.basename(path).lower() == "linkdir" or real_islink(path)

            with patch.object(archive.os.path, "islink", fake_islink):
                with self.assertRaises(archive.ArchiveSafetyError):
                    archive._validate_extracted_tree(dest)
            return
        with self.assertRaises(archive.ArchiveSafetyError):
            archive._validate_extracted_tree(dest)


class SharedCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ds_test_cache_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.config = os.path.join(self.tmp, "config.json")
        patcher = patch("dreamsort.storage.config_path", lambda: self.config)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_root_key_and_cache_paths(self):
        a = shared_cache.root_key("C:/Games/romfs")
        b = shared_cache.root_key("c:\\games\\romfs")
        self.assertEqual(a, b)
        self.assertEqual(len(a), 12)
        self.assertNotEqual(a, shared_cache.root_key("C:/Games/other"))

        gb = gb_cache.cache_path("eden", "root")
        gh = gh_cache.cache_path("eden", "root")
        base = os.path.join(self.tmp, "update_cache")
        self.assertEqual(os.path.dirname(gb), base)
        self.assertEqual(os.path.basename(gh),
                         "github-eden-%s.json" % shared_cache.root_key("root"))
        self.assertNotEqual(gb, gh)

    def test_missing_or_corrupt_file_loads_empty(self):
        self.assertEqual(gb_cache.load("eden", "root"),
                         {"checked_at": 0, "pages": {}})
        self.assertEqual(gh_cache.load("eden", "root"),
                         {"checked_at": 0, "releases": {}})
        os.makedirs(os.path.dirname(self.config), exist_ok=True)
        path = gh_cache.cache_path("eden", "root")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        for junk in ("not json", "[1, 2]", '{"releases": []}'):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(junk)
            self.assertEqual(gh_cache.load("eden", "root"),
                             {"checked_at": 0, "releases": {}})

    def test_roundtrip_and_section_isolation(self):
        gb_cache.save("eden", "root", {"checked_at": 12, "pages": {"p1": {"x": 1}}})
        gh_cache.save("eden", "root", {"checked_at": 34, "releases": {"r1": {"tag": "v1"}}})
        self.assertEqual(gb_cache.load("eden", "root"),
                         {"checked_at": 12, "pages": {"p1": {"x": 1}}})
        self.assertEqual(gh_cache.load("eden", "root"),
                         {"checked_at": 34, "releases": {"r1": {"tag": "v1"}}})
        # a file holding the other section reads as empty
        shared_cache.save_cache(gb_cache.cache_path("eden", "root"),
                                {"checked_at": 1, "releases": {"r": {}}})
        self.assertEqual(gb_cache.load("eden", "root"), {"checked_at": 0, "pages": {}})

    def test_merge_and_prune(self):
        now = 1000
        pages = {}
        gb_cache.merge(pages, {"pages": {
            "ok": {"meta": {"http": 200, "etag": "e"}, "profile": {"id": 1}},
            "bad": {"http": 500, "error": "http", "message": "down"},
        }}, now)
        self.assertEqual(pages["ok"], {"fetched_at": now, "http": 200,
                                       "etag": "e", "profile": {"id": 1}})
        self.assertEqual(pages["bad"], {"fetched_at": now, "http": 500,
                                        "error": "http", "message": "down"})
        kept = gb_cache.prune({"new": pages["ok"], "old": {"fetched_at": 0}},
                              now + gb_cache.KEEP)
        self.assertEqual(sorted(kept), ["new"])
        releases = {}
        gh_cache.merge(releases, {"a": {"tag": "v1"}}, now)
        self.assertEqual(releases, {"a": {"tag": "v1", "fetched_at": now}})
        self.assertEqual(sorted(gh_cache.prune(
            {"a": releases["a"], "b": {"fetched_at": 0}}, now + gh_cache.KEEP)), ["a"])

class ZipTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ds_zip_")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _make(self, entries, name="a.zip"):
        path = os.path.join(self.root, name)
        with zipfile.ZipFile(path, "w") as handle:
            for member, body in entries:
                handle.writestr(member, body)
        return path

    def test_extract_progress_and_safety_refusals(self):
        calls = []
        path = self._make([("romfs/a.bin", b"x"),
                           ("manifest.txt", b"id=me/mod")])
        archive.safe_extract(path, os.path.join(self.root, "out"),
                             progress=lambda done, total: calls.append(done))
        self.assertTrue(os.path.exists(
            os.path.join(self.root, "out", "romfs", "a.bin")))
        self.assertEqual(calls[-1], 2)
        path = self._make([("../escape.txt", b"x")], "traversal.zip")
        with self.assertRaises(archive.ArchiveSafetyError):
            archive.safe_extract(path, os.path.join(self.root, "out"))
        path = self._make([("tool.exe", b"MZ")], "exe.zip")
        with self.assertRaises(archive.ArchiveSafetyError):
            archive.safe_extract(path, os.path.join(self.root, "out"))


@unittest.skipUnless(archive.PY7ZR_SUPPORT, "py7zr not installed")
class SevenZipTests(unittest.TestCase):
    # py7zr >= 0.21 refuses a plain function as callback
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ds_7z_")
        self.source = os.path.join(self.root, "src")
        os.makedirs(os.path.join(self.source, "romfs"))
        with open(os.path.join(self.source, "romfs", "a.bin"), "wb") as handle:
            handle.write(b"payload")
        self.path = os.path.join(self.root, "a.7z")
        with archive.py7zr.SevenZipFile(self.path, "w") as handle:
            handle.writeall(self.source, "mod")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_extracts_with_and_without_progress(self):
        calls = []
        archive.safe_extract(self.path, os.path.join(self.root, "out"),
                             progress=lambda done, total: calls.append(
                                 (done, total)))
        self.assertTrue(os.path.exists(
            os.path.join(self.root, "out", "mod", "romfs", "a.bin")))
        self.assertEqual(calls[-1], (1, 1))
        archive.safe_extract(self.path, os.path.join(self.root, "out2"))
        self.assertTrue(os.path.isdir(os.path.join(self.root, "out2", "mod")))


class ProtocolTests(unittest.TestCase):
    def test_launch_command_and_sources(self):
        # a browser click runs with a foreign cwd, -m dreamsort would fail
        command = protocol._launch_command()
        self.assertIn('"%1"', command)
        self.assertTrue(os.path.isabs(protocol._launch_targets()[0]))
        if getattr(sys, "frozen", False):
            self.skipTest("frozen build")
        for path in protocol._launch_targets():
            self.assertTrue(os.path.exists(path), path)

class ExternalOpenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ds_test_open_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_external_env_filters_bundle_paths_from_origin(self):
        bundle = os.path.join(self.tmp, "_internal")
        bundled = os.path.join(bundle, "PySide6", "Qt", "plugins")
        host = os.path.join(self.tmp, "host-plugins")
        original = {
            "LD_LIBRARY_PATH": bundled,
            "LD_LIBRARY_PATH_ORIG": "/usr/lib/host",
            "QT_PLUGIN_PATH": os.pathsep.join([bundled, host]),
            "QT_QPA_PLATFORM_PLUGIN_PATH": bundled,
        }
        with patch.dict(files.os.environ, original, clear=True), \
                patch.object(files.sys, "platform", "linux"), \
                patch.object(files.sys, "_MEIPASS", bundle, create=True):
            result = files.external_env()
        self.assertEqual(result["LD_LIBRARY_PATH"], "/usr/lib/host")
        self.assertNotIn("LD_LIBRARY_PATH_ORIG", result)
        self.assertEqual(result["QT_PLUGIN_PATH"], host)
        self.assertNotIn("QT_QPA_PLATFORM_PLUGIN_PATH", result)

    def test_external_env_without_origin_drops_library_path(self):
        bundle = os.path.join(self.tmp, "_internal")
        bundled = os.path.join(bundle, "PySide6", "Qt", "plugins")
        with patch.dict(files.os.environ,
                        {"LD_LIBRARY_PATH": bundled}, clear=True), \
                patch.object(files.sys, "platform", "linux"):
            self.assertNotIn("LD_LIBRARY_PATH", files.external_env())

    def test_external_env_drops_stale_appimage_mount_libraries(self):
        bundle = os.path.join(self.tmp, "new-mount", "_internal")
        stale = os.path.join(self.tmp, ".mount_dreamSold123", "_internal")
        host = os.path.join(self.tmp, "host-libs")
        original = {
            "LD_LIBRARY_PATH": os.pathsep.join([bundle, host]),
            "LD_LIBRARY_PATH_ORIG": os.pathsep.join(
                [stale, os.path.join(stale, "PySide6")]),
        }
        with patch.dict(files.os.environ, original, clear=True), \
                patch.object(files.sys, "platform", "linux"), \
                patch.object(files.sys, "_MEIPASS", bundle, create=True):
            result = files.external_env()
        self.assertNotIn("LD_LIBRARY_PATH", result)
        self.assertNotIn("LD_LIBRARY_PATH_ORIG", result)

        original["LD_LIBRARY_PATH_ORIG"] = os.pathsep.join([host, stale])
        with patch.dict(files.os.environ, original, clear=True), \
                patch.object(files.sys, "platform", "linux"), \
                patch.object(files.sys, "_MEIPASS", bundle, create=True):
            result = files.external_env()
        self.assertEqual(result["LD_LIBRARY_PATH"], host)

    def test_open_paths_use_sanitized_env_and_fallback(self):
        folder = os.path.join(self.tmp, "mods")
        os.makedirs(folder)
        log_file = os.path.join(self.tmp, "dreamsort.log")
        with open(log_file, "w", encoding="utf-8") as handle:
            handle.write("log")
        calls = []
        missing_xdg = [False]

        def fake_run(command, **kwargs):
            calls.append((command, kwargs))
            if command[0] == "xdg-open" and missing_xdg[0]:
                raise FileNotFoundError(command[0])
            return subprocess.CompletedProcess(command, 0, b"", b"")

        with patch.dict(files.os.environ, {
                    "LD_LIBRARY_PATH": "/tmp/.mount_abc/_internal",
                    "LD_LIBRARY_PATH_ORIG": "/usr/lib/host"},
                clear=False), \
                patch.object(files.sys, "platform", "linux"), \
                patch.object(files.subprocess, "run", fake_run):
            self.assertTrue(files.open_in_file_explorer(folder))
            self.assertEqual(calls[0][0], ["xdg-open", folder])
            self.assertEqual(calls[0][1]["env"]["LD_LIBRARY_PATH"],
                             "/usr/lib/host")
            self.assertTrue(files.open_external_path(log_file))
            self.assertEqual(calls[1][0], ["xdg-open", log_file])

            missing_xdg[0] = True
            calls.clear()
            url = "https://gamebanana.com/mods/1"
            self.assertTrue(files.open_external_url(url))
        self.assertEqual([item[0] for item in calls],
                         [["xdg-open", url], ["gio", "open", url]])

    def test_opener_failure_logs_details(self):
        folder = os.path.join(self.tmp, "mods")
        os.makedirs(folder)

        def fake_run(command, **kwargs):
            kwargs["stdout"].write(b"no handler")
            return subprocess.CompletedProcess(command, 1, b"", b"")

        with patch.dict(files.os.environ, {}, clear=False), \
                patch.object(files.sys, "platform", "linux"), \
                patch.object(files.subprocess, "run", fake_run):
            with self.assertLogs("dreamsort.helpers.files",
                                 level="WARNING") as logs:
                self.assertFalse(files.open_in_file_explorer(folder))
        output = "\n".join(logs.output)
        self.assertIn("xdg-open", output)
        self.assertIn("gio", output)
        self.assertIn("no handler", output)

if __name__ == "__main__":
    unittest.main()
