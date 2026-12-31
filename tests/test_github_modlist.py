# GitHub mod list: parsing, the merged mods side, install and update records

import copy
import hashlib
import io
import json
import os
import tempfile
import time
import unittest
import zipfile
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from dreamsort.gamebanana.client import GBError
from dreamsort.gamebanana.links import read_record, update_record, write_record
from dreamsort.gamebanana.packages import inspect_package_groups
from dreamsort.gamebanana.policy import is_recomp_module, mode_for_profile
from dreamsort.gamebanana.updates import CURRENT, UPDATE, evaluate
from dreamsort.github import modlist
from dreamsort.github import records as github_records
from dreamsort.github.client import GitHubError
from dreamsort.github.updates import evaluate as evaluate_release
from dreamsort.ui import download_center
from dreamsort.ui.main_window import MainWindow
from dreamsort.ui.view.links import ViewLinksMixin
from dreamsort.workers import DownloadWorker

SHA = "a" * 64
ENTRY = {
    "id": "author/some-mod",
    "name": "Some Mod",
    "authors": ["Author", "Friend"],
    "description": "Bigger <hats> & more",
    "version": "1.2.0",
    "category": "frameworks",
    "targets": ["game"],
    "requires": {},
    "conflicts": {},
    "load": {"after": [], "before": []},
    "hasManifest": True,
    "owner": "Author",
    "repo": "Some-Mod",
    "tag": "v1.2.0",
    "asset": "SomeMod-1.2.0.zip",
    "download": "https://github.com/Author/Some-Mod/releases/download/"
                "v1.2.0/SomeMod-1.2.0.zip",
    "sha256": SHA,
    "size": 2048,
    "downloadCount": 3,
    "releasedAt": "2026-12-20T10:00:00Z",
    "pictures": ["thumbnails/author--some-mod-1.webp",
                 "thumbnails/author--some-mod-2.webp"],
}


def _entry(**changes):
    entry = copy.deepcopy(ENTRY)
    entry.update(changes)
    return {key: value for key, value in entry.items() if value is not None}


def _other(name, **changes):
    # a second entry with its own id and repo
    return _entry(
        id="author/" + name.lower(), name=name, repo=name,
        download="https://github.com/Author/%s/releases/download/v1.2.0/%s"
                 % (name, changes.get("asset", ENTRY["asset"])),
        **changes)


def _module(name="Visuals", **changes):
    return _other(name, **{"category": "", "targets": ["recomp"], **changes})


def _document(*entries, schema=1, modules=()):
    return {"schema": schema, "generatedAt": "2026-12-31T00:00:00Z",
            "mods": list(entries), "modules": list(modules)}


def _png():
    image = QImage(64, 36, QImage.Format_RGB32)
    image.fill(QColor("#3b6bc8"))
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


class _Response(io.BytesIO):
    status = 200

    def __init__(self, data, url=modlist.LIST_URL, kind="application/json"):
        super().__init__(data)
        self.url = url
        self.headers = Message()
        self.headers["Content-Type"] = kind
        self.headers["Content-Length"] = str(len(data))

    def geturl(self):
        return self.url


class ModListParsingTests(unittest.TestCase):
    def test_entry_becomes_a_catalog_item(self):
        item = modlist.parse_entry(ENTRY)
        self.assertEqual(item["mod_id"], "github:author/some-mod")
        self.assertTrue(modlist.is_listed(item["mod_id"]))
        self.assertFalse(modlist.is_listed("746222"))
        self.assertFalse(modlist.is_list_image("http://[broken"))
        self.assertEqual(item["author"], "Author, Friend")
        self.assertEqual(item["category"], "Frameworks/Libraries")
        self.assertEqual(item["updated_at"], "2026-12-20")
        self.assertEqual(item["page_url"],
                         "https://github.com/Author/Some-Mod/releases/tag/"
                         "v1.2.0")
        self.assertEqual(item["asset"]["digest"], "sha256:" + SHA)
        self.assertIn("author/some-mod", item["searchable"])
        self.assertEqual(
            item["preview_image_url"],
            "https://huss3a.github.io/mhgu-mod-registry/thumbnails/"
            "author--some-mod-1.webp")
        self.assertEqual(len(item["screenshot_urls"]), 2)

    def test_pictures_may_be_missing_old_or_foreign(self):
        old = modlist.parse_entry(_entry(
            pictures=None, thumbnail="thumbnails/one.webp"))
        self.assertEqual(len(old["screenshot_urls"]), 1)
        self.assertTrue(old["preview_image_url"].endswith(
            "/thumbnails/one.webp"))
        for changes in ({"pictures": None}, {"pictures": []},
                        {"pictures": "thumbnails/one.webp"},
                        {"pictures": [None, 3, "https://example.com/x.png",
                                      "//example.com/x.png", "http://[x"]}):
            with self.subTest(changes=changes):
                item = modlist.parse_entry(_entry(**changes))
                self.assertEqual(item["screenshot_urls"], [])
                # GitHub's own repo cover stands in
                self.assertEqual(
                    item["preview_image_url"],
                    "https://opengraph.githubassets.com/1/Author/Some-Mod")

    def test_entries_that_cannot_be_checked_are_left_out(self):
        for changes in (
                {"sha256": ""}, {"sha256": "abc"}, {"sha256": None},
                {"id": ""}, {"asset": ""}, {"tag": ""}, {"owner": "a/b"},
                {"download": "https://example.com/SomeMod.zip"},
                {"download": "http://github.com/Author/Some-Mod/releases/"
                             "download/v1/x.zip"},
                {"download": "https://github.com/Else/Some-Mod/releases/"
                             "download/v1/x.zip"}):
            with self.subTest(changes=changes):
                self.assertIsNone(modlist.parse_entry(_entry(**changes)))
        items = modlist.parse_list(_document(
            "junk", _entry(sha256=""), ENTRY, ENTRY))
        self.assertEqual([item["name"] for item in items], ["Some Mod"])

    def test_sparse_entry_still_works(self):
        item = modlist.parse_entry(_entry(
            authors=None, description=None, version=None, category=None,
            size="?", releasedAt="soon", hasManifest=False))
        self.assertEqual(item["author"], "Author")
        self.assertEqual(item["version"], "v1.2.0")
        self.assertEqual((item["size"], item["updated_at"]), (0, ""))

    def test_document_shape(self):
        self.assertEqual(modlist.parse_list(_document()), [])
        for data in ([], {}, {"schema": 1}, {"schema": 1, "mods": {}},
                     _document(ENTRY, schema=2)):
            with self.subTest(data=data), self.assertRaises(GitHubError):
                modlist.parse_list(data)

    def test_modules_come_from_their_own_list(self):
        document = _document(ENTRY, modules=[_module(), "junk", ENTRY])
        document["installerOnly"] = [_other("Setup", asset="Setup.exe")]
        items = modlist.parse_list(document)
        self.assertEqual(
            [(item["name"], item["category"]) for item in items],
            [("Some Mod", "Frameworks/Libraries"),
             ("Visuals", modlist.MODULE_CATEGORY)])
        self.assertEqual([is_recomp_module(item) for item in items],
                         [False, True])
        self.assertEqual(mode_for_profile(items[1]), "recomp")
        # older lists have no modules, and odd ones never hide the mods
        for modules in (None, {}, "x"):
            document["modules"] = modules
            self.assertEqual(len(modlist.parse_list(document)), 1)
        del document["modules"]
        self.assertEqual(len(modlist.parse_list(document)), 1)


class ModListClientTests(unittest.TestCase):
    def test_list_is_fetched_once_without_a_token(self):
        body = json.dumps(_document(ENTRY)).encode()
        client = modlist.ModListClient()
        with patch.object(modlist.urllib.request, "urlopen",
                          side_effect=lambda *_a, **_k: _Response(body)) \
                as urlopen:
            self.assertEqual(len(client.list_mods()), 1)
            self.assertEqual(len(client.list_mods()), 1)
        self.assertEqual(urlopen.call_count, 1)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, modlist.LIST_URL)
        self.assertFalse(request.has_header("Authorization"))
        profile = client.fetch_profile("github:author/some-mod")
        self.assertEqual(profile["description"],
                         "Bigger &lt;hats&gt; &amp; more")
        self.assertEqual(profile["files"][0]["name"], "SomeMod-1.2.0.zip")
        with self.assertRaises(GitHubError):
            client.fetch_profile("github:author/gone")

    def test_failures_become_github_errors(self):
        client = modlist.ModListClient()
        for effect in (OSError("offline"), [_Response(b"<html>")],
                       [_Response(b"{}", url="http://example.com/")]):
            with self.subTest(effect=effect), \
                    patch.object(modlist.urllib.request, "urlopen",
                                 side_effect=effect), \
                    self.assertRaises(GitHubError):
                client.list_mods()

    def test_images_only_come_from_the_list_or_github_covers(self):
        client = modlist.ModListClient()
        with self.assertRaises(GitHubError):
            client.fetch_image("https://example.com/x.png", 100)
        url = modlist.LIST_URL.replace("mods.json", "thumbnails/x.webp")
        for data, kind, good in ((b"x" * 100, "image/webp", True),
                                 (b"x" * 101, "image/webp", False),
                                 (b"", "image/webp", False),
                                 (b"x", "text/html", False)):
            with self.subTest(kind=kind, size=len(data)):
                opener = Mock()
                opener.open.return_value = _Response(data, url, kind)
                with patch.object(modlist.urllib.request, "build_opener",
                                  return_value=opener):
                    if good:
                        self.assertEqual(client.fetch_image(url, 100), data)
                    else:
                        with self.assertRaises(GitHubError):
                            client.fetch_image(url, 100)
        with self.assertRaises(GitHubError):
            modlist._ImageRedirectHandler().redirect_request(
                None, None, 302, "", {}, "https://example.com/x.png")

    def test_wrong_hash_never_reaches_the_installer(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = os.path.join(folder, "mod.zip")
            for expected, good in ((hashlib.sha256(b"mod").hexdigest(), True),
                                   (SHA, False)):
                with self.subTest(good=good):
                    worker = DownloadWorker({
                        "url": ENTRY["download"], "dest": dest,
                        "expected_sha256": expected})
                    worker._fetch_once = lambda _headers: _Response(b"mod")
                    finished, errors = [], []
                    worker.finished.connect(finished.append)
                    worker.error.connect(errors.append)
                    worker.work()
                    self.assertEqual(bool(finished), good)
                    self.assertEqual(bool(errors), not good)
                    self.assertEqual(os.path.exists(dest), good)
                    if good:
                        os.remove(dest)


class _GameBanana:
    def __init__(self, count=3, error=None):
        self.count, self.error = count, error

    def search_mods(self, query="", limit=None):
        if self.error is not None:
            raise self.error
        return [{"mod_id": str(500 + index), "name": "Banana %d" % index,
                 "searchable": "banana %d" % index, "category": "Skins",
                 "modified_at": 100 - index, "restricted": False}
                for index in range(self.count)]

    def search_tools(self, query="", limit=None):
        return [{"mod_id": "900", "name": "A Tool", "searchable": "a tool",
                 "restricted": False}]

    def fetch_profile(self, mod_id, force=False):
        return {"name": "Banana", "version": "1.0", "restricted": False,
                "files": [{"id": "1", "name": "mod.zip", "size": 10}]}

    def fetch_tool_profile(self, mod_id, force=False):
        return dict(self.fetch_profile(mod_id), kind="tool")

    def fetch_image(self, url, max_bytes=0):
        raise GBError("not a GameBanana image", retryable=False)


class _List(modlist.ModListClient):
    def __init__(self, *entries, error=None, delay=0, modules=()):
        super().__init__()
        self.entries, self.error, self.delay = entries, error, delay
        self.modules = modules
        self.image = _png()

    def _fetch_list(self):
        time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return _document(*self.entries, modules=self.modules)

    def fetch_image(self, url, max_bytes):
        return self.image


class ModsSideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait(self, predicate, timeout=6.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.005)
        self.fail("timed out waiting for the dialog")

    def open(self, gamebanana, mod_list, layout="cards3", kind="mods"):
        dialog = download_center.DownloadCenterDialog(
            None, gamebanana, "",
            prefs={"layout": layout, "gb_kind": kind},
            save_prefs=lambda _prefs: None, github_sources=[],
            github_client=Mock(is_demo=False), mod_list=mod_list)
        self.addCleanup(self.close, dialog)
        dialog.resize(1290, 840)
        dialog.show()
        dialog.gb_pane.search()
        return dialog, dialog.gb_pane

    def close(self, dialog):
        dialog.dispose()
        end = time.monotonic() + 0.2
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)

    def settled(self, pane):
        self.wait(lambda: not pane._gb_loading and not pane._list_loading
                  and (pane._profile is not None or not pane._filtered_items))

    @staticmethod
    def names(pane):
        return [item["name"] for item in pane._filtered_items]

    def pick_source(self, pane, value):
        pane.source.setCurrentIndex(pane.source.findData(value))

    def test_both_sources_share_the_list_and_can_be_filtered(self):
        dialog, pane = self.open(_GameBanana(), _List(ENTRY))
        self.settled(pane)
        self.assertEqual(
            self.names(pane),
            ["Some Mod", "Banana 0", "Banana 1", "Banana 2"])
        self.assertEqual(dialog.count_label.text(), "4 results")
        self.assertFalse(pane.source.isHidden())
        self.assertEqual(pane.cards["github:author/some-mod"].source.text(),
                         "GitHub")
        self.assertTrue(pane.cards["500"].source.isHidden())
        self.assertGreaterEqual(
            pane.category.findData("Frameworks/Libraries"), 0)
        self.pick_source(pane, "gamebanana")
        self.assertEqual(self.names(pane),
                         ["Banana 0", "Banana 1", "Banana 2"])
        self.pick_source(pane, "github")
        self.assertEqual(self.names(pane), ["Some Mod"])
        pane.search_edit.setText("nothing like this")
        pane._apply_filters()
        self.assertEqual(self.names(pane), [])
        self.assertEqual(dialog.count_label.text(), "0 results")

    def test_selected_mod_shows_its_details_and_queues_with_its_hash(self):
        for layout in download_center.LAYOUTS:
            with self.subTest(layout=layout):
                dialog, pane = self.open(_GameBanana(), _List(ENTRY), layout)
                self.settled(pane)
                pane._select_mod("github:author/some-mod")
                self.wait(lambda: len(pane._gallery_images) == 2)
                self.assertEqual(pane.title.text(), "Some Mod")
                self.assertEqual(pane.description.toPlainText(),
                                 "Bigger <hats> & more")
                self.assertEqual(pane.files.count(), 1)
                with patch.object(download_center,
                                  "open_external_url") as opened:
                    pane._open_mod_link()
                self.assertEqual(
                    opened.call_args.args[0],
                    "https://github.com/Author/Some-Mod/releases/tag/v1.2.0")
                requests, banana = [], []
                dialog.github_requested.connect(requests.extend)
                dialog.add_requested.connect(
                    lambda *args: banana.append(args))
                dialog.queue_btn.click()
                self.assertEqual(banana, [])
                self.assertEqual(len(requests), 1)
                self.assertEqual(requests[0]["kind"], "install")
                self.assertEqual(requests[0]["url"], ENTRY["download"])
                self.assertEqual(requests[0]["sha256"], SHA)
                github = requests[0]["record"]["github"]
                self.assertEqual(
                    (github["owner"], github["repo"], github["tag"],
                     github["asset"]),
                    ("Author", "Some-Mod", "v1.2.0", "SomeMod-1.2.0.zip"))

    def test_gamebanana_mods_still_queue_as_before(self):
        dialog, pane = self.open(_GameBanana(), _List(ENTRY))
        self.settled(pane)
        pane._select_mod("501")
        self.wait(lambda: pane._profile is not None)
        requests, banana = [], []
        dialog.github_requested.connect(requests.extend)
        dialog.add_requested.connect(lambda *args: banana.append(args))
        dialog.queue_btn.click()
        self.assertEqual((requests, banana), ([], [("501", ["1"])]))

    def test_mod_on_both_sites_is_shown_once(self):
        listed = _entry(gamebanana="https://gamebanana.com/mods/501")
        _dialog, pane = self.open(_GameBanana(), _List(listed))
        self.settled(pane)
        self.assertEqual(self.names(pane),
                         ["Banana 0", "Banana 1", "Banana 2"])
        self.pick_source(pane, "github")
        self.assertEqual(self.names(pane), ["Some Mod"])

    def test_rar_without_a_tool_points_to_github(self):
        rar = _other("Packed", asset="Packed.rar")
        for layout in ("cards3", "list"):
            with self.subTest(layout=layout), \
                    patch("dreamsort.gamebanana.policy.rar_backend",
                          return_value=None):
                dialog, pane = self.open(_GameBanana(0), _List(rar), layout)
                self.settled(pane)
                self.assertEqual(pane.files.count(), 0)
                self.assertFalse(dialog.queue_btn.isEnabled())
                self.assertIn("no RAR tool was found", pane.file_hint.text())
                with patch.object(download_center,
                                  "open_external_url") as opened:
                    pane.file_hint.linkActivated.emit("page")
                self.assertIn("github.com/Author/Packed",
                              opened.call_args.args[0])
        with patch("dreamsort.gamebanana.policy.rar_backend",
                   return_value=["7z"]):
            _dialog, pane = self.open(_GameBanana(0), _List(rar))
            self.settled(pane)
            self.assertEqual(pane.files.count(), 1)

    def test_engine_module_says_what_it_is_and_queues_like_a_mod(self):
        for layout in ("cards3", "list"):
            with self.subTest(layout=layout):
                dialog, pane = self.open(
                    _GameBanana(0), _List(modules=[_module()]), layout)
                self.settled(pane)
                self.assertGreaterEqual(
                    pane.category.findData(modlist.MODULE_CATEGORY), 0)
                self.assertIn("only use it if you trust its creator",
                              pane.file_hint.text())
                requests = []
                dialog.github_requested.connect(requests.extend)
                dialog.queue_btn.click()
                self.assertEqual(requests[0]["kind"], "install")
                self.assertEqual(requests[0]["sha256"], SHA)
        # a mod carries no such note
        _dialog, pane = self.open(_GameBanana(0), _List(ENTRY))
        self.settled(pane)
        self.assertNotIn("trust", pane.file_hint.text())

    def test_modules_are_only_listed_in_recomp_mode(self):
        for mode, names in (("recomp", ["Some Mod", "Visuals"]),
                            ("eden", ["Some Mod"]),
                            ("ryujinx", ["Some Mod"])):
            with self.subTest(mode=mode), \
                    patch("dreamsort.ui.main_window.DownloadCenterDialog",
                          side_effect=InterruptedError) as dialog, \
                    patch("dreamsort.ui.main_window.demo_enabled",
                          return_value=False):
                window = SimpleNamespace(
                    view=SimpleNamespace(mode=mode), github=None,
                    gb_service=Mock(), _gb_catalog_dialog=None)
                with self.assertRaises(InterruptedError):
                    MainWindow.open_gamebanana_catalog(window)
                client = dialog.call_args.kwargs["mod_list"]
                client._fetch_list = lambda: _document(
                    ENTRY, modules=[_module()])
                self.assertEqual(
                    [item["name"] for item in client.list_mods()], names)

    def test_engine_module_that_is_not_a_zip_points_to_github(self):
        for asset in ("Visuals.7z", "Visuals.rar"):
            with self.subTest(asset=asset), \
                    patch("dreamsort.gamebanana.policy.rar_backend",
                          return_value=["7z"]):
                dialog, pane = self.open(
                    _GameBanana(0), _List(modules=[_module(asset=asset)]))
                self.settled(pane)
                self.assertEqual(pane.files.count(), 0)
                self.assertFalse(dialog.queue_btn.isEnabled())
                self.assertIn("is not a .zip", pane.file_hint.text())
                self.assertIn("href", pane.file_hint.text())

    def test_list_trouble_leaves_gamebanana_alone(self):
        for mod_list, note in (
                (_List(error=GitHubError("Could not reach it")), True),
                (_List(error=RuntimeError("anything")), True),
                (_List(), False)):
            with self.subTest(note=note):
                dialog, pane = self.open(_GameBanana(), mod_list)
                self.settled(pane)
                self.assertEqual(self.names(pane),
                                 ["Banana 0", "Banana 1", "Banana 2"])
                self.assertFalse(dialog.demo_active())
                self.assertTrue(pane.search_action.isEnabled())
                self.assertEqual(
                    dialog.count_label.text(),
                    "3 results · GitHub mods could not be loaded." if note
                    else "3 results")

    def test_slow_list_joins_without_losing_the_place(self):
        _dialog, pane = self.open(_GameBanana(40), _List(ENTRY, delay=0.6))
        self.wait(lambda: pane._profile is not None)
        self.assertEqual(len(pane._filtered_items), 40)
        pane._change_page(1)
        pane._select_mod("530")
        self.settled(pane)
        self.assertEqual(len(pane._filtered_items), 41)
        self.assertEqual((pane._page, pane._selected_mod_id), (1, "530"))

    def test_gamebanana_down_still_shows_the_list(self):
        down = GBError("Could not reach GameBanana: refused")
        for delay in (0, 0.2):
            with self.subTest(delay=delay):
                dialog, pane = self.open(_GameBanana(error=down),
                                         _List(ENTRY, delay=delay))
                self.wait(lambda: pane._profile is not None)
                self.assertEqual(self.names(pane), ["Some Mod"])
                self.assertFalse(dialog.demo_active())
                self.assertTrue(dialog.count_label.text().startswith(
                    "1 result · "))
        # with both gone the offline demo steps in, as it always did
        dialog, pane = self.open(
            _GameBanana(error=down), _List(error=GitHubError("down")))
        self.wait(dialog.demo_active)
        self.settled(pane)
        self.assertTrue(pane.source.isHidden())
        self.assertFalse(pane._list_items)

    def test_tools_side_has_no_github_mods(self):
        _dialog, pane = self.open(_GameBanana(), _List(ENTRY), kind="tools")
        self.settled(pane)
        self.assertEqual(self.names(pane), ["A Tool"])
        self.assertTrue(pane.source.isHidden())
        pane.kind_buttons["mods"].click()
        self.settled(pane)
        self.assertIn("Some Mod", self.names(pane))
        self.assertFalse(pane.source.isHidden())


class SameReleaseTwiceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.github = {"owner": "Author", "repo": "Some-Mod",
                       "tag": "v1.0.0", "asset": "SomeMod-1.0.0.zip"}
        self.release = {"tag": "v1.1.0", "assets": [
            {"name": "SomeMod-1.1.0.zip", "url": "https://github.com/x"}]}
        self.page = {"version": "1.1.0", "files": [
            {"id": "42", "name": "SomeMod-1.1.0.zip", "version": "1.1.0"}]}

    def manifest(self, version):
        (self.folder / "manifest.json").write_text(json.dumps({
            "id": "author/some-mod", "version": version,
            "gamebananalink": "https://gamebanana.com/mods/123",
        }), encoding="utf-8")

    def test_after_a_github_update_gamebanana_does_not_repeat_it(self):
        linked = {"gb_mod_id": "123", "gb_file_id": "41",
                  "gb_known_file_ids": ["41"], "github": self.github}
        for old in ({"github": self.github}, linked):
            with self.subTest(old=old):
                self.manifest("1.0.0")
                write_record(str(self.folder), old)
                self.assertEqual(
                    evaluate(update_record(str(self.folder)), self.page)[0],
                    UPDATE)
                record = github_records.keep_gamebanana(str(self.folder), {
                    "github": dict(self.github, tag="v1.1.0"),
                    "version": "v1.1.0"})
                self.manifest("1.1.0")
                write_record(str(self.folder), record)
                record = update_record(str(self.folder))
                self.assertEqual(record["gb_mod_id"], "123")
                self.assertEqual(evaluate(record, self.page)[0], CURRENT)
                newer = {"version": "1.2.0", "files": [
                    dict(self.page["files"][0], id="43", version="1.2.0")]}
                self.assertEqual(evaluate(record, newer)[0], UPDATE)

    def test_after_a_gamebanana_update_github_does_not_repeat_it(self):
        write_record(str(self.folder), {"github": self.github})
        self.assertEqual(evaluate_release(
            read_record(str(self.folder)), self.release)[0],
            "update_available")
        view = SimpleNamespace(
            mode="eden", _mod_folder=lambda _id: str(self.folder),
            _scanning=False, current_state="idle")
        for version, expected in (("1.1.0", "up_to_date"),
                                  ("", "update_available"),
                                  ("0.9", "update_available")):
            with self.subTest(version=version):
                payload = {"context": {"update_mod_id": "mod"},
                           "record": {"gb_mod_id": "123",
                                      "version": version}}
                MainWindow._on_gb_archive(SimpleNamespace(
                    view=view, _prepare_gb_package=Mock()), payload)
                self.assertEqual(evaluate_release(
                    payload["record"], self.release)[0], expected)


class ListInstallTests(unittest.TestCase):
    def test_release_without_a_manifest_installs_as_is(self):
        from dreamsort.workers.install import InstallWorker
        with tempfile.TemporaryDirectory() as folder:
            archive = os.path.join(folder, "mod.zip")
            with zipfile.ZipFile(archive, "w") as handle:
                handle.writestr("SomeMod/romfs/data.bin", "x")
            target = os.path.join(folder, "mods")
            staging = os.path.join(target, "ds_drop_test")
            os.makedirs(staging)
            item = modlist.parse_entry(_entry(hasManifest=False))
            request = download_center.GitHubPane._request_for(
                {"role": "install", "asset": item["asset"]},
                {"tag": item["tag"], "html_url": item["page_url"]}, item)
            worker = InstallWorker([{
                "kind": "zip", "src": archive, "dest": staging,
                "commit": {"target_dir": target, "dest_name": "Some Mod",
                           "display_name": "Some Mod",
                           "record": request["record"]}}])
            results = []
            worker.finished.connect(results.append)
            worker.work()
            self.assertEqual(results[0]["errors"], [])
            installed = os.path.join(target, "Some Mod")
            self.assertTrue(os.path.isfile(
                os.path.join(installed, "romfs", "data.bin")))
            self.assertEqual(
                read_record(installed)["github"]["repo"], "Some-Mod")

    def test_module_folder_is_named_after_its_own_library(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = os.path.join(folder, "module.zip")
            with zipfile.ZipFile(archive, "w") as handle:
                for name in ("a_loader.dll", "fsr4.dll", "z_other.dll",
                             "LICENSE.txt"):
                    handle.writestr("fsr4/" + name, "x")
            groups = inspect_package_groups(archive)
            self.assertEqual(len(groups), 1)
            self.assertEqual(groups[0]["install_kind"], "module")
            self.assertEqual(groups[0]["module_name"], "fsr4")
            self.assertEqual(len(groups[0]["member_paths"]), 4)


class ModuleUpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = temporary.name
        write_record(self.folder, {"github": {
            "owner": "Author", "repo": "Visuals", "tag": "v1.0.0",
            "asset": "Visuals-1.0.0.zip"}})
        self.service, self.github = Mock(), Mock()
        window = SimpleNamespace(
            github=self.github, gb_service=self.service,
            updater=SimpleNamespace(prefs={}))
        self.view = SimpleNamespace(
            mode="recomp", mod_rows={}, module_rows={"visuals": None},
            window=lambda: window, _emulator_running=lambda: False,
            _mod_folder=lambda _id: None, _updates_root=lambda: "root",
            _module_folder=lambda name: (
                self.folder if name == "visuals" else None),
            _status=lambda _text: None)

    def test_installed_module_is_checked_and_updated_in_its_folder(self):
        records = ViewLinksMixin._github_records(self.view)
        self.assertEqual(list(records), ["engine_module:visuals"])
        self.assertEqual(
            github_records.source(records["engine_module:visuals"])["repo"],
            "Visuals")
        self.github.prepare_install.return_value = {
            "url": "https://github.com/x", "name": "Visuals-1.1.0.zip",
            "context": {"update_mod_id": "engine_module:visuals"},
            "record": {"github": {"tag": "v1.1.0"}, "version": "v1.1.0"}}
        ViewLinksMixin._update_from_github(self.view, "engine_module:visuals")
        self.github.prepare_install.assert_called_once_with(
            "engine_module:visuals", want_asset="")
        context = self.service.install_archive.call_args.kwargs["context"]
        self.assertEqual(context["update_dir"], self.folder)
        self.assertEqual(context["update_mod_id"], "engine_module:visuals")

    def test_switching_to_recomp_installs_only_after_its_scan(self):
        built = SimpleNamespace(
            mode="recomp", _scanning=False, current_state="idle",
            save_config=Mock(), _install_downloaded=Mock())
        built.run_scan = lambda: setattr(built, "_scanning", True)
        group = {"id": "module:visuals", "install_kind": "module"}
        window = SimpleNamespace(
            view=SimpleNamespace(mode="eden"),
            _choose_gb_groups=Mock(return_value=[group]))
        window._build_view = lambda _mode: setattr(window, "view", built)
        window._install_after_scan = (
            lambda payload: MainWindow._install_after_scan(window, payload))
        payload = {"archive": "visuals.zip"}
        with patch("dreamsort.ui.main_window.dialogs.confirm",
                   return_value=True), \
                patch("dreamsort.ui.main_window.QTimer.singleShot") as later:
            MainWindow._resolve_gb_package_groups(window, payload, [group])
            built._install_downloaded.assert_not_called()
            built._scanning = False
            later.call_args.args[1]()
        built._install_downloaded.assert_called_once_with(
            "visuals.zip", payload)
        self.assertEqual(payload["selected_groups"], [group])

    def test_other_modes_keep_the_recomp_folder(self):
        from dreamsort.ui.view import core
        for mode, expected in (("eden", "D:/recomp"), ("recomp", "D:/new")):
            with self.subTest(mode=mode):
                view = Mock(mode=mode, display_path="D:/new", rules_overrides={},
                            mod_folders={}, auto_sort_state={}, splitter=None,
                            pack_muted=set(), _download_strip_height=None,
                            _saved_paths={"recomp": "D:/recomp"})
                with patch.object(core, "read_config", return_value={}), \
                        patch.object(core, "write_config") as write:
                    core.ViewCoreMixin.save_config(view)
                self.assertEqual(
                    write.call_args.args[0]["recomp_root"], expected)


if __name__ == "__main__":
    unittest.main()
