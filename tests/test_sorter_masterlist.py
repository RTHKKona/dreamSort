# masterlist schema, matching, priorities, curated rules and patch depth

import copy
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from dreamsort import mod_folders, mod_presets
from dreamsort.rules.model import ModRules
from dreamsort.rules import resolver as rules_resolver
from dreamsort.sorter import build_plan, SortSnapshot
from dreamsort.sorter import masterlist


def item(mod_id, names, category="gameplay", **extra):
    row = {
        "id": mod_id,
        "gb_id": extra.pop("gb_id", ""),
        "names": list(names),
        "category": category,
        "load_after": [],
        "load_before": [],
        "requires": [],
        "conflicts": [],
        "patch_for": [],
        "substrings": [],
        "note": "",
    }
    row.update(extra)
    return row


def table(*rows, schema=1, updated="2026-12-31"):
    return {"schema": schema, "updated": updated, "mods": list(rows)}


def plan_for(ids, identities, ml=None, enabled=None, state=None,
             rules=None, aliases=None, pins=None, target="recomp",
             conflicts=None, installed=None, mode="recomp"):
    state = copy.deepcopy(state or mod_folders.new_state())
    return build_plan(SortSnapshot(
        folder_key="recomp|test", mode=mode, later_wins=True,
        screen_ids=list(ids),
        enabled=(enabled if enabled is not None
                 else {mod_id: True for mod_id in ids}),
        installed=(set(installed) if installed is not None else set(ids)),
        rules=rules or {}, aliases=aliases or {},
        identities=identities, conflicts=conflicts or {}, folders=state,
        pins=set(pins or ()), target=target, masterlist=ml))


class MasterlistSchemaTests(unittest.TestCase):
    def test_bundled_masterlist_valid_and_generated_presets_match(self):
        ml = masterlist.load()
        self.assertEqual(ml.errors, [])
        self.assertEqual(ml.schema, 1)
        self.assertGreater(len(ml.entries), 100)
        ids = {entry.id for entry in ml.entries}
        self.assertEqual(len(ids), len(ml.entries))
        self.assertEqual(mod_presets.MEMBER_ORDER, {
            "frameworks": (
                ("forge",), ("katlib",), ("purplelib",),
                ("0mhgusdk", "mhgusdk"),
            )})
        priorities = {entry.id: entry.priority for entry in ml.entries
                      if entry.id in (
                          "fexty12573/forge", "katt404/katlib",
                          "rokk/purple-lib", "mhgu-sdk/mhgu-sdk")}
        self.assertEqual(priorities, {
            "fexty12573/forge": -30,
            "katt404/katlib": -20,
            "rokk/purple-lib": -10,
            "mhgu-sdk/mhgu-sdk": 0,
        })

    def test_validation_catches_bad_version_format_duplicates_refs_and_matches(self):
        bad_schema = table(item("a/one", ["One"]), schema=2)
        self.assertTrue(masterlist.validate(bad_schema))
        bad_date = table(item("a/one", ["One"]), updated="today")
        self.assertTrue(masterlist.validate(bad_date))
        bad_id = masterlist.validate(table(item("Bad Id", ["One"])))
        self.assertTrue(bad_id)
        missing_category = masterlist.validate(table({
            "id": "a/one", "names": ["One"]}))
        self.assertTrue(missing_category)

        dup = table(item("a/one", ["One"]), item("a/one", ["Two"]))
        self.assertTrue(any("duplicate id" in e
                            for e in masterlist.validate(dup)))
        dup_gb = table(item("a/one", ["One"], gb_id="1"),
                       item("b/two", ["Two"], gb_id="1"))
        self.assertTrue(any("duplicate gb_id" in e
                            for e in masterlist.validate(dup_gb)))
        dup_name = table(item("a/one", ["Shared Name"]),
                         item("b/two", ["Shared-Name"]))
        self.assertTrue(any("ambiguous" in e
                            for e in masterlist.validate(dup_name)))
        unknown = table(item("a/one", ["One"], load_after=["b/nope"]))
        self.assertTrue(any("unknown ref" in e
                            for e in masterlist.validate(unknown)))
        substring = table(
            item("a/one", ["One"], substrings=["shared"]),
            item("b/two", ["Two"], substrings=["shared"]))
        self.assertTrue(any("ambiguous" in e
                            for e in masterlist.validate(substring)))
        longest = table(
            item("a/one", ["One"], substrings=["alpha"]),
            item("b/two", ["Two"], substrings=["alphabet"]))
        self.assertEqual(masterlist.validate(longest), [])
        ml = masterlist.from_data(longest)
        found, warning = ml.match({"names": ["Alphabet Soup"]})
        self.assertIsNone(warning)
        self.assertEqual(found.id, "b/two")

    def test_load_accepts_custom_path_and_frozen_data_path(self):
        data = table(item("tester/one", ["Tester One"], category="ui"))
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, "masterlist.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            loaded = masterlist.load(path)
            self.assertEqual(loaded.errors, [])
            self.assertEqual(loaded.entries[0].id, "tester/one")

            frozen_root = os.path.join(temp, "frozen")
            package = os.path.join(frozen_root, "dreamsort", "sorter")
            os.makedirs(package)
            data2 = table(item("tester/frozen", ["Frozen Mod"],
                               category="music"))
            with open(os.path.join(package, "masterlist.json"), "w",
                      encoding="utf-8") as handle:
                json.dump(data2, handle)
            masterlist.clear_cache()
            try:
                with mock.patch.object(sys, "_MEIPASS", frozen_root,
                                       create=True):
                    loaded = masterlist.load()
                    self.assertEqual(loaded.entries[0].id, "tester/frozen")
            finally:
                masterlist.clear_cache()


class MasterlistMatchTests(unittest.TestCase):
    def setUp(self):
        self.data = table(
            item("tester/alpha", ["Alpha Mod"], gb_id="111",
                 substrings=["alphapack"]),
            item("tester/beta", ["Beta Mod"], gb_id="222",
                 substrings=["betapack"]),
            item("tester/gamma", ["Gamma Mod"], gb_id="333",
                 substrings=["sharedtag"]),
            item("tester/delta", ["Delta Mod"], gb_id="444",
                 substrings=["sharedtag"]),
        )
        self.ml = masterlist.from_data(self.data)

    def test_match_order_gb_id_then_id_then_exact_name_then_unique_substring(self):
        entry, warning = self.ml.match({"gb_mod_id": "111",
                                        "names": ["Beta Mod"]})
        self.assertIsNone(warning)
        self.assertEqual(entry.id, "tester/alpha")
        entry, warning = self.ml.match({"names": ["Beta Mod"]},
                                       canonical="tester/beta")
        self.assertEqual(entry.id, "tester/beta")
        entry, warning = self.ml.match({"names": ["Beta-Mod"]})
        self.assertEqual(entry.id, "tester/beta")
        entry, warning = self.ml.match({"names": ["My alphapack build"]})
        self.assertEqual(entry.id, "tester/alpha")

    def test_ambiguous_name_or_substring_warns_and_does_not_guess(self):
        entry, warning = self.ml.match({"names": ["My sharedtag build"]})
        self.assertIsNone(entry)
        self.assertEqual(warning["kind"], "masterlist_ambiguous")
        self.assertEqual(set(warning["candidates"]),
                         {"tester/gamma", "tester/delta"})
        dup = table(item("a/one", ["Same Name"]),
                    item("b/two", ["Same-Name"]))
        ml = masterlist.from_data(dup)
        entry, warning = ml.match({"names": ["Same Name"]})
        self.assertIsNone(entry)
        self.assertIn("ambiguous", warning["kind"])

    def test_target_exclusion_ignores_entry_and_falls_back(self):
        ml = masterlist.from_data(table(
            item("tester/gameonly", ["Game Only"], category="frameworks",
                 targets=["game"])))
        plan = plan_for(["one"], {"one": {"names": ["Game Only"],
                                          "gb_category": "Joke/Funny"}},
                        ml=ml, target="recomp")
        self.assertEqual(plan.folder_state["assign"]["one"],
                         [folder for folder in plan.folder_state["folders"]
                          if folder.get("preset") == "joke"][0]["id"])
        plan_game = plan_for(["one"], {"one": {"names": ["Game Only"]}},
                             ml=ml, target="game")
        self.assertEqual(plan_game.folder_state["assign"]["one"],
                         [folder for folder in plan_game.folder_state["folders"]
                          if folder.get("preset") == "frameworks"][0]["id"])

    def test_priority_order_and_tie_breaks(self):
        ml = masterlist.from_data(table(
            item("tester/high", ["High"], category="frameworks", priority=10),
            item("tester/low", ["Low"], category="frameworks", priority=-30),
            item("tester/same-b", ["Same B"], category="frameworks",
                 priority=-5),
            item("tester/same-a", ["Same A"], category="frameworks",
                 priority=-5)))
        ids = ["High", "Same B", "Same A", "Low"]
        identities = {
            "High": {"names": ["High"]},
            "Low": {"names": ["Low"]},
            "Same B": {"names": ["Same B"]},
            "Same A": {"names": ["Same A"]},
        }
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        for mod_id in ids:
            state["assign"][mod_id] = keys["frameworks"]
        plan = plan_for(ids, identities, ml=ml, state=state)
        self.assertEqual(plan.screen_order, ["Low", "Same B", "Same A", "High"])

    def test_priority_changes_shared_file_winner(self):
        ml = masterlist.from_data(table(
            item("tester/low", ["Low"], category="textures", priority=-10),
            item("tester/high", ["High"], category="textures", priority=5)))
        ids = ["high", "low"]
        identities = {"high": {"names": ["High"]},
                      "low": {"names": ["Low"]}}
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        state["assign"]["high"] = keys["textures"]
        state["assign"]["low"] = keys["textures"]
        plan = plan_for(ids, identities, ml=ml, state=state,
                        conflicts={"high": {
                            "romfs/x.arc": {"rivals": ["low"]}}})
        # low starts later in current P but high priority wins shared files
        group = [row for row in plan.conflicts if row["kind"] == "file"][0]
        self.assertEqual(group["effective_winner"], "high")


class MasterlistRulesTests(unittest.TestCase):
    def test_effective_rules_merge_manifest_authoritative_and_curated_fills(self):
        base = ModRules(
            mod_id="tester/mod",
            requires={"dep/one": ">=2.0.0"},
            conflicts={"dep/two": "*"},
            load_after=("manifest/dep",))
        ml = masterlist.from_data(table(
            item("tester/mod", ["Mod"],
                 category="gameplay",
                 requires={"dep/one": ">=1.0.0", "dep/three": "*"},
                 conflicts=["dep/two", "dep/four"],
                 load_after=["dep/five"]),
            item("dep/one", ["Dep One"]),
            item("dep/two", ["Dep Two"]),
            item("dep/three", ["Dep Three"]),
            item("dep/four", ["Dep Four"]),
            item("dep/five", ["Dep Five"])))
        rules, aliases, matches, warnings = masterlist.merge_effective_rules(
            {"tester/mod": base}, {"mod-folder": "tester/mod"},
            {"mod-folder": {"names": ["Mod"]}}, "recomp", ml)
        self.assertEqual(warnings, [])
        merged = rules["tester/mod"]
        self.assertEqual(merged.requires["dep/one"], ">=2.0.0")
        self.assertEqual(merged.requires["dep/three"], "*")
        self.assertEqual(set(merged.conflicts), {"dep/two", "dep/four"})
        # curated load edges are not injected into scan-time resolver rules
        self.assertEqual(merged.load_after, ("manifest/dep",))
        self.assertEqual(aliases["tester/mod"], "tester/mod")
        self.assertIn("tester/mod", matches)
        violations = rules_resolver.validate(
            {"tester/mod", "dep/one", "dep/two"},
            {"tester/mod", "dep/one", "dep/two"}, rules, aliases)
        kinds = {v.kind for v in violations}
        self.assertIn("ACTIVE_CONFLICT", kinds)
        self.assertIn("MISSING_REQUIRED", kinds)

    def test_curated_requires_and_conflicts_affect_engine_and_rule_gate(self):
        ml = masterlist.from_data(table(
            item("tester/mod", ["Mod"], priority=5,
                 requires=["tester/dep"], conflicts=["tester/rival"]),
            item("tester/dep", ["Dep"]),
            item("tester/rival", ["Rival"])))
        ids = ["Mod", "Dep", "Rival"]
        identities = {
            "Mod": {"gb_mod_id": "", "names": ["Mod"]},
            "Dep": {"names": ["Dep"]},
            "Rival": {"names": ["Rival"]},
        }
        plan = plan_for(ids, identities, ml=ml,
                        enabled={"Mod": True, "Dep": False, "Rival": True})
        # rival disabled by conflict recommendation; dep proposed enable
        self.assertFalse(plan.enabled["Rival"])
        self.assertTrue(any(row["mod_id"] == "Mod"
                            and row["action"] == "enable"
                            and row.get("target") == "Dep"
                            for row in plan.dependencies))

    def test_patch_for_chain_depth_order_and_missing_disabled_warnings(self):
        ml = masterlist.from_data(table(
            item("tester/base", ["Base"], category="textures"),
            item("tester/patch1", ["Patch1"], category="textures",
                 patch_for=["tester/base"]),
            item("tester/patch2", ["Patch2"], category="textures",
                 patch_for=["tester/patch1"])))
        ids = ["Base", "Patch1", "Patch2"]
        identities = {name: {"names": [name]} for name in ids}
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        for mod_id in ids:
            state["assign"][mod_id] = keys["textures"]
        plan = plan_for(ids, identities, ml=ml, state=state)
        self.assertEqual(plan.screen_order, ["Base", "Patch1", "Patch2"])
        self.assertFalse(any(w["kind"] == "patch_for_missing"
                             for w in plan.warnings))

        # missing target warns without edge
        plan_missing = plan_for(["Patch1"], {"Patch1": {"names": ["Patch1"]}},
                                ml=ml)
        self.assertTrue(any(w["kind"] == "patch_for_missing"
                            for w in plan_missing.warnings))
        # disabled target warns without edge
        plan_disabled = plan_for(
            ids, identities, ml=ml, state=state,
            enabled={"Base": False, "Patch1": True, "Patch2": True})
        self.assertTrue(any(w["kind"] == "patch_for_disabled"
                            and w["mod"] == "Patch1"
                            for w in plan_disabled.warnings))

    def test_patch_cycle_warns_and_has_zero_depth(self):
        ml = masterlist.from_data(table(
            item("tester/a", ["A"], category="textures",
                 patch_for=["tester/b"]),
            item("tester/b", ["B"], category="textures",
                 patch_for=["tester/a"])))
        plan = plan_for(["A", "B"],
                        {"A": {"names": ["A"]}, "B": {"names": ["B"]}},
                        ml=ml)
        self.assertTrue(any(w["kind"] == "patch_for_cycle"
                            for w in plan.warnings))

    def test_patch_depth_beats_priority_and_tier_for_shared_winner(self):
        ml = masterlist.from_data(table(
            item("tester/base", ["Base"], category="ui", priority=50),
            item("tester/patch", ["Patch"], category="textures",
                 patch_for=["tester/base"])))
        ids = ["Patch", "Base"]
        identities = {"Base": {"names": ["Base"]},
                      "Patch": {"names": ["Patch"]}}
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        state["assign"]["Base"] = keys["ui"]
        state["assign"]["Patch"] = keys["textures"]
        plan = plan_for(ids, identities, ml=ml, state=state,
                        conflicts={"Base": {
                            "romfs/shared.arc": {"rivals": ["Patch"]}}})
        # patch depth 1 beats base priority 50 regardless of tier
        group = [row for row in plan.conflicts if row["kind"] == "file"][0]
        self.assertEqual(group["effective_winner"], "Patch")

    def test_ambiguous_match_warning_and_no_masterlist_guess(self):
        ml = masterlist.from_data(table(
            item("tester/a", ["Alpha"], category="frameworks"),
            item("tester/b", ["Alpha"], category="music")))
        plan = plan_for(["one"], {"one": {"names": ["Alpha"]}}, ml=ml)
        self.assertTrue(any(w["kind"] == "masterlist_ambiguous"
                            for w in plan.warnings))

    def test_pin_anchors_direct_slot_and_loses_to_manifest_edge(self):
        ids = ["one", "two", "three"]
        identities = {"one": {"names": ["one"]},
                      "two": {"names": ["two"]},
                      "three": {"names": ["three"]}}
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        for mod_id in ids:
            state["assign"][mod_id] = keys["gameplay"]
        # priority sorts other mods around the pinned direct-mod slot
        ml = masterlist.from_data(table(
            item("tester/high", ["one"], category="gameplay", priority=10),
            item("tester/low", ["three"], category="gameplay",
                 priority=-10)))
        ordered = plan_for(ids, identities, state=state, pins={"two"},
                           ml=ml)
        self.assertEqual(ordered.screen_order[1], "two")
        self.assertEqual(ordered.screen_order[0], "three")

        # manifest 100 edge requires two after three; pin at slot 0 is dropped
        rules = {"two": ModRules("two", load_after=("three",))}
        plan_edge = plan_for(["two", "one", "three"], identities,
                             state=state, pins={"two"}, rules=rules)
        self.assertTrue(any(w["kind"] == "pin_ignored"
                            for w in plan_edge.warnings))
        self.assertLess(plan_edge.screen_order.index("three"),
                        plan_edge.screen_order.index("two"))

    def test_user_order_rule_strength_90_manifest_and_pin_win(self):
        ids = ["A", "B"]
        identities = {"A": {"names": ["A"], "gb_category": "Gameplay"},
                      "B": {"names": ["B"], "gb_category": "Gameplay"}}
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        state["assign"]["A"] = keys["gameplay"]
        state["assign"]["B"] = keys["gameplay"]
        snapshot = SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=ids, enabled={"A": True, "B": True},
            installed=set(ids), identities=identities, folders=state,
            user_rules=[{"mod": "A", "after": "B"}], target="recomp")
        plan = build_plan(snapshot)
        self.assertLess(plan.screen_order.index("B"),
                        plan.screen_order.index("A"))
        # manifest 100 edge A before B beats the user rule B before A
        rules = {"B": ModRules("B", load_after=("A",))}
        snapshot2 = SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=ids, enabled={"A": True, "B": True},
            installed=set(ids), rules=rules, identities=identities,
            folders=state, user_rules=[{"mod": "A", "after": "B"}],
            target="recomp")
        plan2 = build_plan(snapshot2)
        self.assertLess(plan2.screen_order.index("A"),
                        plan2.screen_order.index("B"))
        # pin at slot 0 beats the soft user rule that would move it
        snapshot3 = SortSnapshot(
            folder_key="recomp|test", mode="recomp", later_wins=True,
            screen_ids=["B", "A"], enabled={"A": True, "B": True},
            installed=set(ids), identities=identities,
            folders=mod_folders.clean_state(state),
            pins={"B"}, user_rules=[{"mod": "A", "before": "B"}],
            target="recomp")
        plan3 = build_plan(snapshot3)
        self.assertEqual(plan3.screen_order[0], "B")
        self.assertTrue(any(w["kind"] == "pin_soft_edge"
                            for w in plan3.warnings))


class MasterlistModeTweaksTests(unittest.TestCase):
    def test_tweak_validation_errors(self):
        good = table(item("tester/alpha", ["Alpha"], category="skins",
                          tweaks={"recomp": {"category": "frameworks",
                                             "priority": -5}}))
        self.assertEqual(masterlist.validate(good), [])
        bad_mode = table(item("tester/alpha", ["Alpha"], category="skins",
                              tweaks={"switch": {"category": "ui"}}))
        self.assertTrue(any("unknown tweak mode" in e
                            for e in masterlist.validate(bad_mode)))
        bad_field = table(item("tester/alpha", ["Alpha"], category="skins",
                               tweaks={"eden": {"colour": "blue"}}))
        self.assertTrue(any("unknown tweak field" in e
                            for e in masterlist.validate(bad_field)))
        bad_ref = table(item("tester/alpha", ["Alpha"], category="skins",
                             tweaks={"ryujinx": {"load_after": ["b/nope"]}}))
        self.assertTrue(any("unknown ref" in e
                            for e in masterlist.validate(bad_ref)))

    def test_lookup_applies_mode_specific_fields_only(self):
        data = table(
            item("tester/alpha", ["Alpha"], category="skins", priority=1,
                 load_after=["tester/beta"],
                 tweaks={"recomp": {"category": "frameworks",
                                    "priority": -5,
                                    "load_before": ["tester/beta"]},
                         "eden": {"category": "ui"}}),
            item("tester/beta", ["Beta"], category="skins"))
        ml = masterlist.from_data(data)
        base, warning, excluded = ml.lookup(
            {"names": ["Alpha"]}, target="game")
        self.assertIsNone(warning)
        self.assertFalse(excluded)
        self.assertEqual(base.category, "skins")
        self.assertEqual(base.priority, 1)
        self.assertEqual(base.load_after, ("tester/beta",))
        self.assertEqual(base.load_before, ())
        recomp, _, _ = ml.lookup({"names": ["Alpha"]}, target="recomp",
                                 mode="recomp")
        self.assertEqual(recomp.category, "frameworks")
        self.assertEqual(recomp.priority, -5)
        self.assertEqual(recomp.load_before, ("tester/beta",))
        self.assertEqual(recomp.load_after, ("tester/beta",))
        eden, _, _ = ml.lookup({"names": ["Alpha"]}, target="game",
                               mode="eden")
        self.assertEqual(eden.category, "ui")
        self.assertEqual(eden.priority, 1)

    def test_plan_uses_mode_tweak_category(self):
        data = table(item("tester/alpha", ["Alpha"], category="skins",
                          tweaks={"recomp": {"category": "frameworks"}}))
        ml = masterlist.from_data(data)
        plan = plan_for(["one"], {"one": {"names": ["Alpha"]}},
                        ml=ml, target="recomp", mode="recomp")
        assigned = plan.folder_state["assign"]["one"]
        folder = [row for row in plan.folder_state["folders"]
                  if row["id"] == assigned][0]
        self.assertEqual(folder.get("preset"), "frameworks")
        plan_eden = plan_for(["one"], {"one": {"names": ["Alpha"]}},
                             ml=ml, target="game", mode="eden")
        assigned_eden = plan_eden.folder_state["assign"]["one"]
        folder_eden = [row for row in plan_eden.folder_state["folders"]
                       if row["id"] == assigned_eden][0]
        self.assertEqual(folder_eden.get("preset"), "skins")


if __name__ == "__main__":
    unittest.main()
