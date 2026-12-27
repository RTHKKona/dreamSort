# regression tests for the review fixes: size formatting, engine stream sink,
# RAR extraction paths, link screening, shared update caches

import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from dreamsort import helpers
from dreamsort.arcbarber import arctool, service
from dreamsort.gamebanana.updater import cache as gb_cache
from dreamsort.github import cache as gh_cache
from dreamsort.helpers import archive
from dreamsort.storage import cache as shared_cache


class FormatSizeTests(unittest.TestCase):
    def test_thresholds_and_rounding(self):
        self.assertEqual(helpers.format_size(512), "512.0 B")
        self.assertEqual(helpers.format_size(1536), "1.5 KB")
        self.assertEqual(helpers.format_size(5 * 1024 * 1024), "5.0 MB")
        self.assertEqual(helpers.format_size(3 * 1024 ** 3), "3.0 GB")

    def test_whole_bytes_matches_update_dialog_style(self):
        self.assertEqual(helpers.format_size(512, whole_bytes=True), "512 B")
        self.assertEqual(helpers.format_size(1024, whole_bytes=True), "1.0 KB")
        self.assertEqual(helpers.format_size(0, zero="0 B", whole_bytes=True),
                         "0 B")

    def test_zero_value_is_caller_specific(self):
        self.assertEqual(helpers.format_size(0), "")
        self.assertEqual(helpers.format_size(0, zero="0 B"), "0 B")
        self.assertEqual(helpers.format_size(-5, zero="0.0 B"), "0.0 B")

    def test_bad_input_returns_zero_label(self):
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
        self.addCleanup(lambda: __import__("shutil").rmtree(dest, ignore_errors=True))
        with patch.object(archive, "rar_backend", lambda: ["7z.exe"]), \
                patch.object(archive.subprocess, "run", fake_run):
            archive._extract_rar("fake.rar", dest, **kwargs)
        return dest

    def test_prefix_selection_strips_prefix(self):
        dest = self._run_fake_rar({
            "pack/romfs/a.bin": b"A",
            "pack/romfs/sub/b.bin": b"B",
            "pack/readme.txt": b"R",
            "other/c.bin": b"C",
        }, member_prefix="pack/romfs")
        landed = sorted(
            os.path.relpath(os.path.join(root, name), dest).replace("\\", "/")
            for root, _dirs, names in os.walk(dest) for name in names)
        self.assertEqual(landed, ["a.bin", "sub/b.bin"])

    def test_explicit_member_paths_keep_archive_paths(self):
        # same as zip: no prefix means the archive path is kept as written
        dest = self._run_fake_rar({
            "pack/a.bin": b"A",
            "pack/b.bin": b"B",
        }, member_paths=["pack/b.bin"])
        landed = sorted(
            os.path.relpath(os.path.join(root, name), dest).replace("\\", "/")
            for root, _dirs, names in os.walk(dest) for name in names)
        self.assertEqual(landed, ["pack/b.bin"])

    def test_explicit_member_paths_strip_prefix(self):
        dest = self._run_fake_rar({
            "pack/a.bin": b"A",
            "pack/b.bin": b"B",
        }, member_prefix="pack", member_paths=["pack/b.bin"])
        landed = sorted(
            os.path.relpath(os.path.join(root, name), dest).replace("\\", "/")
            for root, _dirs, names in os.walk(dest) for name in names)
        self.assertEqual(landed, ["b.bin"])

    def test_executable_is_blocked(self):
        with self.assertRaises(archive.ArchiveSafetyError):
            self._run_fake_rar({"pack/evil.exe": b"MZ"})

    def test_empty_selection_is_an_error(self):
        with self.assertRaises(archive.ArchiveSafetyError):
            self._run_fake_rar({"other/x.bin": b"x"}, member_prefix="pack/romfs")

    def test_failed_extractor_raises(self):
        def fail(cmd, **_kw):
            return subprocess.CompletedProcess(cmd, 2, "", "bad")

        dest = tempfile.mkdtemp(prefix="ds_test_rar_fail_")
        self.addCleanup(lambda: __import__("shutil").rmtree(dest, ignore_errors=True))
        with patch.object(archive, "rar_backend", lambda: ["7z.exe"]), \
                patch.object(archive.subprocess, "run", fail):
            with self.assertRaises(archive.ArchiveSafetyError):
                archive._extract_rar("fake.rar", dest)


class LinkScreeningTests(unittest.TestCase):
    def test_directory_symlink_is_rejected(self):
        dest = tempfile.mkdtemp(prefix="ds_test_link_")
        self.addCleanup(lambda: __import__("shutil").rmtree(dest, ignore_errors=True))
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
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.config = os.path.join(self.tmp, "config.json")
        patcher = patch("dreamsort.storage.config_path", lambda: self.config)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_root_key_is_stable_and_case_insensitive(self):
        a = shared_cache.root_key("C:/Games/romfs")
        b = shared_cache.root_key("c:\\games\\romfs")
        self.assertEqual(a, b)
        self.assertEqual(len(a), 12)
        self.assertNotEqual(a, shared_cache.root_key("C:/Games/other"))

    def test_paths_live_under_update_cache(self):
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


if __name__ == "__main__":
    unittest.main()