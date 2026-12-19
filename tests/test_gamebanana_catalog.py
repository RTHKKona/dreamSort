import os
import json
import tempfile
import unittest
import zipfile
from email.message import Message
from pathlib import Path
from unittest.mock import MagicMock, patch

from dreamsort.gamebanana.client import GameBananaClient, GBError
from dreamsort.gamebanana.client import MAX_PREVIEW_IMAGE_BYTES
from dreamsort.gamebanana.links import gamebanana_records
from dreamsort.gamebanana.packages import inspect_package_groups
from dreamsort.gamebanana.policy import (
    check_profile, generated_manifest_metadata, mode_for_profile,
    strip_marker, write_generated_manifest,
)
from dreamsort.gamebanana.updates import (
    current_files, pick_installable_file)
from dreamsort.helpers.archive import ArchiveSafetyError, safe_extract


class GameBananaCatalogTests(unittest.TestCase):
    def test_profile_accepts_mods_from_any_gamebanana_category(self):
        profile = {
            "game": {"id": "17088", "name": "Monster Hunter Generations"},
            "super_category": "Mods",
            "category": "Models",
            "files": [{"name": "mod.zip"}],
        }

        self.assertIsNone(check_profile(profile))

    def test_profile_still_rejects_non_mhgu_games(self):
        profile = {
            "game": {"id": "123", "name": "Another game"},
            "category": "Models",
            "files": [{"name": "mod.zip"}],
        }

        self.assertIn("not Monster Hunter Generations Ultimate",
                      check_profile(profile))

    def test_update_record_collection_includes_non_primary_mods_and_modules(self):
        with tempfile.TemporaryDirectory() as temporary:
            folders = {}
            for folder_id in ("patch-only", "engine_module:steam-hubs"):
                path = Path(temporary) / folder_id.replace(":", "_")
                path.mkdir()
                (path / ".dreamsort.json").write_text(json.dumps({
                    "gb_mod_id": "746222",
                    "gb_file_id": "1234",
                }), encoding="utf-8")
                folders[folder_id] = str(path)

            records = gamebanana_records(folders)

            self.assertEqual(set(records), set(folders))
            self.assertTrue(all(
                record["gb_mod_id"] == "746222"
                for record in records.values()))

    def test_recomp_plugin_category_still_selects_recomp_mode(self):
        self.assertEqual(
            mode_for_profile({"category": "Recomp-Plugins"}), "recomp")

    def test_construction_marker_in_description_blocks_download(self):
        profile = {
            "game": {"id": "17088"},
            "category": "Models",
            "description": "Coming soon <&*hotdog^> stay tuned",
            "files": [{"name": "mod.zip"}],
        }

        self.assertIn("under construction", check_profile(profile))

    def test_construction_marker_in_page_text_blocks_download(self):
        profile = {
            "game": {"id": "17088"},
            "text": "<p>Work in progress</p><&*hotdog^>",
            "files": [{"name": "mod.zip"}],
        }

        self.assertIn("under construction", check_profile(profile))

    def test_encoded_construction_marker_blocks_and_strips(self):
        # GameBanana stores the marker with HTML entities
        profile = {
            "game": {"id": "17088"},
            "text": "<p>intro</p>&lt;&amp;*hotdog^&gt;",
            "files": [{"name": "mod.zip"}],
        }

        self.assertIn("under construction", check_profile(profile))
        self.assertNotIn("hotdog", strip_marker(profile["text"]))

    def test_construction_marker_requires_exact_match(self):
        profile = {
            "game": {"id": "17088"},
            "description": "I love hotdogs at the construction site",
            "files": [{"name": "mod.zip"}],
        }

        self.assertIsNone(check_profile(profile))

    def test_marker_is_stripped_from_visible_text_but_still_blocks(self):
        profile = {
            "game": {"id": "17088"},
            "text": "<p>Status: <&*hotdog^> building it</p><p><&*hotdog^></p>",
            "description": "wip <&*hotdog^>",
            "files": [{"name": "mod.zip"}],
        }

        visible = strip_marker(profile["text"])
        self.assertNotIn("<&*hotdog^>", visible)
        self.assertIn("Status:", visible)
        self.assertIn("building it", visible)
        self.assertNotIn("<p></p>", visible)
        self.assertNotIn("<&*hotdog^>", strip_marker(profile["description"]))
        # hiding it must not disarm the gate
        self.assertIn("under construction", check_profile(profile))

    def test_recomp_module_requires_recomp_mode(self):
        profile = {
            "game": {"id": "17088"},
            "category": "Recomp-Module",
            "files": [{"name": "module.zip"}],
        }

        self.assertIsNone(check_profile(profile, mode="recomp"))
        self.assertIn("Switch to Recomp", check_profile(profile, mode="eden"))
        self.assertEqual(mode_for_profile(profile), "recomp")

    def test_search_filters_mhgu_results_by_title_and_tags(self):
        response = {
            "_aRecords": [
                {"_idRow": "11", "_sName": "High Resolution",
                 "_aTags": ["textures"], "_tsDateModified": "1700000000"},
                {"_idRow": "12", "_sName": "Village Music",
                 "_aTags": ["audio"]},
                {"_idRow": "invalid", "_sName": "High Resolution"},
            ],
            "_aMetadata": {"_nPerpage": 50},
        }
        client = GameBananaClient()
        with patch.object(client, "_request_json", return_value=(response, {})) as request:
            results = client.search_mods("TEXTURE")

        request.assert_called_once()
        self.assertIn("_aFilters%5BGeneric_Game%5D=17088",
                      request.call_args.args[0])
        self.assertEqual([item["mod_id"] for item in results], ["11"])
        self.assertEqual(results[0]["updated_at"], "2023-11-14")

    def test_search_rejects_malformed_record_list(self):
        client = GameBananaClient()
        with patch.object(client, "_request_json",
                          return_value=({"_aRecords": {}}, {})):
            with self.assertRaises(GBError):
                client.search_mods("mod")

    def test_search_reads_all_pages_and_preserves_catalog_metadata(self):
        responses = [
            {"_aRecords": [
                {"_idRow": 1, "_sName": "First", "_tsDateAdded": 10,
                 "_tsDateModified": 12, "_sInitialVisibility": "warn",
                 "_aRootCategory": {"_sName": "Skins"}},
                {"_idRow": 2, "_sName": "Second",
                 "_sInitialVisibility": "show"}],
             "_aMetadata": {"_nPerpage": 2}},
            {"_aRecords": [
                {"_idRow": 3, "_sName": "Third"}],
             "_aMetadata": {"_nPerpage": 2}},
        ]
        client = GameBananaClient()
        with patch.object(client, "_request_json",
                          side_effect=[(response, {}) for response in responses]):
            items = client.search_mods()
        self.assertEqual([item["mod_id"] for item in items], ["1", "2", "3"])
        self.assertEqual(items[0]["category"], "Skins")
        self.assertEqual(items[0]["created_at"], 10)
        self.assertEqual(items[0]["modified_at"], 12)
        self.assertEqual([item["restricted"] for item in items],
                         [True, False, True])

    def test_search_uses_gamebanana_thumbnail_image(self):
        response = {
            "_aRecords": [
                {
                    "_idRow": "11",
                    "_sName": "High Resolution",
                    "_aPreviewMedia": {
                        "_aImages": [{
                            "_sBaseUrl": "https://images.gamebanana.com",
                            "_sFile": "full image.png",
                            "_sFile220": "thumb.png",
                        }],
                    },
                },
            ],
            "_aMetadata": {"_nPerpage": 50},
        }
        client = GameBananaClient()
        with patch.object(client, "_request_json",
                          return_value=(response, {})):
            results = client.search_mods()

        self.assertEqual(
            results[0]["preview_image_url"],
            "https://images.gamebanana.com/thumb.png")

    def test_preview_media_ignores_untrusted_image_hosts(self):
        profile = GameBananaClient.parse_profile({
            "_sName": "Test mod",
            "_aPreviewMedia": {
                "_aImages": [{
                    "_sBaseUrl": "https://example.com",
                    "_sFile": "preview.png",
                }],
            },
            "_aFiles": [],
        }, "123")

        self.assertEqual(profile["preview_image_url"], "")
        self.assertEqual(profile["screenshot_urls"], [])

    def test_fetch_image_rejects_untrusted_urls(self):
        with self.assertRaises(GBError):
            GameBananaClient().fetch_image(
                "https://example.com/image.png")

    def test_fetch_image_accepts_an_image_from_gamebanana_cdn(self):
        url = "https://images.gamebanana.com/preview.png"
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = url
        response.headers = Message()
        response.headers["Content-Type"] = "image/png"
        response.read.side_effect = [b"png data", b""]
        opener = MagicMock()
        opener.open.return_value = response

        with patch("dreamsort.gamebanana.client.urllib.request.build_opener",
                   return_value=opener):
            image = GameBananaClient().fetch_image(url)

        self.assertEqual(image, b"png data")
        opener.open.assert_called_once()

    def test_fetch_image_rejects_non_image_responses(self):
        url = "https://images.gamebanana.com/preview.png"
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = url
        response.headers = Message()
        response.headers["Content-Type"] = "text/html"
        opener = MagicMock()
        opener.open.return_value = response

        with patch("dreamsort.gamebanana.client.urllib.request.build_opener",
                   return_value=opener):
            with self.assertRaises(GBError):
                GameBananaClient().fetch_image(url)

    def test_fetch_preview_rejects_oversized_content_length(self):
        url = "https://images.gamebanana.com/preview.png"
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = url
        response.headers = Message()
        response.headers["Content-Type"] = "image/png"
        response.headers["Content-Length"] = str(
            MAX_PREVIEW_IMAGE_BYTES + 1)
        opener = MagicMock()
        opener.open.return_value = response

        with patch("dreamsort.gamebanana.client.urllib.request.build_opener",
                   return_value=opener):
            with self.assertRaises(GBError):
                GameBananaClient().fetch_image(
                    url, max_bytes=MAX_PREVIEW_IMAGE_BYTES)

        response.read.assert_not_called()

    def test_profile_includes_description_and_preview_gallery(self):
        profile = GameBananaClient.parse_profile({
            "_sName": "Test mod",
            "_aPreviewMedia": {
                "_aImages": [
                    {"_sBaseUrl": "https://images.gamebanana.com",
                     "_sFile": "preview.png"},
                    {"_sBaseUrl": "https://images.gamebanana.com",
                     "_sFile530": "screen.jpg"},
                ],
            },
            "_sDescription": "Description",
            "_aFiles": [],
        }, "123")

        self.assertEqual(profile["description"], "Description")
        self.assertEqual(
            profile["preview_image_url"],
            "https://images.gamebanana.com/preview.png")
        self.assertEqual(len(profile["screenshot_urls"]), 2)

    def test_file_selection_only_includes_the_current_version(self):
        files = current_files({
            "files": [
                {"id": "30", "name": "older.zip", "date": "100",
                 "version": "1.0"},
                {"id": "40", "name": "current-a.zip", "date": "200",
                 "version": "2.0"},
                {"id": "41", "name": "current-b.zip", "date": "201",
                 "version": "2.0"},
            ],
        })

        self.assertEqual([item["id"] for item in files], ["41", "40"])

    def test_later_versionless_companion_keeps_the_versioned_main(self):
        # main archive carries the release tag; optional companions were
        # uploaded seconds later without one (mod 736527, r17)
        profile = {"files": [
            {"id": "1915254", "name": "multiplayer-roaming-r17.zip",
             "date": "1796217558", "version": "r17"},
            {"id": "1915255", "name": "village-quests-in-hub-r8.zip",
             "date": "1796217574", "version": ""},
            {"id": "1877207", "name": "shared-urgent-quests-r2.zip",
             "date": "1793849032", "version": ""},
        ]}

        files = current_files(profile)
        self.assertEqual([item["id"] for item in files], ["1915254"])
        self.assertEqual(pick_installable_file(profile, None)["id"],
                         "1915254")
        self.assertEqual(
            pick_installable_file(profile, None,
                                  want_id="1915254")["id"], "1915254")

    def test_hotfix_bump_keeps_sibling_parts(self):
        # one page, three parts: only the compat patch moved to a hotfix
        profile = {"version": "v1.4", "files": [
            {"id": "1936819", "name": "titanbreak-alldiff-new.7z",
             "date": "1797336885", "version": "v1.4"},
            {"id": "1943214", "name": "titanbreak-de-compatpatch-alldiff_03559.7z",
             "date": "1797696940", "version": "v1.4.1"},
            {"id": "1926232", "name": "titanbreak-endemicdlc-alldiff.7z",
             "date": "1796795112", "version": "v1.4"},
            {"id": "1472940", "name": "hb_tb_defence_nerf_-OJIDmj.zip",
             "date": "1751866354", "version": ""},
        ]}

        files = current_files(profile)
        self.assertEqual([item["id"] for item in files],
                         ["1936819", "1926232", "1943214"])
        self.assertEqual(pick_installable_file(profile, None)["id"],
                         "1936819")

    def test_unorderable_versions_keep_every_upload(self):
        # a later patch tagged alpha must not hide the main release (752694)
        profile = {"version": "v1.e", "files": [
            {"id": "1929973", "name": "combat_cross_v1e.zip",
             "date": "1797017589", "version": "v1.e"},
            {"id": "1930040",
             "name": "mhgu_de_experimental-compatibility-patch_alpha01.zip",
             "date": "1797019756", "version": "alpha0.1"},
        ]}

        files = current_files(profile)
        self.assertEqual([item["id"] for item in files],
                         ["1929973", "1930040"])
        self.assertEqual(pick_installable_file(profile, None)["id"],
                         "1929973")

    def test_package_groups_and_selected_zip_extraction(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = os.path.join(temporary, "package.zip")
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("manifest.json", "{}")
                archive.writestr("Mods/alpha/romfs/main.arc", "alpha")
                archive.writestr("Mods/beta/romfs/main.arc", "beta")
                archive.writestr("Mods/optional/readme.txt", "optional")

            groups = inspect_package_groups(archive_path)
            by_prefix = {group["member_prefix"]: group for group in groups}
            self.assertEqual(set(by_prefix), {
                "Mods/alpha", "Mods/beta", "Mods/optional",
            })
            self.assertFalse(by_prefix["Mods/optional"]["default_enabled"])

            destination = Path(temporary) / "selected"
            safe_extract(
                archive_path, str(destination),
                member_prefix=by_prefix["Mods/alpha"]["member_prefix"],
                member_paths=by_prefix["Mods/alpha"]["member_paths"])
            self.assertEqual(
                (destination / "romfs" / "main.arc").read_text(),
                "alpha")
            self.assertTrue((destination / "manifest.json").is_file())
            self.assertFalse((destination / "romfs" / "other.arc").exists())

    def test_package_group_reports_root_manifest_presence(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = os.path.join(temporary, "package.zip")
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("manifest.json", "{}")
                archive.writestr("Mods/alpha/romfs/main.arc", "alpha")

            groups = inspect_package_groups(archive_path)
            self.assertTrue(groups[0]["has_manifest"])

    def test_sibling_mod_folders_keep_their_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = os.path.join(temporary, "package.zip")
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("Extra/notes.txt", "n")
                archive.writestr("A/manifest.json", "{}")
                archive.writestr("A/romfs/a.bin", "a")
                archive.writestr("B/manifest.json", "{}")
                archive.writestr("B/romfs/b.bin", "b")

            groups = {group["member_prefix"]: group
                      for group in inspect_package_groups(archive_path)}
            self.assertEqual(
                set(groups["A"]["member_paths"]),
                {"A/manifest.json", "A/romfs/a.bin"})
            self.assertEqual(
                set(groups["B"]["member_paths"]),
                {"B/manifest.json", "B/romfs/b.bin"})
            self.assertTrue(groups["A"]["default_enabled"])
            self.assertFalse(groups["Extra"]["default_enabled"])

    def test_generated_manifest_writes_metadata_without_overwriting(self):
        with tempfile.TemporaryDirectory() as temporary:
            metadata = {
                "manifest_version": 1,
                "id": "gamebanana/mod-746222",
                "name": "Example Mod",
            }

            self.assertTrue(write_generated_manifest(temporary, metadata))
            path = os.path.join(temporary, "manifest.json")
            with open(path, "r", encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), metadata)
            self.assertFalse(write_generated_manifest(
                temporary, {"id": "gamebanana/replacement"}))
            with open(path, "r", encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), metadata)

    def test_generated_manifest_metadata_has_valid_identity_and_fields(self):
        metadata = generated_manifest_metadata({
            "mod_id": "746222",
            "name": "Steam Integration",
            "author": "Example Author",
            "version": "2.0",
            "description": "Adds Steam support.",
            "page_url": "https://gamebanana.com/mods/746222",
        }, {
            "id": "mod:steam-hubs",
            "name": "steam-hubs",
        }, file_id="42")

        self.assertEqual(metadata["id"],
                         "gamebanana/mod-746222-mod-steam-hubs")
        self.assertEqual(metadata["authors"], ["Example Author"])
        self.assertEqual(metadata["version"], "2.0")
        self.assertEqual(metadata["page_url"],
                         "https://gamebanana.com/mods/746222")

    def test_generated_manifest_description_hides_the_marker(self):
        metadata = generated_manifest_metadata({
            "mod_id": "746222",
            "name": "WIP Mod",
            "description": "wip <&*hotdog^> more soon",
            "page_url": "https://gamebanana.com/mods/746222",
        }, {"id": "mod:x", "name": "x"})

        self.assertEqual(metadata["description"], "wip more soon")

    def test_existing_manifest_txt_prevents_generated_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            with open(os.path.join(temporary, "manifest.txt"), "w",
                      encoding="utf-8") as handle:
                handle.write("manifest_version=1\n")

            self.assertFalse(write_generated_manifest(
                temporary, {"id": "gamebanana/mod-123"}))
            self.assertFalse(os.path.exists(
                os.path.join(temporary, "manifest.json")))

    def test_module_package_is_classified_and_extracted_to_module_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = os.path.join(temporary, "module.zip")
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(
                    "engine_modules/camera/camera.dll", b"native module")
                archive.writestr("engine_modules/camera/readme.txt", "info")
                archive.writestr("romfs/overlay.arc", b"mod")

            groups = inspect_package_groups(archive_path)
            module = next(group for group in groups
                          if group["install_kind"] == "module")
            mod = next(group for group in groups
                       if group["install_kind"] == "mod")
            self.assertEqual(module["module_name"], "camera")
            self.assertEqual(mod["member_prefix"], "")

            destination = Path(temporary) / "selected-module"
            safe_extract(
                archive_path, str(destination),
                member_prefix=module["member_prefix"],
                member_paths=module["member_paths"],
                allow_module=True)
            self.assertTrue((destination / "camera.dll").is_file())
            self.assertTrue((destination / "readme.txt").is_file())
            self.assertFalse((destination / "romfs").exists())

    def test_module_folder_label_does_not_override_binary_name(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = os.path.join(temporary, "steam-integration.zip")
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(
                    "Recomp Modules/steam_integration/"
                    "steam_integration.dll", b"native module")
                archive.writestr(
                    "Recomp Modules/steam_integration/config.json", "{}")

            groups = inspect_package_groups(archive_path, {
                "category": "Recomp-Module",
            })
            self.assertEqual(len(groups), 1)
            self.assertEqual(groups[0]["module_name"], "steam_integration")
            self.assertEqual(groups[0]["member_prefix"],
                             "Recomp Modules/steam_integration")
            self.assertEqual(len(groups[0]["member_paths"]), 2)

    def test_module_group_excludes_enabled_list_and_keeps_sidecar_library(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = os.path.join(temporary, "steam-integration.zip")
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(
                    "engine_modules/steam-hubs/steam-hubs.so", b"module")
                archive.writestr(
                    "engine_modules/steam-hubs/libsteam_api.so",
                    b"module dependency")
                archive.writestr("engine_modules/enabled.txt", "steam-hubs\n")

            groups = inspect_package_groups(archive_path, {
                "category": "Recomp-Module",
            })
            self.assertEqual(len(groups), 1)
            module = groups[0]
            self.assertEqual(module["install_kind"], "module")
            self.assertEqual(module["module_name"], "steam-hubs")
            self.assertEqual(set(module["member_paths"]), {
                "engine_modules/steam-hubs/steam-hubs.so",
                "engine_modules/steam-hubs/libsteam_api.so",
            })

            destination = Path(temporary) / "module"
            safe_extract(
                archive_path, str(destination),
                member_prefix=module["member_prefix"],
                member_paths=module["member_paths"],
                allow_module=True)
            self.assertTrue((destination / "steam-hubs.so").is_file())
            self.assertTrue((destination / "libsteam_api.so").is_file())
            self.assertFalse((destination / "enabled.txt").exists())

    def test_unselected_module_binary_does_not_block_selected_group(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = os.path.join(temporary, "modules.zip")
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(
                    "engine_modules/steam-hubs/steam-hubs.so", b"module")
                archive.writestr(
                    "engine_modules/other/other.so", b"other module")

            groups = inspect_package_groups(archive_path)
            selected = next(group for group in groups
                            if group["module_name"] == "steam-hubs")
            destination = Path(temporary) / "selected"
            safe_extract(
                archive_path, str(destination),
                member_prefix=selected["member_prefix"],
                member_paths=selected["member_paths"],
                allow_module=True)

            self.assertTrue((destination / "steam-hubs.so").is_file())
            self.assertFalse((destination / "other.so").exists())

    def test_module_executable_allowance_does_not_allow_exe_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = os.path.join(temporary, "unsafe-module.zip")
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr(
                    "engine_modules/camera/camera.dll", b"module")
                archive.writestr(
                    "engine_modules/camera/dropper.exe", b"executable")

            module = next(
                group for group in inspect_package_groups(archive_path)
                if group["install_kind"] == "module")
            with self.assertRaises(ArchiveSafetyError):
                safe_extract(
                    archive_path, os.path.join(temporary, "out"),
                    member_prefix=module["member_prefix"],
                    member_paths=module["member_paths"],
                    allow_module=True)


if __name__ == "__main__":
    unittest.main()
