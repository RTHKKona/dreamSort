import os
import stat
import tarfile
import tempfile
import unittest
import zipfile

try:
    import py7zr
except ImportError:
    py7zr = None

from dreamsort.github import catalog
from dreamsort.github.client import GitHubClient, parse_release
from dreamsort.github.portable import PORTABLE_DIRS, build_portable
from dreamsort.github.updates import pick_asset

DE_ASSETS = [
    "manifest.json",
    "MHGU-Definitive-Edition-Installer-6.0.0-arm64.AppImage",
    "MHGU-Definitive-Edition-Installer-6.0.0-arm64.exe",
    "MHGU-Definitive-Edition-Installer-6.0.0-x86_64.AppImage",
    "MHGU-Definitive-Edition-Installer-6.0.0-x86_64.exe",
    "mod.json",
    "SHA256SUMS-6.0.0",
    "Zip-icons-6.0.0.zip",
    "Zip-MHGU-Definitive-Edition-6.0.0-all-in-one.zip",
    "Zip-update-5.0.0-to-6.0.0-installer-only.zip",
]

APP_ASSETS = [
    "dreamSort-v7.4.9-linux-x64.tar.gz",
    "dreamSort-v7.4.9-macos-x64.zip",
    "dreamSort-v7.4.9-windows-x64.exe",
    "SHA256SUMS.txt",
]


def _release(assets, tag="v7.0.0"):
    return {"tag": tag, "assets": [
        {"name": name, "url": "https://example.invalid/" + name, "size": 10}
        for name in assets]}


class AssetRoleTests(unittest.TestCase):
    def test_definitive_edition_assets_are_classified(self):
        roles = {name: catalog.asset_role(name, "mod") for name in DE_ASSETS}
        self.assertEqual(roles["manifest.json"], "metadata")
        self.assertEqual(roles["mod.json"], "metadata")
        self.assertEqual(roles["SHA256SUMS-6.0.0"], "metadata")
        self.assertEqual(
            roles["MHGU-Definitive-Edition-Installer-6.0.0-x86_64.exe"],
            "installer")
        self.assertEqual(
            roles["Zip-MHGU-Definitive-Edition-6.0.0-all-in-one.zip"], "mod")
        self.assertEqual(
            roles["Zip-update-5.0.0-to-6.0.0-installer-only.zip"], "bundle")
        self.assertEqual(roles["Zip-icons-6.0.0.zip"], "extras")

    def test_app_assets_stay_app_files(self):
        roles = {name: catalog.asset_role(name, "app") for name in APP_ASSETS}
        self.assertEqual(roles["dreamSort-v7.4.9-windows-x64.exe"], "app")
        self.assertEqual(roles["dreamSort-v7.4.9-linux-x64.tar.gz"], "app")
        self.assertEqual(roles["dreamSort-v7.4.9-macos-x64.zip"], "app")
        self.assertEqual(roles["SHA256SUMS.txt"], "metadata")

    def test_family_matches_versioned_names(self):
        old = "Zip-MHGU-Definitive-Edition-5.0.0-all-in-one.zip"
        new = "Zip-MHGU-Definitive-Edition-6.0.0-all-in-one.zip"
        self.assertEqual(catalog.asset_family(old), catalog.asset_family(new))

    def test_updater_picks_all_in_one_not_icons(self):
        release = _release(DE_ASSETS)
        picked = pick_asset(
            release, "Zip-MHGU-Definitive-Edition-5.0.0-all-in-one.zip")
        self.assertEqual(
            picked["name"], "Zip-MHGU-Definitive-Edition-6.0.0-all-in-one.zip")
        for unwanted in ("Zip-icons-6.0.0.zip",
                         "Zip-update-5.0.0-to-6.0.0-installer-only.zip"):
            self.assertNotEqual(picked["name"], unwanted)

    def test_updater_without_a_hint_still_skips_non_mod_archives(self):
        picked = pick_asset(_release(DE_ASSETS), "")
        self.assertEqual(
            picked["name"], "Zip-MHGU-Definitive-Edition-6.0.0-all-in-one.zip")


class ReleaseOptionsTests(unittest.TestCase):
    def test_mod_options_put_install_first_and_mute_extras(self):
        rows = catalog.release_options(
            _release(DE_ASSETS),
            {"kind": "mod", "owner": "Scrimas",
             "repo": "MHGU-Definitive-Edition"},
            platform="windows")
        roles = [row["role"] for row in rows]
        self.assertEqual(roles[0], "install")
        self.assertTrue(rows[0]["checked"])
        installs = [row for row in rows if row["role"] == "install"]
        self.assertEqual(len(installs), 1)
        saves = [row for row in rows if row["role"] == "save"]
        self.assertTrue(all(not row["checked"] for row in saves))
        self.assertTrue(all("Installer" in row["title"] for row in saves))
        muted = [row for row in rows if row["role"] == "muted"]
        self.assertEqual(len(muted), 2)
        names = [row["filename"] for row in rows]
        self.assertNotIn("manifest.json", names)
        self.assertNotIn("SHA256SUMS-6.0.0", names)

    def test_app_options_list_portable_archives_first_per_platform(self):
        rows = catalog.release_options(
            _release(APP_ASSETS),
            {"kind": "app", "owner": "RTHKKona", "repo": "dreamSort"},
            platform="windows")
        headers = [row["title"] for row in rows if row["role"] == "header"]
        self.assertEqual(headers[0], "WINDOWS (THIS PC)")
        self.assertEqual(headers[1:], ["LINUX", "MACOS"])
        windows = rows[1:3]
        self.assertEqual(windows[0]["role"], "portable")
        self.assertTrue(windows[0]["checked"])
        self.assertEqual(windows[0]["filename"],
                         "dreamSort-v7.4.9-windows-x64-portable.7z")
        self.assertEqual(windows[1]["role"], "save")
        self.assertEqual(windows[1]["filename"],
                         "dreamSort-v7.4.9-windows-x64.exe")
        linux = rows[4:6]
        self.assertEqual(linux[0]["filename"],
                         "dreamSort-v7.4.9-linux-x64-portable.tar.gz")
        self.assertEqual(linux[0]["title"], "Portable folder (.tar.gz)")
        self.assertEqual(linux[1]["title"], "Release archive (.tar.gz)")
        macos = rows[7:9]
        self.assertEqual(macos[0]["filename"],
                         "dreamSort-v7.4.9-macos-x64-portable.zip")
        self.assertEqual(macos[0]["title"], "Portable folder (.zip)")
        checked = [row for row in rows if row.get("checked")]
        self.assertEqual(len(checked), 1)

    def test_other_platform_comes_first_on_linux(self):
        rows = catalog.release_options(
            _release(APP_ASSETS),
            {"kind": "app", "owner": "RTHKKona", "repo": "dreamSort"},
            platform="linux")
        headers = [row["title"] for row in rows if row["role"] == "header"]
        self.assertEqual(headers[0], "LINUX (THIS PC)")
        self.assertEqual(headers[1:], ["WINDOWS", "MACOS"])


class ClientTests(unittest.TestCase):
    def test_parse_release_keeps_body(self):
        release = parse_release({
            "tag_name": "v6.0.0", "name": "MHGU Definitive Edition 6.0.0",
            "body": "notes here", "assets": [],
        }, "Scrimas", "MHGU-Definitive-Edition")
        self.assertEqual(release["body"], "notes here")

    def test_list_releases_skips_drafts_and_caches(self):
        client = GitHubClient()
        calls = []

        def fake_get(url):
            calls.append(url)
            return ([{"tag_name": "v2", "assets": []},
                     {"tag_name": "v1", "draft": True, "assets": []}], {})

        client._get = fake_get
        releases = client.list_releases("o", "r")
        self.assertEqual([item["tag"] for item in releases], ["v2"])
        again = client.list_releases("o", "r")
        self.assertEqual(again, releases)
        self.assertEqual(len(calls), 1)
        self.assertIn("per_page=30", calls[0])


class PortableArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_zip_portable_keeps_app_and_adds_empty_folders(self):
        source = os.path.join(self.tmp.name, "dreamSort-v7.4.9-macos-x64.zip")
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("dreamSort.app/Contents/MacOS/dreamSort", b"bin")
        out = os.path.join(self.tmp.name, "portable.zip")
        build_portable(source, os.path.basename(source), out)
        with zipfile.ZipFile(out) as archive:
            names = archive.namelist()
        self.assertIn("dreamSort.app/Contents/MacOS/dreamSort", names)
        for folder in PORTABLE_DIRS:
            self.assertIn(folder + "/", names)

    def test_tar_gz_portable_keeps_binary_mode_and_empty_folders(self):
        source = os.path.join(self.tmp.name, "dreamSort-v7.4.9-linux-x64.tar.gz")
        import io
        with tarfile.open(source, "w:gz") as archive:
            info = tarfile.TarInfo("dreamSort-v7.4.9-linux-x64")
            info.size = 3
            info.mode = 0o755
            archive.addfile(info, io.BytesIO(b"\x7fELF"))
        out = os.path.join(self.tmp.name, "portable.tar.gz")
        build_portable(source, os.path.basename(source), out)
        with tarfile.open(out, "r:gz") as archive:
            members = {member.name: member for member in archive.getmembers()}
        binary = members["dreamSort-v7.4.9-linux-x64"]
        self.assertTrue(binary.isfile())
        self.assertEqual(stat.S_IMODE(binary.mode) & 0o111, 0o111)
        for folder in PORTABLE_DIRS:
            self.assertTrue(members[folder].isdir())

    @unittest.skipIf(py7zr is None, "py7zr missing")
    def test_7z_portable_holds_exe_and_empty_folders(self):
        source = os.path.join(self.tmp.name, "dreamSort-v7.4.9-windows-x64.exe")
        with open(source, "wb") as handle:
            handle.write(b"MZ" + b"\0" * 64)
        out = os.path.join(self.tmp.name, "portable.7z")
        build_portable(source, os.path.basename(source), out)
        with py7zr.SevenZipFile(out, "r") as archive:
            infos = {info.filename: info for info in archive.list()}
        self.assertIn("dreamSort-v7.4.9-windows-x64.exe", infos)
        for folder in PORTABLE_DIRS:
            self.assertTrue(infos[folder].is_directory)


class AppRootTests(unittest.TestCase):
    def test_macos_frozen_app_uses_folder_holding_the_bundle(self):
        import os
        import sys
        from unittest.mock import patch
        from dreamsort import storage
        executable = "/Users/hand/Apps/dreamSort.app/Contents/MacOS/dreamSort"
        with patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "platform", "darwin"), \
                patch.object(sys, "executable", executable):
            root = storage.app_root().replace("\\", "/")
        self.assertTrue(root.endswith("/Apps"))
        self.assertNotIn("dreamSort.app", root)

    def test_windows_frozen_app_uses_exe_folder(self):
        import sys
        from unittest.mock import patch
        from dreamsort import storage
        # os.path follows the runner, so use native path syntax for the fake exe
        exe, folder = ((r"C:\Apps\dreamSort.exe", r"C:\Apps")
                       if os.name == "nt" else ("/Apps/dreamSort.exe", "/Apps"))
        with patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "platform", "win32"), \
                patch.object(sys, "executable", exe):
            self.assertEqual(storage.app_root(), folder)


class ForgeSourceTests(unittest.TestCase):
    def _forge_source(self):
        return next(source for source in catalog.BUILTIN_SOURCES
                    if source["repo"] == "forge")

    def test_forge_is_a_builtin_mod_source(self):
        source = self._forge_source()
        self.assertEqual(source["owner"], "Fexty12573")
        self.assertEqual(source["name"], "Forge")
        self.assertEqual(source["kind"], "mod")
        self.assertTrue(source["builtin"])

    def test_builtin_source_order_is_forge_dreamsort_de(self):
        self.assertEqual(
            [(source["owner"], source["repo"])
             for source in catalog.BUILTIN_SOURCES],
            [("Fexty12573", "forge"), ("RTHKKona", "dreamSort"),
             ("Scrimas", "MHGU-Definitive-Edition")])

    def test_forge_release_offers_the_zip_as_install(self):
        release = _release(["forge-v2.0.0.zip"], tag="v2.0.0")
        rows = catalog.release_options(release, self._forge_source(),
                                       platform="windows")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["role"], "install")
        self.assertEqual(rows[0]["title"], "Install mod")
        self.assertTrue(rows[0]["checked"])
        self.assertEqual(rows[0]["filename"], "forge-v2.0.0.zip")

    def test_forge_assets_match_across_versions_for_updates(self):
        self.assertEqual(catalog.asset_family("forge-v2.0.0.zip"),
                         catalog.asset_family("forge-v1.5.1.zip"))
        release = _release(["forge-v2.0.0.zip"], tag="v2.0.0")
        picked = catalog.pick_install_asset(release, "forge-v1.5.1.zip")
        self.assertEqual(picked["name"], "forge-v2.0.0.zip")


class GithubInstallGroupTests(unittest.TestCase):
    def test_release_archive_never_gets_a_generated_manifest(self):
        from types import SimpleNamespace
        from dreamsort.ui.main_window import MainWindow
        payload = {
            "record": {"github": {"owner": "Scrimas",
                                  "repo": "MHGU-Definitive-Edition"}},
            "profile": {"name": "MHGU Definitive Edition", "version": "v6.0.0"},
        }
        groups = [{"id": "mod:MHGU Definitive Edition",
                   "name": "MHGU Definitive Edition",
                   "member_prefix": "MHGU Definitive Edition",
                   "install_kind": "mod", "has_manifest": False}]
        selected = MainWindow._choose_gb_groups(
            SimpleNamespace(), payload, groups)
        self.assertEqual(len(selected), 1)
        self.assertFalse(selected[0]["generate_manifest"])
        self.assertTrue(selected[0]["exclusive"])
        self.assertTrue(selected[0]["has_manifest"])


if __name__ == "__main__":
    unittest.main()