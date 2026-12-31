# tests for GitHub updater parity, installer awareness, tools, gif and icons

import json
import os
import struct
import tempfile
import time
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QMovie
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from dreamsort import update_overview
from dreamsort.github import (
    cache as gh_cache, installer_watch, records as github_records,
)
from dreamsort.github import plan as github_plan
from dreamsort.github import updates as gh_updates
from dreamsort.github.catalog import (
    asset_role, installer_asset, is_installer_managed, release_options,
)
from dreamsort.github.client import parse_release
from dreamsort.github.service import GitHubUpdates
from dreamsort.storage import config_path
from dreamsort.toolbox import registry as tool_registry
from dreamsort.ui import dialogs, icons, scale as ui_scale, theme, theme_store
from dreamsort.ui.download_center import GitHubPane
from dreamsort.ui.main_window import MainWindow

APP = QApplication.instance() or QApplication([])

OWNER = "someone"
REPO = "coolmod"
REPO_KEY = "someone/coolmod"


def make_asset(name, asset_id=1, digest="", size=100):
    return {"id": asset_id, "name": name, "url": "https://example.invalid/" + name,
            "size": size, "digest": digest}


def make_release(tag="v1.1", assets=None):
    return {"owner": OWNER, "repo": REPO, "tag": tag, "name": tag,
            "html_url": "https://github.com/someone/coolmod/releases/" + tag,
            "assets": assets if assets is not None else [make_asset("coolmod.zip")]}


def make_record(tag="v1.0", asset="coolmod.zip", sha256="", asset_id=0):
    return {"github": {"owner": OWNER, "repo": REPO, "tag": tag, "asset": asset,
                       "sha256": sha256, "asset_id": asset_id}}


class GitHubCompareTests(unittest.TestCase):
    def test_parse_release_keeps_asset_id_and_digest(self):
        raw = {"tag_name": "v2.0", "name": "Two", "html_url": "u",
               "assets": [{"id": 4242, "name": "a.zip",
                           "browser_download_url": "https://x/a.zip",
                           "size": 12, "digest": "sha256:ABCD"}]}
        rel = parse_release(raw, "o", "r")
        self.assertEqual(rel["assets"][0]["id"], 4242)
        self.assertEqual(rel["assets"][0]["digest"], "sha256:ABCD")

    def test_tag_bump_digest_and_asset_id_changes(self):
        asset = make_asset("coolmod-1.1.zip", asset_id=20, digest="sha256:aaa")
        rel = make_release("v1.1", [asset])
        status, picked, options = gh_updates.evaluate_full(
            make_record("v1.0", "coolmod-1.0.zip", sha256="old", asset_id=10), rel)
        self.assertEqual(status, gh_updates.UPDATE)
        self.assertEqual(picked["name"], "coolmod-1.1.zip")
        self.assertEqual(options, [])

        rec = make_record("v1.1", "coolmod.zip", sha256="bbb", asset_id=7)
        rel_same = make_release("v1.1", [
            make_asset("coolmod.zip", asset_id=8, digest="sha256:bbb")])
        status, _asset, _opts = gh_updates.evaluate_full(rec, rel_same)
        self.assertEqual(status, gh_updates.UPDATE)

        rel_digest = make_release("v1.1", [
            make_asset("coolmod.zip", asset_id=7, digest="sha256:newhash")])
        status, _a, _o = gh_updates.evaluate_full(rec, rel_digest)
        self.assertEqual(status, gh_updates.UPDATE)

        rel_current = make_release("v1.1", [
            make_asset("coolmod.zip", asset_id=7, digest="sha256:bbb")])
        status, asset_none, _o = gh_updates.evaluate_full(rec, rel_current)
        self.assertEqual(status, gh_updates.CURRENT)
        self.assertIsNone(asset_none)

    def test_legacy_record_without_digest_not_flagged_on_same_tag(self):
        rel = make_release("v1.0", [
            make_asset("coolmod.zip", asset_id=99, digest="sha256:xyz")])
        status, _asset, _opts = gh_updates.evaluate_full(
            make_record("v1.0", "coolmod.zip"), rel)
        self.assertEqual(status, gh_updates.CURRENT)

    def test_multi_asset_choice_and_exact_asset_match(self):
        rel = make_release("v1.1", [
            make_asset("Pack-1.1.zip", asset_id=1, size=50),
            make_asset("Pack-1.1-HD.zip", asset_id=2, size=90),
        ])
        status, _asset, options = gh_updates.evaluate_full(
            make_record("v1.0", ""), rel)
        self.assertEqual(status, gh_updates.CHOICE)
        self.assertEqual(len(options), 2)
        self.assertEqual(options[0]["id"], "1")
        self.assertEqual(options[0]["size"], 50)

        # exact asset name recorded on install avoids a choice prompt
        status, picked, options = gh_updates.evaluate_full(
            make_record("v1.0", "Pack-1.1.zip", sha256="old"), rel)
        self.assertEqual(status, gh_updates.UPDATE)
        self.assertEqual(picked["name"], "Pack-1.1.zip")
        self.assertEqual(options, [])

    def test_plan_ignore_unignore_and_summary_choices(self):
        rel = make_release("v1.1", [
            make_asset("Pack-1.1.zip", asset_id=1),
            make_asset("Pack-1.1-HD.zip", asset_id=2)])
        rec = {"Mod": make_record("v1.0", "")}
        releases = {REPO_KEY: {"release": rel, "fetched_at": int(time.time())}}
        built = github_plan.build(rec, releases, {}, now=time.time())
        self.assertEqual(built["items"]["Mod"]["status"], gh_updates.CHOICE)
        self.assertEqual(built["summary"]["updates"], 1)
        self.assertEqual(built["summary"]["choices"], 1)
        self.assertEqual(github_plan.badges(built["items"])["Mod"],
                         ("choose", "update"))
        merged = update_overview.rows({}, built["items"])
        self.assertEqual(merged[0]["kind"], "choice")
        self.assertEqual(update_overview.counts({}, built["items"])["choices"], 1)

        ignored = {"ignored": {REPO_KEY: {"ignored_tag": "v1.1"}}}
        built_ign = github_plan.build(rec, releases, ignored, now=time.time())
        item = built_ign["items"]["Mod"]
        self.assertEqual(item["status"], gh_updates.CURRENT)
        self.assertTrue(item["ignored"])
        self.assertEqual(built_ign["summary"]["updates"], 0)
        counts = update_overview.counts({}, built_ign["items"])
        self.assertEqual(counts["ignored"], 1)

        # a newer tag is not held back by an older ignored tag
        rel2 = dict(rel, tag="v1.2")
        rels2 = {REPO_KEY: {"release": rel2, "fetched_at": int(time.time())}}
        built_next = github_plan.build(rec, rels2, ignored, now=time.time())
        self.assertEqual(built_next["items"]["Mod"]["status"], gh_updates.CHOICE)

    def test_service_ignore_unignore_and_prepare_install(self):
        saved = []
        service = GitHubUpdates(prefs={}, save_prefs=lambda: saved.append(1))
        rel = make_release("v1.1", [
            make_asset("coolmod-a.zip", asset_id=11, digest="sha256:one", size=200),
            make_asset("coolmod-b.zip", asset_id=12, digest="sha256:two", size=300)])
        service._records = {"Mod": make_record("v1.0", "", sha256="old")}
        service._releases = {REPO_KEY: {"release": rel, "fetched_at": int(time.time())}}
        service._publish()
        item = service.item("Mod")
        self.assertIn(item["status"], (gh_updates.UPDATE, gh_updates.CHOICE))
        self.assertTrue(service.ignore("Mod"))
        self.assertTrue(saved)
        self.assertEqual(service.item("Mod")["status"], gh_updates.CURRENT)
        self.assertTrue(service.item("Mod")["ignored"])
        self.assertFalse(service.ignore("Mod"))
        self.assertTrue(service.unignore(REPO_KEY))
        self.assertFalse(service.unignore(REPO_KEY))

        # restore an actionable update to test asset selection
        service.prefs.pop("ignored")
        service._releases = {REPO_KEY: {
            "release": make_release("v1.1", [
                make_asset("coolmod-1.1.zip", asset_id=11, digest="sha256:abc")]),
            "fetched_at": int(time.time())}}
        service._publish()
        plan = service.prepare_install("Mod")
        self.assertEqual(plan["record"]["github"]["asset_id"], 11)
        self.assertEqual(plan["record"]["github"]["sha256"], "abc")
        self.assertEqual(plan["sha256"], "abc")
        self.assertEqual(plan["context"]["update_mod_id"], "Mod")
        self.assertIsNone(service.prepare_install("Missing"))


class InstallerWatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.mods_root = os.path.join(self.tmp, "mods")
        os.makedirs(self.mods_root)
        self.source = installer_watch.installer_sources()[0]

    def _write_mod_json(self, folder, version, manifest_id=installer_watch.DE_MANIFEST_ID):
        path = os.path.join(self.mods_root, folder)
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "mod.json"), "w", encoding="utf-8") as fh:
            json.dump({"id": manifest_id, "version": version}, fh)
        return path

    def test_local_installed_via_manifest_and_sidecar(self):
        self.assertEqual(installer_watch.local_installed(
            self.source, [self.mods_root])["installed_version"], "")
        p1 = self._write_mod_json("DE-old", "6.2.0")
        p2 = self._write_mod_json("DE-new", "6.3.0")
        self._write_mod_json("Other", "9.9.9", manifest_id="other/mod")
        local = installer_watch.local_installed(self.source, [self.mods_root])
        self.assertEqual(local["installed_version"], "6.3.0")
        self.assertEqual(local["path"], p2)
        self.assertNotEqual(local["path"], p1)

        # sidecar-only install without mod.json
        side = os.path.join(self.mods_root, "SidecarDE")
        os.makedirs(side)
        with open(os.path.join(side, ".dreamsort.json"), "w", encoding="utf-8") as fh:
            json.dump({"github": {"owner": "Scrimas",
                                  "repo": "MHGU-Definitive-Edition",
                                  "tag": "v7.0.1"}}, fh)
        local = installer_watch.local_installed(self.source, [self.mods_root])
        self.assertEqual(local["installed_version"], "7.0.1")
        self.assertEqual(local["path"], side)

    def test_service_exposes_installer_items_outside_load_order(self):
        self._write_mod_json("DE", "6.0.0")
        exe = "MHGU-Definitive-Edition-Installer-6.3.1-x86_64.exe"
        de_release = parse_release({
            "tag_name": "v6.3.1", "name": "DE 6.3.1",
            "html_url": "https://github.com/Scrimas/MHGU-Definitive-Edition/releases/v6.3.1",
            "assets": [{"id": 5, "name": exe,
                        "browser_download_url": "https://example.invalid/" + exe,
                        "size": 1000}]},
            "Scrimas", "MHGU-Definitive-Edition")
        now = int(time.time())
        cached = {"checked_at": now, "releases": {
            "scrimas/mhgu-definitive-edition": {
                "release": de_release, "fetched_at": now}}}
        with patch("sys.platform", "win32"), \
                patch("platform.machine", return_value="x86_64"):
            service = GitHubUpdates(prefs={})
            events = []
            service.statuses_ready.connect(lambda payload: events.append(payload))
            with patch.object(gh_cache, "load", return_value=cached):
                started = service.check(
                    "recomp", self.mods_root, {}, force=False,
                    installer_roots=[self.mods_root])
            self.assertFalse(started)
            self.assertTrue(events)
            self.assertEqual(service.items, {})
            rows = service.installer_items
            self.assertEqual(len(rows), 1)
            row = next(iter(rows.values()))
            self.assertEqual(row["status"], "update_available")
            self.assertEqual(row["tag"], "v6.3.1")
            self.assertEqual(row["installed_tag"], "6.0.0")
            self.assertTrue(row["asset"]["name"].endswith(".exe"))
            self.assertEqual(row["source"], "installer")

        with patch("sys.platform", "linux"), \
                patch("platform.machine", return_value="x86_64"):
            row = installer_watch.build_item(
                self.source, {"release": de_release},
                {"installed_version": "6.0.0"})
            self.assertIsNone(row["asset"])
            self.assertEqual(row["status"], "update_available")

    def test_updates_dialog_installer_row_and_github_ignore(self):
        gb_stub = SimpleNamespace(items={}, prefs={}, error="")
        github = GitHubUpdates(prefs={})
        github.installer_items = {
            "installer:scrimas/mhgu-definitive-edition": {
                "folder_id": "installer:scrimas/mhgu-definitive-edition",
                "name": "MHGU Definitive Edition", "tag": "v6.3.1",
                "installed_tag": "6.0.0", "status": "update_available",
                "source": "installer", "page_url": "https://example.invalid/de",
                "asset": {"name": "setup.exe", "url": "https://example.invalid/setup.exe",
                          "size": 100, "id": 1}},
        }
        github.items = {
            "Mod": {"folder_id": "Mod", "repo": REPO_KEY, "name": "coolmod",
                    "tag": "v1.1", "installed_tag": "v1.0",
                    "status": "update_available",
                    "asset": make_asset("coolmod.zip", 3), "options": [],
                    "ignored": False},
        }

        from PySide6.QtCore import QObject, Signal

        class DummyGB(QObject):
            statuses_ready = Signal(object)
            def __init__(self):
                super().__init__()
                self.items = {}
                self.prefs = {}
                self.error = ""
            def on_launch(self):
                return True
            def set_on_launch(self, value):
                pass
            def set_always_replace(self, value):
                pass

        dlg = dialogs.UpdatesDialog(None, DummyGB(), github=github)
        try:
            sources = [row["source"] for row in dlg._shown]
            self.assertIn("installer", sources)
            self.assertEqual(dlg._shown[0]["source"], "installer")
            self.assertNotIn("installer",
                             [row["source"] for row in dlg._update_all_rows()])
            self.assertIn("Get installer", dlg.head.text())
            reqs = dlg._requests_for_row(dlg._shown[0])
            self.assertEqual(reqs, [
                ("installer", "installer:scrimas/mhgu-definitive-edition", "")])

            gh_rows = [row for row in dlg._shown if row["source"] == "github"]
            self.assertEqual(len(gh_rows), 1)
            self.assertEqual(gh_rows[0]["page_id"], REPO_KEY)
            # ignore button is rendered on the github row widget
            from PySide6.QtWidgets import QLabel
            widgets = [dlg.list.itemWidget(dlg.list.item(i))
                       for i in range(dlg.list.count())]
            gh_widget = next(
                w for w in widgets
                if "coolmod" in [l.text() for l in w.findChildren(QLabel)])
            button_texts = [b.text() for b in gh_widget.findChildren(QPushButton)]
            self.assertTrue(any("Ignore" in t for t in button_texts))
        finally:
            dlg.close()
            dlg.deleteLater()


class GitHubToolsAndInstallerFlowTests(unittest.TestCase):
    def test_tool_options_and_request(self):
        cq = next(s for s in __import__("dreamsort.github.catalog", fromlist=["BUILTIN_SOURCES"]).BUILTIN_SOURCES
                  if s["repo"] == "MHGU-Custom-Quest-Generator")
        self.assertEqual(cq["kind"], "tool")
        assets = [make_asset("Custom_Quest_1.8.zip", 1),
                  make_asset("Custom_Quest_1.8_Linux.zip", 2),
                  make_asset("Custom_Quest_1.8_macOS.zip", 3)]
        rel = {"tag": "v1.8", "html_url": "https://example.invalid/cq", "assets": assets}
        rows = release_options(rel, cq, platform="windows")
        tools = [row for row in rows if row["role"] == "tool"]
        muted = [row for row in rows if row["role"] == "muted"]
        self.assertEqual([r["filename"] for r in tools], ["Custom_Quest_1.8.zip"])
        self.assertTrue(tools[0]["checked"])
        self.assertEqual(len(muted), 2)
        req = GitHubPane._request_for(tools[0], rel, cq)
        self.assertEqual(req["kind"], "tool")
        self.assertEqual(req["profile"]["tool_id"],
                         "github:justanoldmodder/mhgu-custom-quest-generator")
        self.assertEqual(req["profile"]["github"]["tag"], "v1.8")
        self.assertEqual(req["record"]["github"]["asset"], "Custom_Quest_1.8.zip")

    def test_import_tool_with_github_profile_records_repo(self):
        tmp = tempfile.mkdtemp()
        cfg_path = os.path.join(tmp, "config.json")
        with open(cfg_path, "w", encoding="utf-8") as fh:
            json.dump({}, fh)
        archive = os.path.join(tmp, "quest.zip")
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("QuestGen/QuestGen.exe", b"MZ fake exe")
            zf.writestr("QuestGen/data.txt", b"data")

        profile = {
            "tool_id": "github:justanoldmodder/mhgu-custom-quest-generator",
            "mod_id": "", "name": "MHGU Custom Quest Generator",
            "version": "v1.8", "page_url": "https://github.com/a/b",
            "files": [],
            "github": {"owner": "JustAnOldModder",
                       "repo": "MHGU-Custom-Quest-Generator", "tag": "v1.8"},
        }
        file_payload = {"id": "", "name": "Custom_Quest_1.8.zip", "version": "v1.8",
                        "sha256": "deadbeef"}
        from pathlib import Path
        with patch.object(tool_registry, "config_path", return_value=cfg_path), \
                patch.object(tool_registry, "read_config",
                             side_effect=lambda: json.loads(Path(cfg_path).read_text(encoding="utf-8"))), \
                patch.object(tool_registry, "write_config",
                             side_effect=lambda data: Path(cfg_path).write_text(json.dumps(data), encoding="utf-8")):
            record = tool_registry.import_tool(archive, profile, file_payload, None)
            self.assertEqual(record["tool_id"],
                             "github:justanoldmodder/mhgu-custom-quest-generator")
            self.assertEqual(record["sha256"], "deadbeef")
            self.assertEqual(record["github"]["tag"], "v1.8")
            self.assertTrue(os.path.isfile(
                os.path.join(tool_registry.tools_root(),
                             record["dir"].split("/", 1)[-1], "QuestGen.exe"))
                or os.path.isfile(os.path.join(
                    tool_registry.tools_root(),
                    record["dir"].split("/", 1)[-1], record["entry"])))
            stored = tool_registry.read_registry()
            self.assertIn(record["tool_id"], stored)

    def test_queue_github_requests_branches(self):
        fake_service = SimpleNamespace(install_archive_calls=[], save_asset_calls=[])
        fake_service.install_archive = lambda *a, **kw: fake_service.install_archive_calls.append((a, kw))
        fake_service.save_asset = lambda *a, **kw: fake_service.save_asset_calls.append((a, kw))
        view = SimpleNamespace(
            mode="recomp",
            recomp=SimpleNamespace(mods_path="E:/recomp/mods"),
            emulator=SimpleNamespace(mods_path=""),
        )
        stub = SimpleNamespace(view=view, gb_service=fake_service,
                               _gb_dialog_parent=lambda: None)
        stub._download_repo_installer = lambda owner, repo: fake_service.save_asset_calls.append(("installer", owner, repo))
        requests = [
            {"kind": "tool", "url": "https://u/tool.zip", "name": "tool.zip", "size": 1,
             "sha256": "aa", "label": "Tool", "profile": {"tool_id": "github:o/r"},
             "record": {"kind": "tool"}},
            {"kind": "save", "url": "https://u/setup.exe", "name": "setup.exe", "size": 2,
             "sha256": "bb", "label": "Installer"},
            {"kind": "install", "url": "https://u/de.zip", "name": "de.zip", "size": 3,
             "sha256": "", "label": "DE", "record": {"github": {
                 "owner": "Scrimas", "repo": "MHGU-Definitive-Edition"}}},
        ]
        with patch.object(dialogs, "de_archive_choice", return_value="cancel") as choice:
            MainWindow._queue_github_requests(stub, requests)
            self.assertTrue(choice.called)
        self.assertEqual(len(fake_service.install_archive_calls), 1)
        self.assertEqual(fake_service.install_archive_calls[0][1]["context"]["kind"], "tool")
        self.assertEqual(len(fake_service.save_asset_calls), 1)
        self.assertTrue(fake_service.save_asset_calls[0][1]["context"]["installer"])

        # choosing installer on a DE archive queues its installer instead
        with patch.object(dialogs, "de_archive_choice", return_value="installer"):
            MainWindow._queue_github_requests(stub, [requests[2]])
        self.assertEqual(len(fake_service.install_archive_calls), 1)
        self.assertEqual(fake_service.save_asset_calls[-1],
                         ("installer", "Scrimas", "MHGU-Definitive-Edition"))
        # choosing archive explicitly still allows it with mods path present
        with patch.object(dialogs, "de_archive_choice", return_value="archive"):
            MainWindow._queue_github_requests(stub, [requests[2]])
        self.assertEqual(len(fake_service.install_archive_calls), 2)

    def test_update_installer_queues_save_only_and_warns_on_missing(self):
        from dreamsort.ui.view.links import ViewLinksMixin
        calls = []
        statuses = []
        service = SimpleNamespace(save_asset=lambda *a, **kw: calls.append((a, kw)),
                                  install_archive=lambda *a, **kw: self.fail("must not install"))
        row = {"name": "MHGU Definitive Edition", "asset": {
            "name": "setup-x64.exe", "url": "https://u/setup.exe", "size": 10,
            "digest": "sha256:abc"}}
        github = SimpleNamespace(installer_item=lambda fid: row)
        view = SimpleNamespace(window=lambda: SimpleNamespace(gb_service=service, github=github),
                               _status=lambda text: statuses.append(text))
        ViewLinksMixin._update_installer(view, "installer:scrimas/mhgu-definitive-edition")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1]["context"], {"installer": True})
        self.assertEqual(calls[0][1]["sha256"], "abc")
        self.assertTrue(statuses)

        empty_gh = SimpleNamespace(installer_item=lambda fid: {"asset": {}})
        view2 = SimpleNamespace(window=lambda: SimpleNamespace(gb_service=service, github=empty_gh))
        with patch.object(dialogs, "info") as info_box:
            ViewLinksMixin._update_installer(view2, "x")
        self.assertTrue(info_box.called)

    def test_de_notice_dialog_launches_installer_download(self):
        rows = [{"folder_id": "installer:scrimas/mhgu-definitive-edition",
                 "name": "MHGU Definitive Edition", "tag": "v6.4.0",
                 "installed_tag": "6.3.1", "status": "update_available"}]
        updates = []
        view = SimpleNamespace(
            _scanning=False, current_state="idle",
            _update_from_list=lambda *args: updates.append(args))
        stub = SimpleNamespace(view=view, isVisible=lambda: True)
        with patch.object(dialogs, "confirm", return_value=True) as confirm_box:
            MainWindow._warn_de_updates(stub, rows)
        self.assertTrue(confirm_box.called)
        self.assertEqual(updates, [
            ("installer", "installer:scrimas/mhgu-definitive-edition")])
        updates.clear()
        with patch.object(dialogs, "confirm", return_value=False):
            MainWindow._warn_de_updates(stub, rows)
        self.assertEqual(updates, [])

    def test_github_records_skip_de_and_include_modules(self):
        tmp = tempfile.mkdtemp()
        mdir = os.path.join(tmp, "mod1")
        mod_dir = os.path.join(tmp, "module1")
        de_dir = os.path.join(tmp, "de")
        os.makedirs(mdir)
        os.makedirs(mod_dir)
        os.makedirs(de_dir)
        github_records.link(mdir, "Owner", "RepoA", "v1.0", "a.zip")
        github_records.link(mod_dir, "Owner", "ModRepo", "v1.0", "m.zip")
        github_records.link(de_dir, "Scrimas", "MHGU-Definitive-Edition", "v6.3.0", "z.zip")

        class StubView:
            mode = "recomp"
            recomp = SimpleNamespace(mods={"m1": None}, modules={"mod_a": None})
            _rows_by_id = {}
            def _mod_folder(self, mid):
                return de_dir if mid == "de_mod" else mdir
            def _module_folder(self, mid):
                return mod_dir if mid == "mod_a" else de_dir

        from dreamsort.ui.view.links import ViewLinksMixin
        view = StubView()
        records = ViewLinksMixin._github_records(view)
        self.assertIn("m1", records)
        self.assertIn("engine_module:mod_a", records)
        self.assertNotIn("engine_module:de", records)

        # DE linked under a mod id is excluded too
        view.recomp.mods = {"de_mod": None}
        records = ViewLinksMixin._github_records(view)
        self.assertNotIn("de_mod", records)


def _pack_lzw(codes, width=3):
    out = bytearray()
    acc = 0
    bits = 0
    for code in codes:
        acc |= code << bits
        bits += width
        while bits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            bits -= 8
    if bits:
        out.append(acc & 0xFF)
    return bytes(out)


def _gif_bytes():
    def frame(index):
        gce = b"\x21\xf9\x04\x00\x05\x00\x00\x00"
        desc = b"\x2c" + struct.pack("<HHHHB", 0, 0, 2, 1, 0)
        lzw = _pack_lzw([4, index, index, 5])
        return gce + desc + b"\x02" + bytes([len(lzw)]) + lzw + b"\x00"
    return (b"GIF89a" + struct.pack("<HHBBB", 2, 1, 0x80, 0, 0)
            + bytes([255, 0, 0, 0, 255, 0])
            + b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"
            + frame(0) + frame(1) + b"\x3b")


class GifBackgroundTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = patch.dict(os.environ, {"DREAMSORT_THEMES_DIR": self.tmp})
        self.env.start()
        with open(os.path.join(self.tmp, "bg.gif"), "wb") as fh:
            fh.write(_gif_bytes())
        with open(os.path.join(self.tmp, "anim.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "name": "Gif Theme",
                "background": {"image": "bg.gif", "mode": "cover",
                               "opacity": 0.8, "overlay": 0.25},
            }, fh)

    def tearDown(self):
        theme._stop_backdrop_movie()
        theme.apply_theme(APP, hc=False, theme_id="dreamSort_darkTheme.json")
        self.env.stop()

    def test_gif_plays_switches_frames_and_stops_for_high_contrast(self):
        theme.apply_theme(APP, hc=False, theme_id="anim.json")
        self.assertTrue(theme.background_active())
        self.assertTrue(theme.background_is_animated())
        movie = theme._backdrop_movie
        self.assertIsNotNone(movie)
        self.assertEqual(movie.state(), QMovie.Running)
        self.assertIn(theme._backdrop_pixmap.toImage().pixelColor(0, 0).name(),
                      ("#ff0000", "#00ff00"))

        # deterministic frame changes update the shared backdrop pixmap
        movie.stop()
        movie.jumpToFrame(0)
        APP.processEvents()
        self.assertEqual(theme._backdrop_pixmap.toImage().pixelColor(0, 0).name(),
                         "#ff0000")
        movie.jumpToFrame(1)
        APP.processEvents()
        self.assertEqual(theme._backdrop_pixmap.toImage().pixelColor(0, 0).name(),
                         "#00ff00")
        # painting backdrop onto a window works with opacity and overlay
        window = __import__("PySide6.QtWidgets", fromlist=["QMainWindow"]).QMainWindow()
        window.resize(64, 32)
        theme._paint_backdrop(window)
        pixmap = window.grab()
        self.assertFalse(pixmap.isNull())
        window.close()
        window.deleteLater()

        # high contrast disables the movie and clears backdrop state
        theme.apply_theme(APP, hc=True, theme_id="anim.json")
        self.assertFalse(theme.background_is_animated())
        self.assertFalse(theme.background_active())
        self.assertIsNone(theme._backdrop_movie)
        self.assertNotEqual(movie.state(), QMovie.Running)

        # static default theme never restarts a movie
        theme.apply_theme(APP, hc=False, theme_id="dreamSort_darkTheme.json")
        self.assertIsNone(theme._backdrop_movie)
        self.assertFalse(theme.background_is_animated())


class IconsAndStatusButtonTests(unittest.TestCase):
    def setUp(self):
        self._old_scale = int(round(ui_scale.factor() * 100))
        # scale records belong to the closed test windows; reset cleanly
        ui_scale.apply_scale(self._old_scale, APP)

    def tearDown(self):
        ui_scale.apply_scale(self._old_scale, APP)

    def _dot_colors(self, icon):
        pix = icon.pixmap(QSize(32, 32))
        img = pix.toImage()
        found = set()
        for y in range(img.height() // 2, img.height()):
            for x in range(img.width() // 2, img.width()):
                found.add(img.pixelColor(x, y).name())
        return found

    def test_github_corner_icon_tracks_sign_in_and_dpr(self):
        from dreamsort import i18n
        window = MainWindow()
        try:
            btn = window.github_status_btn
            corner = window.menuBar().cornerWidget(Qt.TopRightCorner)
            self.assertIsNotNone(corner)
            self.assertIs(btn, corner.findChild(QPushButton, "githubStatusBtn"))
            values = theme.tokens()
            window.github.token = ""
            window._refresh_github_status_icon()
            anon_colours = self._dot_colors(btn.icon())
            self.assertIn(QColor(values["accent"]).name(), anon_colours)
            self.assertEqual(btn.toolTip(), i18n.t("status.github.icon_anonymous"))

            window.github.token = "ghp_example"
            window._refresh_github_status_icon()
            in_colours = self._dot_colors(btn.icon())
            self.assertIn(QColor(values["success"]).name(), in_colours)
            self.assertEqual(btn.toolTip(), i18n.t("status.github.icon_signed_in"))

            with patch.object(window, "_open_github_account", return_value=False) as opener:
                btn.click()
            self.assertTrue(opener.called)
            window.github.token = ""

            pix2x = icons.pixmap("github", "#ffffff", ratio=2.0, size=32)
            self.assertFalse(pix2x.isNull())
            self.assertAlmostEqual(pix2x.devicePixelRatio(), 2.0)
            self.assertEqual(pix2x.width(), 64)
        finally:
            window.close()
            window.deleteLater()

    def test_cheats_button_has_icon_and_collapses(self):
        window = MainWindow()
        try:
            view = window.view
            self.assertTrue(view.cheat_btn.icon().pixmap(QSize(18, 18)).size().isValid())
            img = view.cheat_btn.icon().pixmap(QSize(32, 32)).toImage()
            opaque = sum(1 for y in range(img.height()) for x in range(img.width())
                         if img.pixelColor(x, y).alpha() > 0)
            self.assertGreater(opaque, 20)
            with patch.object(type(view.top_bar), "isVisible", return_value=True), \
                    patch.object(type(view.top_bar), "width", return_value=120):
                view._actions_wide = None
                view._wide_actions = None
                view._fit_action_row()
                self.assertFalse(view._actions_wide)
                self.assertEqual(view.cheat_btn.text(), "")
        finally:
            window.close()
            window.deleteLater()
