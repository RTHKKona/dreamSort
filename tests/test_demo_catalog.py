# offline demo (bootleg) catalog: data completeness, loopback files, dialog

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

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from dreamsort.gamebanana import demo
from dreamsort.gamebanana.client import GBError
from dreamsort.gamebanana.packages import inspect_package_groups
from dreamsort.gamebanana.policy import check_profile, check_tool_profile
from dreamsort.gamebanana.updates import current_files, current_tool_files
from dreamsort.toolbox import registry as tool_registry
from dreamsort.ui import download_center
from dreamsort.ui import main_window as mw


class DemoCatalogDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.client = demo.demo_client()

    def test_search_records_match_live_shape(self):
        mods = self.client.search_mods()
        tools = self.client.search_tools()
        self.assertGreaterEqual(len(mods), 12)
        self.assertGreaterEqual(len(tools), 2)
        live_keys = {"mod_id", "name", "searchable", "updated_at",
                     "created_at", "modified_at", "category",
                     "super_category", "tags", "restricted",
                     "page_url", "preview_image_url"}
        for record in mods:
            self.assertTrue(live_keys <= set(record), record["name"])
            self.assertTrue(record["mod_id"].isdigit())
            self.assertIn(record["name"].casefold(), record["searchable"])
            self.assertTrue(record["page_url"].startswith(
                "https://gamebanana.com/mods/"))
        for record in tools:
            self.assertEqual(record.get("kind"), "tool")
            self.assertEqual(record["tool_id"], record["mod_id"])
            self.assertTrue(record["page_url"].startswith(
                "https://gamebanana.com/tools/"))
        hits = self.client.search_mods("jaggi")
        self.assertTrue(hits)
        self.assertTrue(all("jaggi" in item["searchable"] for item in hits))
        self.assertEqual(self.client.search_mods("no-such-bootleg"), [])
        self.assertEqual(len(self.client.search_mods("", limit=3)), 3)
        # sort orders have real spread to sort by
        modified = [item["modified_at"] for item in mods]
        self.assertGreater(len(set(modified)), 6)
        self.assertNotEqual(
            sorted(mods, key=lambda item: item["name"]),
            sorted(mods, key=lambda item: item["modified_at"]))
        self.assertEqual(
            len([item for item in mods if item["restricted"]]), 1)
        self.assertTrue(any(not item["preview_image_url"] for item in mods))

    def test_every_profile_carries_real_fields(self):
        blocked = {"9100012": "under construction",
                   "9100013": "not zip, 7z or rar"}
        categories = set()
        for record in self.client.search_mods():
            profile = self.client.fetch_profile(record["mod_id"])
            self.assertEqual(profile["mod_id"], record["mod_id"])
            self.assertEqual(profile["name"], record["name"])
            self.assertTrue(profile["author"])
            self.assertTrue(profile["version"])
            self.assertEqual(profile["category"], record["category"])
            self.assertEqual(profile["super_category"],
                             record["super_category"])
            self.assertEqual(profile["tags"], record["tags"])
            self.assertEqual(profile["game"]["id"], "17088")
            self.assertEqual(profile["game"]["abbrev"], "MHGU")
            self.assertTrue(profile["text"])
            self.assertTrue(profile["description"])
            self.assertTrue(profile["files"])
            self.assertFalse(profile["remote_install"])
            self.assertEqual(profile["preview_image_url"],
                             (profile["screenshot_urls"] or [""])[0])
            categories.add(profile["category"])
            reason = check_profile(profile)
            if record["mod_id"] in blocked:
                self.assertIn(blocked[record["mod_id"]], reason or "")
                continue
            self.assertIsNone(reason, record["name"])
            files = current_files(profile)
            self.assertTrue(files, record["name"])
            for item in files:
                data = self.client._archive(item["id"])
                self.assertEqual(len(data), item["size"])
                self.assertEqual(hashlib.md5(data).hexdigest(), item["md5"])
                self.assertTrue(item["url"].startswith("http://127.0.0.1:"))
                self.assertTrue(item["url"].endswith("/dl/" + item["id"]))
        self.assertGreaterEqual(len(categories), 6)
        # tools pass the tool gate and carry executable entries
        for record in self.client.search_tools():
            profile = self.client.fetch_tool_profile(record["tool_id"])
            self.assertEqual(profile.get("kind"), "tool")
            self.assertIsNone(check_tool_profile(profile))
            self.assertTrue(current_tool_files(profile))

    def test_versioned_files_group_like_live_pages(self):
        fraud = self.client.fetch_profile("9100001")
        names = [item["name"] for item in current_files(fraud)]
        self.assertEqual(len(names), 2)
        self.assertNotIn("JaggiTaxFraud_v1.3.0.zip", names)
        pack = self.client.fetch_profile("9100011")
        names = [item["name"] for item in current_files(pack)]
        self.assertEqual(len(names), 2)
        self.assertTrue(all("Part" in name for name in names))
        self.assertNotIn("BootlegTextures_v2.9.0_full.zip", names)
        rent = self.client.fetch_profile("9100009")
        self.assertEqual([item["version"] for item in current_files(rent)],
                         ["2.0.0"])

    def test_screenshots_are_generated_pngs_for_every_mod(self):
        rendered = set()
        for record in self.client.search_mods():
            profile = self.client.fetch_profile(record["mod_id"])
            urls = profile["screenshot_urls"]
            if not urls:
                self.assertEqual(profile["preview_image_url"], "")
                self.assertEqual(record["name"], "No Screenshots Mod")
                continue
            for url in urls:
                data = self.client.fetch_image(
                    url, max_bytes=download_center.MAX_PREVIEW_IMAGE_BYTES)
                self.assertTrue(data.startswith(b"\x89PNG"))
                image = QImage.fromData(QByteArray(data))
                self.assertFalse(image.isNull(), url)
                self.assertEqual((image.width(), image.height()), (640, 360))
                rendered.add(hashlib.md5(data).hexdigest())
        self.assertGreaterEqual(len(rendered), 25)
        with self.assertRaises(GBError):
            self.client.fetch_image("https://images.gamebanana.com/demo/x/0.png")

    def test_archives_serve_over_loopback_and_inspect(self):
        profile = self.client.fetch_profile("9100001")
        main_file = profile["files"][0]
        fetched = urllib.request.urlopen(main_file["url"], timeout=5).read()
        self.assertEqual(len(fetched), main_file["size"])
        self.assertEqual(hashlib.md5(fetched).hexdigest(), main_file["md5"])
        names = zipfile.ZipFile(io.BytesIO(fetched)).namelist()
        self.assertIn("manifest_dreamsort.json", names)
        self.assertTrue(any(name.startswith("romfs/data/bootleg/")
                            for name in names))
        folder = tempfile.mkdtemp()
        archive = os.path.join(folder, "main.zip")
        with open(archive, "wb") as handle:
            handle.write(fetched)
        groups = inspect_package_groups(archive, profile)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["install_kind"], "mod")
        self.assertTrue(groups[0]["has_manifest"])
        self.assertEqual(groups[0]["manifest"]["id"],
                         "bootleg/great-jaggi-tax-fraud-simulator")

        plain = self.client.fetch_profile("9100002")
        data = urllib.request.urlopen(plain["files"][0]["url"],
                                      timeout=5).read()
        self.assertNotIn("manifest_dreamsort.json", zipfile.ZipFile(
            io.BytesIO(data)).namelist())
        archive = os.path.join(folder, "plain.zip")
        with open(archive, "wb") as handle:
            handle.write(data)
        groups = inspect_package_groups(archive, plain)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["install_kind"], "mod")
        self.assertFalse(groups[0]["has_manifest"])

        plugin = self.client.fetch_profile("9100014")
        data = urllib.request.urlopen(plugin["files"][0]["url"],
                                      timeout=5).read()
        self.assertTrue(any(
            name.startswith("romfs/nativeNX/plugins/")
            and name.endswith(".nro")
            for name in zipfile.ZipFile(io.BytesIO(data)).namelist()))

        tool = self.client.fetch_tool_profile("9300001")
        data = urllib.request.urlopen(tool["files"][0]["url"],
                                      timeout=5).read()
        archive = os.path.join(folder, "tool.zip")
        with open(archive, "wb") as handle:
            handle.write(data)
        info = tool_registry.inspect_archive(archive)
        self.assertEqual(info["executables"], ["BootlegSaveScrambler.exe"])

        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(
                "%s/dl/0000000" % self.client._ensure_server(), timeout=5)
        self.assertEqual(caught.exception.code, 404)

    def test_download_worker_accepts_demo_loopback_url(self):
        from dreamsort.workers.download import DownloadWorker

        profile = self.client.fetch_profile("9100001")
        item = profile["files"][0]
        dest = os.path.join(tempfile.mkdtemp(), item["name"])
        worker = DownloadWorker({
            "url": item["url"], "dest": dest, "file_id": item["id"],
            "expected_md5": item["md5"], "expected_sha256": "",
            "name": item["name"], "portable": "", "label": item["name"],
            "profile": profile, "file": item, "context": {},
        })
        done, errors = [], []
        worker.finished.connect(done.append)
        worker.error.connect(errors.append)
        worker.work()
        self.assertEqual(errors, [])
        self.assertEqual(len(done), 1)
        with open(dest, "rb") as handle:
            self.assertEqual(hashlib.md5(handle.read()).hexdigest(),
                             item["md5"])

    def test_demo_switch_reads_env_then_config(self):
        with patch.dict(os.environ, {demo.ENV_FLAG: "1"}), \
                patch.object(demo, "read_config", return_value={}):
            self.assertTrue(demo.demo_enabled())
        with patch.dict(os.environ, {demo.ENV_FLAG: "off"}), \
                patch.object(demo, "read_config",
                             return_value={"download_view": {"demo": True}}):
            self.assertFalse(demo.demo_enabled())
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(demo.ENV_FLAG, None)
            with patch.object(demo, "read_config",
                              return_value={"download_view": {"demo": True}}):
                self.assertTrue(demo.demo_enabled())
            with patch.object(demo, "read_config", return_value={}):
                self.assertFalse(demo.demo_enabled())

    def test_unreachable_message_matches_network_error_codes(self):
        for code in (30, 31, 32, 33):
            self.assertTrue(demo.is_unreachable_message(
                "[E%d] localized text" % code), code)
        for code in (34, 35, 36, 0):
            self.assertFalse(demo.is_unreachable_message(
                "[E%d] localized text" % code), code)
        self.assertFalse(demo.is_unreachable_message("something else"))


class DemoCatalogDialogTests(unittest.TestCase):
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

    def open_dialog(self, client):
        dialog = download_center.DownloadCenterDialog(
            None, client, "",
            prefs={"layout": "cards3", "desc_minimised": False,
                   "gb_kind": "mods", "gh_source": ""},
            save_prefs=lambda _prefs: None)
        dialog.gh_pane.start = lambda: None
        dialog.resize(1290, 840)
        dialog.show()
        self.pump(0.05)
        return dialog

    def test_demo_dialog_searches_shows_gallery_and_queues(self):
        client = demo.demo_client()
        expected = len(client.search_mods())
        dialog = self.open_dialog(client)
        try:
            self.assertTrue(dialog.demo_active())
            self.assertIn("Offline Demo", dialog.windowTitle())
            dialog.start()
            pane = dialog.gb_pane
            self.wait_until(
                lambda: len(pane._items) == expected
                and pane._profile is not None)
            self.assertEqual(pane.search_edit.placeholderText(),
                             "Search offline demo mods")
            self.assertTrue(dialog.count_label.text().startswith(
                "Offline demo \u00b7 "))
            self.assertIn("%d results" % expected, dialog.count_label.text())
            first = client.fetch_profile(pane._selected_mod_id)
            self.assertEqual(pane.title.text(), first["name"])
            self.assertEqual(pane.title.property("link"), "false")
            self.assertEqual(len(pane.cards), expected)
            self.wait_until(
                lambda: len(pane._gallery_images)
                == len(first["screenshot_urls"]))
            self.wait_until(
                lambda: all((url, download_center.MAX_PREVIEW_IMAGE_BYTES)
                            in pane._image_cache
                            for url in pane._preview_urls.values()))
            self.assertEqual(pane.meta_label.text().count("\u00b7"), 5)

            # filters, restriction flag and file list are live
            pane.category.setCurrentText("Skins")
            self.pump(0.05)
            self.assertTrue(pane._filtered_items)
            self.assertTrue(all(item["category"] == "Skins"
                                for item in pane._filtered_items))
            pane.category.setCurrentIndex(0)
            restricted = next(item for item in pane._items
                              if item["restricted"])
            pane._select_mod(restricted["mod_id"])
            self.wait_until(
                lambda: pane._profile is not None
                and pane._profile["mod_id"] == restricted["mod_id"]
                and pane.files.count() > 0)
            self.assertTrue(pane._restricted)
            self.assertTrue(pane.blur_nsfw.isChecked())

            # queueing emits the selected file ids
            emitted = []
            dialog.add_requested.connect(
                lambda mod_id, ids: emitted.append((mod_id, ids)))
            self.assertTrue(dialog.queue_btn.isEnabled())
            pane.add_to_queue()
            self.pump(0.05)
            self.assertEqual(len(emitted), 1)
            self.assertEqual(emitted[0][0], restricted["mod_id"])
            self.assertTrue(emitted[0][1])
            self.assertFalse(dialog.queue_btn.isEnabled())

            # tools kind swaps the data set and placeholder
            pane.kind_buttons["tools"].click()
            self.wait_until(
                lambda: pane._items
                and all(item.get("kind") == "tool" for item in pane._items))
            self.assertEqual(pane.search_edit.placeholderText(),
                             "Search offline demo tools")
            self.wait_until(lambda: pane._profile is not None
                            and pane._profile.get("kind") == "tool")
        finally:
            dialog.dispose()
            self.pump(0.25)

    def test_dialog_falls_back_to_demo_when_gamebanana_unreachable(self):
        class DeadClient:
            def search_mods(self, query="", limit=None):
                raise GBError("Could not reach GameBanana: connection refused")

            search_tools = search_mods

            def fetch_profile(self, mod_id):
                raise GBError("Could not reach GameBanana")

            def fetch_tool_profile(self, tool_id):
                raise GBError("Could not reach GameBanana")

            def fetch_image(self, url, max_bytes=0):
                raise GBError("Could not reach GameBanana")

        expected = len(demo.demo_client().search_mods())
        dialog = self.open_dialog(DeadClient())
        try:
            self.assertFalse(dialog.demo_active())
            self.assertEqual(dialog.windowTitle(), "Mod Downloader")
            dialog.start()
            self.wait_until(lambda: dialog.demo_active())
            pane = dialog.gb_pane
            self.wait_until(lambda: len(pane._items) == expected
                            and pane._profile is not None)
            self.assertIn("Offline Demo", dialog.windowTitle())
            self.assertTrue(dialog.count_label.text().startswith(
                "Offline demo \u00b7 "))
            self.assertEqual(pane.search_edit.placeholderText(),
                             "Search offline demo mods")
            self.assertEqual(len(pane.cards), expected)
        finally:
            dialog.dispose()
            self.pump(0.25)

    def test_other_errors_do_not_trigger_the_fallback(self):
        class GoneClient:
            def search_mods(self, query="", limit=None):
                raise GBError("GameBanana returned 404 for that page.",
                              status=404, gone=True, retryable=False)

            search_tools = search_mods

            def fetch_image(self, url, max_bytes=0):
                raise GBError("GameBanana returned 404")

            fetch_profile = fetch_image
            fetch_tool_profile = fetch_image

        dialog = self.open_dialog(GoneClient())
        try:
            dialog.start()
            self.pump(0.3)
            self.assertFalse(dialog.demo_active())
            self.assertEqual(dialog.windowTitle(), "Mod Downloader")
        finally:
            dialog.dispose()
            self.pump(0.25)

    def test_toggle_and_queue_hand_the_demo_client_over(self):
        saved = {}
        messages = []
        view = mw.DreamSortView.__new__(mw.DreamSortView)
        view.status_label = SimpleNamespace(setText=messages.append)
        with patch("dreamsort.ui.view.shell.read_view_prefs",
                   return_value={"demo": False}), \
                patch("dreamsort.ui.view.shell.write_view_prefs",
                      side_effect=lambda prefs: saved.update(prefs)):
            mw.DreamSortView._toggle_demo_catalog(view, True)
            self.assertTrue(saved.get("demo"))
            mw.DreamSortView._toggle_demo_catalog(view, False)
            self.assertFalse(saved.get("demo"))
        self.assertEqual(len(messages), 2)
        self.assertIn("enabled", messages[0])
        self.assertIn("disabled", messages[1])

        service = SimpleNamespace(
            has_active_file=lambda _file_id: False,
            queue_catalog_files=Mock(), queue_tool_files=Mock())
        view = mw.MainWindow.__new__(mw.MainWindow)
        view.view = SimpleNamespace(
            mode="recomp", recomp=SimpleNamespace(mods_path="mods"))
        view.gb_service = service
        view._gb_catalog_dialog = SimpleNamespace(demo_active=lambda: True)
        mw.MainWindow._queue_gb_catalog_files(view, "9100001", ["9200001"])
        args, kwargs = service.queue_catalog_files.call_args
        self.assertEqual(args, ("9100001", ["9200001"]))
        self.assertIs(kwargs["client"], demo.demo_client())
        mw.MainWindow._queue_gb_tool_files(view, "9300001", ["9300101"])
        args, kwargs = service.queue_tool_files.call_args
        self.assertEqual(args, ("9300001", ["9300101"]))
        self.assertIs(kwargs["client"], demo.demo_client())

        view._gb_catalog_dialog = SimpleNamespace(demo_active=lambda: False)
        mw.MainWindow._queue_gb_catalog_files(view, "123", ["456"])
        _args, kwargs = service.queue_catalog_files.call_args
        self.assertIsNone(kwargs["client"])


if __name__ == "__main__":
    unittest.main()