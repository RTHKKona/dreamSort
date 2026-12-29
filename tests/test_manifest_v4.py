# manifest v4: category, mod-level targets, and v3 compatibility

import json
import os
import unittest
from types import SimpleNamespace

from dreamsort import mod_presets
from dreamsort.rules.manifest import (
    CURRENT_MANIFEST_VERSION, parse_manifest_text
)
from dreamsort.rules.resolver import validate
from dreamsort.rules.store import rules_from_manifest
from dreamsort.ui.details_panel import page_link, page_links
from dreamsort.ui.view.details import ViewDetailsMixin
from dreamsort.ui.view.details_recomp import ViewRecompDetailsMixin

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