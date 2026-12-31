# manifest names, group rules, and v4 parsing

from types import SimpleNamespace
import json
import os
import tempfile
import unittest
import zipfile

from dreamsort import mod_presets
from dreamsort.gamebanana.packages import inspect_package_groups
from dreamsort.gamebanana.policy import archive_usable, manifest_at_root
from dreamsort.manifest_files import (READ_ORDER, ROOT_MANIFEST_NAMES,
                                      is_manifest_name, is_root_manifest)
from dreamsort.rules.manifest import (
    CURRENT_MANIFEST_VERSION, MANIFEST_NAMES, find_manifest,
    parse_manifest_text
)
from dreamsort.rules.resolver import validate
from dreamsort.rules.store import rules_from_manifest
from dreamsort.ui.details_panel import page_link, page_links
from dreamsort.ui.view.details import ViewDetailsMixin
from dreamsort.ui.view.details_recomp import ViewRecompDetailsMixin

def _manifest(mod_id):
    return json.dumps({"manifest_version": 3, "id": mod_id, "name": mod_id})


class ManifestNameTests(unittest.TestCase):
    def test_manifest_helpers_and_priorities(self):
        self.assertEqual(MANIFEST_NAMES, [
            "manifest_dreamsort.json", "manifest.json", "manifest.txt",
            "mod.txt", "info.txt", "mod.json", "info.json", "plugin.json"])
        self.assertEqual(MANIFEST_NAMES, list(READ_ORDER))
        self.assertEqual(READ_ORDER[:3], ROOT_MANIFEST_NAMES)

        for name in ("manifest_dreamsort.json", "Manifest_DreamSort.JSON",
                     "manifest.json", "Manifest.TXT",
                     "romfs/manifest.json", "romfs\\manifest.json"):
            self.assertTrue(is_manifest_name(name), name)
        for name in ("info.txt", "manifest.jsonc"):
            self.assertFalse(is_manifest_name(name), name)
        for name in ("manifest_dreamsort.json", "manifest.json",
                     "Manifest.txt"):
            self.assertTrue(is_root_manifest(name), name)
        for name in ("romfs/manifest.json", "romfs\\manifest.json", ""):
            self.assertFalse(is_root_manifest(name), name)

        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(manifest_at_root(folder))
            open(os.path.join(folder, "info.txt"), "w").close()
            self.assertFalse(manifest_at_root(folder))
            open(os.path.join(folder, "Manifest_DreamSort.JSON"), "w").close()
            self.assertTrue(manifest_at_root(folder))

        with tempfile.TemporaryDirectory() as folder:
            for name in ("info.txt", "manifest.txt", "mod.txt",
                         "manifest.json", "manifest_dreamsort.json"):
                open(os.path.join(folder, name), "w").close()
            self.assertEqual(os.path.basename(find_manifest(folder)),
                             "manifest_dreamsort.json")

        self.assertTrue(archive_usable("mod.zip"))
        self.assertTrue(archive_usable("mod.7Z"))
        self.assertFalse(archive_usable("mod.txt"))


class GroupManifestMatrixTests(unittest.TestCase):
    # the two old prefix-walkers agreed here; the single helper must too

    def _groups(self, members):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "package.zip")
            with zipfile.ZipFile(path, "w") as archive:
                for name, data in members.items():
                    archive.writestr(name, data)
            return inspect_package_groups(path)

    @staticmethod
    def _group(groups, prefix):
        return next(group for group in groups
                    if group["member_prefix"] == prefix)

    def test_group_manifest_rules(self):
        cases = (
            ("inside",
             {"mod/romfs/data.bin": b"content",
              "mod/manifest_dreamsort.json": _manifest("tester/inside")},
             "mod", True, "tester/inside"),
            ("loose_root",
             {"mod/romfs/data.bin": b"content",
              "manifest.json": _manifest("tester/loose")},
             "mod", True, None),
            ("nested_not_root",
             {"mod/romfs/manifest.json": b"{}"},
             "mod", False, None),
            ("other_folder",
             {"alpha/romfs/data.bin": b"content",
              "beta/manifest.json": _manifest("tester/other")},
             "alpha", False, None),
        )
        for name, members, prefix, has_manifest, manifest_id in cases:
            with self.subTest(case=name):
                group = self._group(self._groups(members), prefix)
                self.assertEqual(group["has_manifest"], has_manifest)
                if manifest_id is None:
                    self.assertNotIn("manifest", group)
                else:
                    self.assertEqual(group["manifest"]["id"], manifest_id)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ManifestV4Tests(unittest.TestCase):
    def test_v4_json_text_and_templates(self):
        self.assertEqual(CURRENT_MANIFEST_VERSION, 4)
        manifest, warnings = parse_manifest_text(json.dumps({
            "manifest_version": 4,
            "id": "tester/ui-mod",
            "name": "UI Mod",
            "category": "Frameworks/Libraries",
            "targets": ["switch", "Recomp"],
        }), "manifest.json")
        self.assertEqual(warnings, [])
        self.assertEqual(manifest["manifest_version"], 4)
        self.assertEqual(manifest["category"], "frameworks")
        self.assertEqual(manifest["targets"], ("game", "recomp"))

        text, warnings = parse_manifest_text(
            "manifest_version=4\n"
            "id=tester/text-mod\n"
            "name=Text Mod\n"
            "category=weapons\n"
            "targets=game+recomp\n",
            "manifest.txt")
        self.assertEqual(warnings, [])
        self.assertEqual(text["category"], "weapons")
        self.assertEqual(text["targets"], ("game", "recomp"))

        for name, filename, expected_category in (
                ("manifest_template.json", "manifest.json", "gameplay"),
                ("manifest_template.txt", "manifest.txt", "gameplay")):
            with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
                template, warnings = parse_manifest_text(handle.read(), filename)
            self.assertEqual(warnings, [], name)
            self.assertEqual(template["manifest_version"], 4, name)
            self.assertEqual(template["category"], expected_category, name)
            self.assertEqual(template["targets"], ("game", "recomp"), name)
            self.assertTrue(template["github_url"].startswith(
                "https://github.com/"), name)

        with open(os.path.join(ROOT, "manifest_blank.json"),
                  encoding="utf-8") as handle:
            blank = json.load(handle)
        self.assertEqual(blank["manifest_version"], 4)
        self.assertEqual(blank["category"], "")
        self.assertEqual(blank["targets"], [])
        self.assertEqual(blank["github_link"], "")
        self.assertNotIn("options", blank)

    def test_v3_support_and_feature_warnings(self):
        v3, warnings = parse_manifest_text(json.dumps({
            "manifest_version": 3,
            "id": "tester/v3-mod",
            "name": "V3 Mod",
            "requires": {"fexty12573/forge": {
                "version": ">=2.0", "targets": ["game"]}},
        }), "manifest.json")
        self.assertEqual(warnings, [])
        self.assertEqual(v3["manifest_version"], 3)
        self.assertEqual(v3["category"], "")
        self.assertEqual(v3["targets"], ())
        self.assertEqual(v3["requires"]["fexty12573/forge"],
                         {"version": ">=2.0", "targets": ["game"]})

        old_v3, warnings = parse_manifest_text(json.dumps({
            "manifest_version": 3,
            "id": "tester/old-v3",
            "category": "ui",
            "targets": ["recomp"],
        }), "manifest.json")
        self.assertEqual(old_v3["category"], "ui")
        self.assertEqual(old_v3["targets"], ("recomp",))
        self.assertTrue(any("need manifest_version 4" in note for note in warnings))

        v2, warnings = parse_manifest_text(json.dumps({
            "manifest_version": 2,
            "id": "tester/v2-mod",
            "requires": {"fexty12573/forge": {
                "version": ">=2.0", "targets": ["game"]}},
        }), "manifest.json")
        self.assertTrue(any("need manifest_version 3" in note for note in warnings))

        future, warnings = parse_manifest_text(json.dumps({
            "manifest_version": 5,
            "id": "tester/future",
            "category": "ui",
        }), "manifest.json")
        self.assertEqual(future["category"], "ui")
        self.assertTrue(any("newer than supported (4)" in note
                            for note in warnings))

    def test_unknown_values_and_target_warning(self):
        manifest, warnings = parse_manifest_text(json.dumps({
            "manifest_version": 4,
            "id": "tester/odd",
            "category": "banana",
            "targets": ["game", "bogus"],
        }), "manifest.json")
        self.assertEqual(manifest["category"], "")
        self.assertEqual(manifest["targets"], ("game", "bogus"))
        self.assertTrue(any("unknown category" in note for note in warnings))
        self.assertTrue(any("unknown target" in note for note in warnings))

        rules = rules_from_manifest({
            "id": "tester/recomp-only",
            "category": "ui",
            "targets": ("recomp",),
        }, "ryujinx")
        self.assertEqual(rules.category, "ui")
        self.assertEqual(rules.targets, ("recomp",))
        mismatch = validate({"tester/recomp-only"}, {"tester/recomp-only"},
                            {rules.mod_id: rules}, target="game")
        self.assertEqual([(v.kind, v.severity) for v in mismatch],
                         [("TARGET_MISMATCH", "warning")])
        self.assertEqual(validate({"tester/recomp-only"},
                                  {"tester/recomp-only"},
                                  {rules.mod_id: rules}, target="recomp"), [])
        self.assertEqual(validate({"tester/recomp-only"},
                                  {"tester/recomp-only"},
                                  {rules.mod_id: rules}), [])

        parsed_rules = rules_from_manifest(manifest, "game")
        self.assertEqual(parsed_rules.targets, ("game", "bogus"))

        odd, warnings = parse_manifest_text(json.dumps({
            "manifest_version": 4,
            "id": "tester/bad-targets",
            "targets": 123,
            "requires": {"x": {"version": ">=1", "targets": True}},
        }), "manifest.json")
        self.assertEqual(odd["targets"], ())
        self.assertEqual(odd["requires"]["x"], ">=1")
        self.assertEqual(warnings, [])
        self.assertEqual(validate({"tester/odd"}, {"tester/odd"},
                                  {"tester/odd": parsed_rules}, target="game"), [])
        self.assertEqual(mod_presets.normalize_category("QoL"), "qol")

        fields = ViewDetailsMixin._manifest_option_fields(
            SimpleNamespace(mode="recomp"),
            {"category": "ui", "targets": ("game",)}, None)
        self.assertEqual(fields[0][:2], ("Category", "UI"))
        self.assertIn("not this mode", fields[1][1])

    def test_github_link_parses_and_reaches_details_links(self):
        manifest, warnings = parse_manifest_text(json.dumps({
            "manifest_version": 4,
            "id": "tester/ui-mod",
            "gamebananalink": "https://gamebanana.com/mods/1",
            "github_link": "https://github.com/tester/ui-mod",
        }), "manifest.json")
        self.assertEqual(warnings, [])
        self.assertEqual(manifest["page_url"],
                         "https://gamebanana.com/mods/1")
        self.assertEqual(manifest["github_url"],
                         "https://github.com/tester/ui-mod")

        text, warnings = parse_manifest_text(
            "manifest_version=4\n"
            "id=tester/text-mod\n"
            "GameBanana Page=https://gamebanana.com/mods/2\n"
            "GitHub Page=https://github.com/tester/text-mod\n",
            "manifest.txt")
        self.assertEqual(warnings, [])
        self.assertEqual(text["github_url"],
                         "https://github.com/tester/text-mod")

        rules = rules_from_manifest(manifest, "ryujinx")
        self.assertEqual(rules.github_url,
                         "https://github.com/tester/ui-mod")
        self.assertEqual(page_link("https://github.com/tester/ui-mod"),
                         ("GitHub \u2197",
                          "https://github.com/tester/ui-mod"))
        self.assertEqual(page_links((
            "https://gamebanana.com/mods/1",
            "https://github.com/tester/ui-mod/",
            "https://github.com/tester/ui-mod",
        )), [("GameBanana \u2197", "https://gamebanana.com/mods/1"),
             ("GitHub \u2197", "https://github.com/tester/ui-mod/")])

        recorded = []

        class FakeDetails:
            def __getattr__(self, _name):
                return lambda *args, **kwargs: None

            def sheet_byline(self, parts):
                recorded.extend(parts)

        mod_dir = os.path.join(ROOT, "tests")
        fake = SimpleNamespace(
            current_details_mod="", details=FakeDetails(),
            mode="ryujinx",
            emulator=SimpleNamespace(
                mods_path=mod_dir, special_cheats_folder_name="__cheats__",
                cheat_only_mods=set(), conflicts={},
                mod_stats={"folder-mod": (1, 2048)},
                strip_prefix=lambda name: name),
            current_state="ready",
            cheat_files_model=[],
            _display_name=lambda mod_id, fallback: "UI Mod",
            _load_manifest_raw=lambda mod_id: manifest,
            _load_mod_rules=lambda mod_id: rules,
            _version_pill=lambda version: None,
            _mod_folder=lambda mod_id: "",
            _is_mod_enabled=lambda mod_id: True,
            _details_toggle_mod=lambda mod_id: None,
            _check_update=lambda mod_id: None,
            _copy_mod_path=lambda path: None,
            _delete_mod=lambda mod_id: None,
            _rule_status_rows=lambda rule, raw: ([], [], {}),
            _manifest_option_fields=lambda raw, rule: [],
            _order_fields=lambda mod_id, rule: [],
            _dep_fields=lambda title, rows, empty: [],
            _conflict_fields=lambda rows, mod_id: [],
            _dir_stats=lambda path: (1, 2048),
            _live_conflicts=lambda mod_id: {},
            _conflict_later_wins=lambda: False,
        )
        ViewDetailsMixin._show_conflict_details(fake, "folder-mod")
        self.assertEqual(recorded, [
            ("GameBanana \u2197", "https://gamebanana.com/mods/1"),
            ("GitHub \u2197", "https://github.com/tester/ui-mod"),
        ])

        recorded.clear()
        recomp = SimpleNamespace(
            current_details_mod="", details=FakeDetails(), mode="recomp",
            recomp=SimpleNamespace(
                mods={"folder-mod": {"orderable": True}},
                get_current_mod_path=lambda mod_id: "",
                mergeable_arcs={}),
            mod_enabled={"folder-mod": True},
            _display_name=lambda mod_id, fallback: "UI Mod",
            _load_manifest_raw=lambda mod_id: manifest,
            _load_mod_rules=lambda mod_id: rules,
            _version_pill=lambda version: None,
            _toggle_recomp_mod=lambda mod_id: None,
            _check_update=lambda mod_id: None,
            _copy_mod_path=lambda path: None,
            _delete_mod=lambda mod_id: None,
            _rule_status_rows=lambda rule, raw: ([], [], {}),
            _manifest_option_fields=lambda raw, rule: [],
            _dep_fields=lambda title, rows, empty: [],
            _conflict_fields=lambda rows, mod_id: [],
            _recomp_order_index=lambda: {},
            _load_order_text=lambda rule: "No rules",
            _recomp_conflict_view=lambda: {},
            _recomp_latest=lambda mods, index: mods[0],
            _recomp_enabled=lambda mod_id: True,
        )
        ViewRecompDetailsMixin._show_recomp_mod_details(recomp, "folder-mod")
        self.assertEqual(recorded, [
            ("GameBanana \u2197", "https://gamebanana.com/mods/1"),
            ("GitHub \u2197", "https://github.com/tester/ui-mod"),
        ])

if __name__ == "__main__":
    unittest.main()
