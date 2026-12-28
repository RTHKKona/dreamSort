# offline github demo: release shapes, asset digests, dialog and wiring

import hashlib
import io
import os
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

try:
    import py7zr
except ImportError:
    py7zr = None

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QByteArray, QObject, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from dreamsort.gamebanana import demo as gb_demo
from dreamsort.gamebanana.packages import inspect_package_groups
from dreamsort.github import catalog as github_catalog
from dreamsort.github import demo as gh_demo
from dreamsort.github.client import GitHubError
from dreamsort.github.portable import build_portable
from dreamsort.rules.manifest import parse_manifest_text
from dreamsort.ui import download_center
from dreamsort.ui import main_window as mw

RELEASE_KEYS = {"owner", "repo", "tag", "name", "body", "published_at",
                "html_url", "prerelease", "draft", "assets", "zipball"}
ASSET_KEYS = {"name", "url", "size", "digest"}


class QuietGBClient:
    # non-demo GameBanana stand-in so only the GitHub side is demo data
    def search_mods(self, query="", limit=None):
        return []

    search_tools = search_mods

    def fetch_image(self, url, max_bytes=0):
        raise gb_demo.GBError("nope")

    fetch_profile = fetch_image
    fetch_tool_profile = fetch_image


class GitHubDemoDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.client = gh_demo.github_demo_client()
        cls.sources = {("%s/%s" % (source["owner"], source["repo"])).lower():
                       source
                       for source in github_catalog.BUILTIN_SOURCES}

    def test_builtin_repos_have_live_shaped_releases_and_assets(self):
        seen_covers = set()
        for key, source in self.sources.items():
            releases = self.client.list_releases(source["owner"],
                                                 source["repo"])
            self.assertGreaterEqual(len(releases), 2, key)
            stamps = [release["published_at"] for release in releases]
            self.assertEqual(stamps, sorted(stamps, reverse=True), key)
            for release in releases:
                self.assertEqual(set(release), RELEASE_KEYS)
                self.assertEqual(release["owner"], source["owner"])
                self.assertEqual(release["repo"], source["repo"])
                self.assertTrue(release["tag"].endswith("-bootleg"))
                self.assertTrue(release["body"])
                self.assertTrue(release["html_url"].startswith(
                    "https://github.com/"))
                self.assertFalse(release["draft"])
                for asset in release["assets"]:
                    self.assertEqual(set(asset), ASSET_KEYS)
                    self.assertTrue(asset["url"].startswith(
                        "http://127.0.0.1:"))
                    self.assertIn("/gh/", asset["url"])
                    data = urllib.request.urlopen(asset["url"],
                                                  timeout=5).read()
                    self.assertEqual(len(data), asset["size"])
                    self.assertEqual(asset["digest"], "sha256:" + hashlib.sha256(
                        data).hexdigest())
            cover = self.client.cover_image(source["owner"], source["repo"])
            self.assertTrue(cover.startswith(b"\x89PNG"))
            image = QImage.fromData(QByteArray(cover))
            self.assertFalse(image.isNull())
            self.assertEqual(
                (image.width(), image.height()),
                (gh_demo.COVER_WIDTH, gh_demo.COVER_HEIGHT))
            seen_covers.add(hashlib.md5(cover).hexdigest())
        self.assertEqual(len(seen_covers), len(self.sources))
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(
                "%s/gh/nope" % self.client._ensure_server(), timeout=5)
        self.assertEqual(caught.exception.code, 404)

    def test_release_options_cover_every_asset_role(self):
        forge = self.client.list_releases("Fexty12573", "forge")
        tags = [release["tag"] for release in forge]
        self.assertEqual(tags, ["v2.2.0-rc1-bootleg", "v2.1.0-bootleg",
                                "v2.0.4-bootleg"])
        stable = next(r for r in forge if r["tag"] == "v2.1.0-bootleg")
        latest, meta = self.client.latest_release("Fexty12573", "forge")
        self.assertEqual(latest["tag"], "v2.1.0-bootleg")
        self.assertEqual(meta["http"], 200)
        rows = github_catalog.release_options(
            stable, self.sources["fexty12573/forge"], platform="windows")
        names = [row.get("filename") for row in rows if row["role"] != "header"]
        self.assertIn("Forge-2.1.0-mods.zip", names)
        self.assertIn("Forge-2.1.0-installer.exe", names)
        self.assertNotIn("Forge-2.1.0-checksums.txt", names)
        by_file = {row.get("filename"): row for row in rows}
        self.assertEqual(by_file["Forge-2.1.0-mods.zip"]["role"], "install")
        self.assertTrue(by_file["Forge-2.1.0-mods.zip"]["checked"])
        self.assertEqual(by_file["Forge-2.1.0-installer.exe"]["role"], "save")
        self.assertEqual(by_file["Forge-2.1.0-icons.zip"]["role"], "muted")
        self.assertEqual(
            by_file["Forge-2.1.0-update-installer-only.zip"]["role"], "muted")

        app_source = self.sources["rthkkona/dreamsort"]
        app_release = self.client.list_releases("RTHKKona",
                                                "dreamSort")[0]
        rows = github_catalog.release_options(
            app_release, app_source, platform="windows")
        headers = [row["title"] for row in rows if row["role"] == "header"]
        self.assertEqual(headers, ["WINDOWS (THIS PC)", "LINUX", "MACOS"])
        portable = [row for row in rows if row["role"] == "portable"]
        self.assertEqual([row["filename"] for row in portable], [
            "dreamSort-v7.6.0-windows-x64-portable.7z",
            "dreamSort-v7.6.0-linux-x64-portable.7z",
            "dreamSort-v7.6.0-macos-x64-portable.zip"])

        de_source = self.sources["scrimas/mhgu-definitive-edition"]
        de_release = self.client.list_releases(
            "Scrimas", "MHGU-Definitive-Edition")[0]
        rows = github_catalog.release_options(de_release, de_source,
                                              platform="windows")
        install = [row for row in rows if row["role"] == "install"]
        self.assertEqual([row["filename"] for row in install],
                         ["Zip-MHGU-Definitive-Edition-6.0.1-all-in-one.zip"])
        self.assertTrue(install[0]["checked"])

    def test_archives_install_and_repack_as_portable(self):
        folder = tempfile.mkdtemp()
        forge = self.client.list_releases("Fexty12573", "forge")[1]
        asset = next(a for a in forge["assets"]
                     if a["name"] == "Forge-2.1.0-mods.zip")
        data = urllib.request.urlopen(asset["url"], timeout=5).read()
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        self.assertIn("romfs/nativeNX/plugins/forge-2-1-0-mods.nro", names)
        manifest, warnings = parse_manifest_text(
            zipfile.ZipFile(io.BytesIO(data)).read("manifest.json").decode(),
            "manifest.json")
        self.assertEqual(manifest["id"], "bootleg/forge-2-1-0-mods")
        self.assertEqual(warnings, [])
        path = os.path.join(folder, "forge.zip")
        with open(path, "wb") as handle:
            handle.write(data)
        groups = inspect_package_groups(path, {"mod_id": "", "name": "Forge"})
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["install_kind"], "mod")
        self.assertTrue(groups[0]["has_manifest"])

        app_release = self.client.list_releases("RTHKKona", "dreamSort")[0]
        assets = {a["name"]: a for a in app_release["assets"]}
        sums = urllib.request.urlopen(assets["SHA256SUMS.txt"]["url"],
                                      timeout=5).read().decode()
        lines = [line.split("  ", 1) for line in sums.strip().splitlines()]
        listed = {name: digest for digest, name in lines}
        for name, asset in assets.items():
            if name == "SHA256SUMS.txt":
                continue
            self.assertEqual(listed[name], asset["digest"].split(":", 1)[1])

        if py7zr is not None:
            linux_name = "dreamSort-v7.6.0-linux-x64"
            source = os.path.join(folder, linux_name)
            with open(source, "wb") as handle:
                handle.write(urllib.request.urlopen(
                    assets[linux_name]["url"], timeout=5).read())
            out = os.path.join(folder, "portable.7z")
            build_portable(source, linux_name, out)
            with py7zr.SevenZipFile(out, "r") as archive:
                members = {info.filename for info in archive.list()}
            self.assertIn(linux_name, members)
            self.assertIn("downloads", members)
            self.assertIn("update_cache", members)

        zip_name = "dreamSort-v7.6.0-macos-x64.zip"
        source = os.path.join(folder, zip_name)
        with open(source, "wb") as handle:
            handle.write(urllib.request.urlopen(assets[zip_name]["url"],
                                                timeout=5).read())
        out = os.path.join(folder, "portable.zip")
        build_portable(source, zip_name, out)
        members = zipfile.ZipFile(out).namelist()
        self.assertIn("dreamSort.app/Contents/MacOS/dreamSort", members)
        self.assertIn("downloads/", members)
        self.assertIn("update_cache/", members)

    def test_download_worker_verifies_demo_sha256(self):
        from dreamsort.workers.download import DownloadWorker

        release = self.client.list_releases("Fexty12573", "forge")[1]
        asset = next(a for a in release["assets"]
                     if a["name"] == "Forge-2.1.0-mods.zip")
        dest = os.path.join(tempfile.mkdtemp(), asset["name"])
        worker = DownloadWorker({
            "url": asset["url"], "dest": dest, "file_id": "",
            "expected_md5": "", "expected_sha256":
                asset["digest"].split(":", 1)[1],
            "name": asset["name"], "portable": "", "label": asset["name"],
            "profile": {}, "file": {}, "context": {},
        })
        done, errors = [], []
        worker.finished.connect(done.append)
        worker.error.connect(errors.append)
        worker.work()
        self.assertEqual(errors, [])
        self.assertEqual(len(done), 1)
        with open(dest, "rb") as handle:
            body = handle.read()
        self.assertEqual("sha256:" + hashlib.sha256(body).hexdigest(),
                         asset["digest"])

    def test_custom_repository_gets_a_generic_bootleg_release(self):
        releases = self.client.list_releases("Handburger", "Bootleg-Mod")
        self.assertEqual(len(releases), 1)
        release = releases[0]
        self.assertEqual(release["tag"], "v1.0.0-bootleg")
        self.assertFalse(release["prerelease"])
        names = [asset["name"] for asset in release["assets"]]
        self.assertEqual(names, ["Bootleg-Mod-1.0.0-bootleg.zip",
                                 "SHA256SUMS.txt"])
        data = urllib.request.urlopen(release["assets"][0]["url"],
                                      timeout=5).read()
        manifest, warnings = parse_manifest_text(
            zipfile.ZipFile(io.BytesIO(data)).read("manifest.json").decode(),
            "manifest.json")
        self.assertEqual(warnings, [])
        self.assertTrue(manifest["id"].startswith("bootleg/"))
        cover = self.client.cover_image("Handburger", "Bootleg-Mod")
        self.assertFalse(QImage.fromData(QByteArray(cover)).isNull())
        self.assertEqual(
            self.client.latest_release("Handburger", "Bootleg-Mod")[0]["tag"],
            "v1.0.0-bootleg")
        with self.assertRaises(GitHubError) as caught:
            self.client.list_releases("", "Bootleg-Mod")
        self.assertTrue(caught.exception.gone)


class GitHubDemoDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)

    def wait_until(self, predicate, timeout=6.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.005)
        self.fail("timed out waiting for dialog state")

    def open_dialog(self, github_client, gb_client=None):
        dialog = download_center.DownloadCenterDialog(
            None, gb_client or gb_demo.demo_client(), "",
            prefs={"layout": "cards3", "desc_minimised": False,
                   "gb_kind": "mods", "gh_source": ""},
            save_prefs=lambda _prefs: None,
            github_sources=[dict(source)
                            for source in github_catalog.BUILTIN_SOURCES],
            github_client=github_client)
        dialog.resize(1290, 840)
        dialog.show()
        self.pump(0.05)
        return dialog

    def test_github_tab_serves_demo_releases_and_queues_files(self):
        dialog = self.open_dialog(gh_demo.github_demo_client())
        try:
            self.assertTrue(dialog.gh_demo_active())
            self.assertIn("Offline Demo", dialog.windowTitle())
            dialog.start()
            pane = dialog.gh_pane
            self.wait_until(
                lambda: pane._source is not None
                and len(pane._releases) == 2
                and len(pane.cards) == 2
                and pane._selected_tag
                and pane.options.count() > 0)
            self.wait_until(lambda: len(pane.carousel._pixmaps) == 1)
            dialog.gh_btn.click()
            self.pump(0.05)
            self.assertTrue(dialog.count_label.text().startswith(
                "Offline demo \u00b7 "))
            self.assertEqual(dialog.count_label.text(),
                             "Offline demo \u00b7 2 releases")
            self.assertEqual([r["tag"] for r in pane._releases],
                             ["v2.1.0-bootleg", "v2.0.4-bootleg"])
            self.assertEqual(pane.title.property("link"), "false")
            self.assertIn("Forge 2.1.0", pane.title.text())

            install_rows = [(row, check) for row, check in pane._option_rows
                            if row["role"] == "install"]
            self.assertEqual(len(install_rows), 1)
            self.assertEqual(install_rows[0][0]["filename"],
                             "Forge-2.1.0-mods.zip")
            self.assertTrue(install_rows[0][1].isChecked())
            self.assertTrue(dialog.queue_btn.isEnabled())

            emitted = []
            dialog.github_requested.connect(emitted.extend)
            dialog.queue_btn.click()
            self.pump(0.05)
            self.assertEqual(len(emitted), 1)
            request = emitted[0]
            self.assertEqual(request["kind"], "install")
            self.assertEqual(request["name"], "Forge-2.1.0-mods.zip")
            self.assertEqual(request["label"], "Forge v2.1.0-bootleg")
            self.assertTrue(request["url"].startswith("http://127.0.0.1:"))
            self.assertIn("/gh/", request["url"])
            self.assertEqual(len(request["sha256"]), 64)
            self.assertEqual(request["record"]["github"]["owner"],
                             "Fexty12573")
            self.assertEqual(request["record"]["github"]["tag"],
                             "v2.1.0-bootleg")
            self.assertEqual(request["profile"]["name"], "Forge")

            # prereleases are opt-in, like live repositories
            pane.pre_releases.setChecked(True)
            self.pump(0.05)
            self.assertEqual([r["tag"] for r in pane._releases],
                             ["v2.2.0-rc1-bootleg", "v2.1.0-bootleg",
                              "v2.0.4-bootleg"])
            pane.pre_releases.setChecked(False)
            self.pump(0.05)

            # app repository: portable rows queue as portable requests
            index = next(i for i, source in enumerate(pane.sources)
                         if source["repo"] == "dreamSort")
            pane.repo_combo.setCurrentIndex(index)
            self.wait_until(
                lambda: (pane._source or {}).get("repo") == "dreamSort"
                and len(pane._releases) == 2
                and pane._selected_tag == "v7.6.0-bootleg"
                and pane.options.count() > 0)
            portable = [(row, check) for row, check in pane._option_rows
                        if row["role"] == "portable"]
            self.assertEqual(len(portable), 3)
            for _row, check in pane._option_rows:
                if check is not None:
                    check.setChecked(False)
            target_row, target_check = next(
                (row, check) for row, check in portable
                if row["filename"].endswith(".7z")
                and "linux-x64" in row["filename"])
            target_check.setChecked(True)
            emitted.clear()
            dialog.queue_btn.click()
            self.pump(0.05)
            self.assertEqual(len(emitted), 1)
            request = emitted[0]
            self.assertEqual(request["kind"], "portable")
            self.assertEqual(request["name"], "dreamSort-v7.6.0-linux-x64")
            self.assertEqual(request["portable"],
                             "dreamSort-v7.6.0-linux-x64-portable.7z")
            self.assertEqual(len(request["sha256"]), 64)

            # list layout renders the same releases as table rows
            dialog.layout_buttons["list"].click()
            self.pump(0.1)
            self.assertEqual(pane.results.rowCount(), 2)
            self.assertEqual(pane.results.item(0, 1).text(), "v7.6.0-bootleg")
        finally:
            dialog.dispose()
            self.pump(0.25)

    def test_github_tab_falls_back_when_github_unreachable(self):
        class DeadGitHubClient:
            def list_releases(self, owner, repo, per_page=30, force=False):
                raise GitHubError("Could not reach GitHub: connection refused",
                                  retryable=True)

        dialog = self.open_dialog(DeadGitHubClient(), QuietGBClient())
        try:
            self.assertFalse(dialog.gh_demo_active())
            self.assertEqual(dialog.windowTitle(), "Mod Downloader")
            dialog.start()
            self.wait_until(lambda: dialog.gh_demo_active())
            pane = dialog.gh_pane
            self.wait_until(lambda: pane._source is not None
                            and len(pane._releases) == 2
                            and pane._selected_tag
                            and pane.options.count() > 0)
            self.assertIn("Offline Demo", dialog.windowTitle())
            dialog.gh_btn.click()
            self.pump(0.05)
            self.assertTrue(dialog.count_label.text().startswith(
                "Offline demo \u00b7 "))
            self.assertEqual(dialog.count_label.text(),
                             "Offline demo \u00b7 2 releases")
            self.assertFalse(pane.title.property("link") == "true")
            self.assertTrue(pane._cover)
        finally:
            dialog.dispose()
            self.pump(0.25)

    def test_other_github_errors_do_not_trigger_the_fallback(self):
        class GoneGitHubClient:
            def list_releases(self, owner, repo, per_page=30, force=False):
                raise GitHubError("No such repository or no releases yet.",
                                  status=404, gone=True)

        dialog = self.open_dialog(GoneGitHubClient(), QuietGBClient())
        try:
            dialog.start()
            self.pump(0.35)
            self.assertFalse(dialog.gh_demo_active())
            self.assertEqual(dialog.windowTitle(), "Mod Downloader")
            self.assertFalse(dialog.gh_pane._releases)
        finally:
            dialog.dispose()
            self.pump(0.25)

    def test_window_hands_both_demo_clients_to_the_dialog(self):
        class _FakeDialog(QObject):
            add_requested = Signal(str, list)
            tool_requested = Signal(str, list)
            github_requested = Signal(object)

            def __init__(self, *args, **kwargs):
                super().__init__()
                self.set_queued_count = Mock()
                self.start = Mock()
                self.exec = Mock(return_value=0)
                self.dispose = Mock()
                self.demo_active = Mock(return_value=False)

        captured = {}

        def factory(*args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            return _FakeDialog()

        service = SimpleNamespace(queue_changed=Mock(),
                                  waiting_count=lambda: 0,
                                  client=object())
        window = mw.MainWindow.__new__(mw.MainWindow)
        window.view = SimpleNamespace()
        window.github = SimpleNamespace(token="tok")
        window.gb_service = service
        window._gb_catalog_dialog = None
        patches = [
            patch.object(mw, "DownloadCenterDialog", new=factory),
            patch.object(mw, "read_view_prefs", return_value={}),
            patch.object(mw, "write_view_prefs"),
            patch.object(mw, "read_github_sources", return_value=[]),
            patch.object(mw, "write_custom_sources"),
        ]
        for item in patches:
            item.start()
        try:
            with patch.object(mw, "demo_enabled", return_value=True):
                mw.MainWindow.open_gamebanana_catalog(window)
            self.assertIs(captured["args"][1], gb_demo.demo_client())
            self.assertIs(captured["kwargs"]["github_client"],
                          gh_demo.github_demo_client())
            with patch.object(mw, "demo_enabled", return_value=False):
                mw.MainWindow.open_gamebanana_catalog(window)
            self.assertIs(captured["args"][1], service.client)
            self.assertIsNone(captured["kwargs"]["github_client"])
        finally:
            for item in reversed(patches):
                item.stop()


if __name__ == "__main__":
    unittest.main()