import os
import tempfile
import unittest
from unittest.mock import patch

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
    "dreamSort-v7.4.9-linux-x64",
    "dreamSort-v7.4.9-windows-x64.exe",
    "SHA256SUMS.txt",
]


def _release(assets, tag="v7.0.0"):
    return {"tag": tag, "assets": [
        {"name": name, "url": "https://example.invalid/" + name, "size": 10}
        for name in assets]}


class AssetRoleTests(unittest.TestCase):
    def test_asset_roles_and_updater_selection(self):
        roles = {name: catalog.asset_role(name, "mod") for name in DE_ASSETS}
        expected_mod = {
            "manifest.json": "metadata",
            "mod.json": "metadata",
            "SHA256SUMS-6.0.0": "metadata",
            "MHGU-Definitive-Edition-Installer-6.0.0-x86_64.exe": "installer",
            "Zip-MHGU-Definitive-Edition-6.0.0-all-in-one.zip": "mod",
            "Zip-update-5.0.0-to-6.0.0-installer-only.zip": "bundle",
            "Zip-icons-6.0.0.zip": "extras",
        }
        for name, role in expected_mod.items():
            with self.subTest(asset=name):
                self.assertEqual(roles[name], role)
        app_roles = {name: catalog.asset_role(name, "app")
                     for name in APP_ASSETS}
        self.assertEqual(app_roles["dreamSort-v7.4.9-windows-x64.exe"], "app")
        self.assertEqual(app_roles["dreamSort-v7.4.9-linux-x64"], "app")
        self.assertEqual(app_roles["SHA256SUMS.txt"], "metadata")

        old = "Zip-MHGU-Definitive-Edition-5.0.0-all-in-one.zip"
        new = "Zip-MHGU-Definitive-Edition-6.0.0-all-in-one.zip"
        self.assertEqual(catalog.asset_family(old), catalog.asset_family(new))

        release = _release(DE_ASSETS)
        picked = pick_asset(release, old)
        self.assertEqual(picked["name"], new)
        for unwanted in ("Zip-icons-6.0.0.zip",
                         "Zip-update-5.0.0-to-6.0.0-installer-only.zip"):
            self.assertNotEqual(picked["name"], unwanted)
        picked = pick_asset(release, "")
        self.assertEqual(picked["name"], new)


class ReleaseOptionsTests(unittest.TestCase):
    def test_release_options_platform_order_and_roles(self):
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

        rows = catalog.release_options(
            _release(APP_ASSETS),
            {"kind": "app", "owner": "RTHKKona", "repo": "dreamSort"},
            platform="windows")
        headers = [row["title"] for row in rows if row["role"] == "header"]
        self.assertEqual(headers[0], "WINDOWS (THIS PC)")
        self.assertEqual(headers[1:], ["LINUX"])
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
                         "dreamSort-v7.4.9-linux-x64-portable.7z")
        self.assertEqual(linux[0]["title"], "Portable folder (.7z)")
        self.assertEqual(linux[1]["title"], "Release executable (Linux)")
        checked = [row for row in rows if row.get("checked")]
        self.assertEqual(len(checked), 1)

        rows = catalog.release_options(
            _release(APP_ASSETS),
            {"kind": "app", "owner": "RTHKKona", "repo": "dreamSort"},
            platform="linux")
        headers = [row["title"] for row in rows if row["role"] == "header"]
        self.assertEqual(headers[0], "LINUX (THIS PC)")
        self.assertEqual(headers[1:], ["WINDOWS"])

    def test_app_options_preselect_this_architecture(self):
        release = _release([
            "dreamSort-8.1.0-arm64.AppImage", "dreamSort-8.1.0-arm64.exe",
            "dreamSort-8.1.0-x86_64.AppImage", "dreamSort-8.1.0-x86_64.exe",
            "SHA256SUMS", "SHA256SUMS-8.1.0"])
        for system, machine, wanted in (
                ("windows", "AMD64", "dreamSort-8.1.0-x86_64.exe"),
                ("windows", "ARM64", "dreamSort-8.1.0-arm64.exe"),
                ("linux", "x86_64", "dreamSort-8.1.0-x86_64.AppImage"),
                ("linux", "aarch64", "dreamSort-8.1.0-arm64.AppImage")):
            with self.subTest(system=system, machine=machine), \
                    patch("platform.machine", return_value=machine):
                rows = catalog.release_options(release, {"kind": "app"}, system)
                self.assertEqual([row["source_name"] for row in rows
                                  if row.get("checked")], [wanted])
                self.assertEqual(
                    len([row for row in rows if row["role"] == "save"]), 4)


class ClientTests(unittest.TestCase):
    def test_parse_release_and_cached_listing(self):
        release = parse_release({
            "tag_name": "v6.0.0", "name": "MHGU Definitive Edition 6.0.0",
            "body": "notes here", "assets": [],
        }, "Scrimas", "MHGU-Definitive-Edition")
        self.assertEqual(release["body"], "notes here")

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

    @unittest.skipIf(py7zr is None, "py7zr missing")
    def test_linux_portable_archive(self):
        for name in ("dreamSort-v7.4.9-linux-x64",
                     "dreamSort-8.1.0-x86_64.AppImage"):
            with self.subTest(name=name):
                source = os.path.join(self.tmp.name, name)
                with open(source, "wb") as handle:
                    handle.write(b"\x7fELF")
                out = os.path.join(self.tmp.name, "portable.7z")
                build_portable(source, name, out)
                with py7zr.SevenZipFile(out, "r") as archive:
                    infos = {info.filename: info for info in archive.list()}
                self.assertIn(name, infos)
                for folder in PORTABLE_DIRS:
                    self.assertTrue(infos[folder].is_directory)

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
    @unittest.skipIf(os.name == "nt", "AppImages are Linux only")
    def test_appimage_is_the_app_executable(self):
        import sys
        from dreamsort import storage
        mount = os.path.realpath(tempfile.gettempdir()) + "/.mount_dreamS"
        env = {"APPDIR": mount, "APPIMAGE": "/Apps/dreamSort.AppImage"}
        with patch.object(sys, "frozen", True, create=True), \
                patch.dict(os.environ, env):
            with patch.object(sys, "executable", mount + "/dreamSort"):
                self.assertEqual(storage.app_executable(), env["APPIMAGE"])
                self.assertEqual(storage.app_root(), "/Apps")
            # started by another AppImage: its APPIMAGE is not ours
            with patch.object(sys, "executable", "/Other/dreamSort"):
                self.assertEqual(storage.app_executable(), "/Other/dreamSort")

    def test_frozen_app_root(self):
        import sys
        from unittest.mock import patch
        from dreamsort import storage
        # os.path follows the runner, so use native path syntax for the fake exe
        exe, folder = ((r"C:\Apps\dreamSort.exe", r"C:\Apps")
                       if os.name == "nt" else ("/Apps/dreamSort.exe", "/Apps"))
        with patch.object(sys, "frozen", True, create=True), \
                patch.object(sys, "executable", exe):
            self.assertEqual(storage.app_root(), folder)


class ForgeSourceTests(unittest.TestCase):
    def _forge_source(self):
        return next(source for source in catalog.BUILTIN_SOURCES
                    if source["repo"] == "forge")

    def test_forge_builtin_source_and_release_handling(self):
        source = self._forge_source()
        self.assertEqual(source["owner"], "Fexty12573")
        self.assertEqual(source["name"], "Forge")
        self.assertEqual(source["kind"], "mod")
        self.assertTrue(source["builtin"])
        self.assertEqual(
            [(source["owner"], source["repo"])
             for source in catalog.BUILTIN_SOURCES],
            [("Fexty12573", "forge"), ("RTHKKona", "dreamSort"),
             ("Scrimas", "MHGU-Definitive-Edition")])

        release = _release(["forge-v2.0.0.zip"], tag="v2.0.0")
        rows = catalog.release_options(release, source, platform="windows")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["role"], "install")
        self.assertEqual(rows[0]["title"], "Install mod")
        self.assertTrue(rows[0]["checked"])
        self.assertEqual(rows[0]["filename"], "forge-v2.0.0.zip")

        self.assertEqual(catalog.asset_family("forge-v2.0.0.zip"),
                         catalog.asset_family("forge-v1.5.1.zip"))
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