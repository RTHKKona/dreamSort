# auto-sort engine unit tests (pure python)

import unittest

from dreamsort import mod_folders, mod_presets
from dreamsort.rules.model import ModRules
from dreamsort.sorter import build_plan, SortSnapshot


def snap(ids, enabled=None, rules=None, folders=None, conflicts=None,
         identities=None, later_wins=True, mode="recomp", pins=None,
         aliases=None):
    if enabled is None:
        enabled = {mod_id: True for mod_id in ids}
    return SortSnapshot(
        folder_key="recomp|test", mode=mode, later_wins=later_wins,
        screen_ids=list(ids), enabled=enabled, installed=set(ids),
        rules=rules or {}, aliases=aliases or {},
        identities=identities or {}, conflicts=conflicts or {},
        folders=folders if folders is not None else mod_folders.new_state(),
        pins=set(pins or ()), target="recomp")


class FolderLayerTests(unittest.TestCase):
    def test_empty_plan_on_clean_list(self):
        state = mod_folders.new_state()
        mod_presets.ensure_preset(state)
        plan = build_plan(snap(["A", "B"], folders=state))
        self.assertEqual(plan.screen_order, ["A", "B"])
        self.assertTrue(plan.is_empty(), plan.warnings + plan.folders)
        second = build_plan(snap(plan.screen_order, folders=plan.folder_state))
        self.assertEqual(second.screen_order, ["A", "B"])
        self.assertTrue(second.is_empty())

    def test_autoslots_loose_mods_and_is_idempotent(self):
        identities = {
            "KatLib": {"gb_mod_id": "732712"},
            "Skin": {"gb_category": "Skins"},
            "Mystery": {},
        }
        snapshot = snap(["Mystery", "Skin", "KatLib"], identities=identities)
        plan = build_plan(snapshot)
        state = plan.folder_state
        self.assertEqual(state["assign"]["KatLib"],
                         next(f["id"] for f in state["folders"]
                              if f.get("preset") == "frameworks"))
        self.assertEqual(state["assign"]["Skin"],
                         next(f["id"] for f in state["folders"]
                              if f.get("preset") == "skins"))
        self.assertNotIn("Mystery", state["assign"])
        self.assertEqual(plan.screen_order[-1], "Mystery")
        again = build_plan(snap(plan.screen_order, folders=state,
                                identities=identities))
        self.assertTrue(again.is_empty(), again.warnings + again.folders)

    def test_moves_unclassified_to_end_when_presets_are_filled(self):
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        state["assign"]["Skin"] = keys["skins"]
        identities = {"Skin": {"gb_category": "Skins"}, "Mystery": {}}
        plan = build_plan(snap(["Mystery", "Skin"], folders=state,
                               identities=identities))
        self.assertFalse(plan.is_empty())
        self.assertEqual(plan.screen_order, ["Skin", "Mystery"])
        again = build_plan(snap(plan.screen_order, folders=plan.folder_state,
                                identities=identities))
        self.assertTrue(again.is_empty(), again.warnings + again.folders)

    def test_autoslots_disabled_loose_mod(self):
        identities = {"Skin": {"gb_category": "Skins"}}
        snapshot = snap(["A", "Skin"], enabled={"A": True, "Skin": False},
                        identities=identities)
        plan = build_plan(snapshot)
        self.assertIn("Skin", plan.folder_state["assign"])

    def test_blocked_category_never_slotted(self):
        identities = {"XX": {"gb_category": "MHXX-Recomp"}}
        snapshot = snap(["A", "XX"], identities=identities)
        plan = build_plan(snapshot)
        self.assertNotIn("XX", plan.folder_state["assign"])
        self.assertTrue(any(row["kind"] == "blocked_category"
                            for row in plan.warnings))
        self.assertEqual(plan.screen_order, ["A", "XX"])

    def test_manifest_load_after_reorders_preset_blocks(self):
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        state["assign"]["Skin"] = keys["skins"]
        state["assign"]["KatLib"] = keys["frameworks"]
        rules = {"a/skin": ModRules("a/skin"),
                 "b/katlib": ModRules("b/katlib",
                                      load_after=("a/skin",))}
        snapshot = snap(
            ["KatLib", "Skin"], rules=rules,
            aliases={"Skin": "a/skin", "KatLib": "b/katlib"},
            identities={"Skin": {"gb_category": "Skins"},
                        "KatLib": {"gb_mod_id": "732712"}},
            folders=state)
        plan = build_plan(snapshot)
        self.assertLess(plan.screen_order.index("Skin"),
                        plan.screen_order.index("KatLib"))
        self.assertTrue(any(row["kind"] == "block_order"
                            for row in plan.folder_exceptions))

    def test_ryujinx_mirrors_screen_order(self):
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        state["assign"]["Skin"] = keys["skins"]
        state["assign"]["KatLib"] = keys["frameworks"]
        identities = {"Skin": {"gb_category": "Skins"},
                      "KatLib": {"gb_mod_id": "732712"}}
        snapshot = snap(["Skin", "KatLib"], identities=identities,
                        folders=state, later_wins=False, mode="ryujinx")
        plan = build_plan(snapshot)
        self.assertEqual(plan.screen_order, ["Skin", "KatLib"])
        self.assertTrue(plan.is_empty())


class ConflictDependencyTests(unittest.TestCase):
    def test_declared_conflict_recommends_dependent_mod(self):
        rules = {
            "a/one": ModRules("a/one"),
            "b/two": ModRules("b/two"),
            "c/dep": ModRules("c/dep", requires={"a/one": ""}),
        }
        snapshot = snap(
            ["one", "two", "dep"], rules=rules,
            aliases={"one": "a/one", "two": "b/two", "dep": "c/dep"},
            identities={})
        snapshot.rules["a/one"] = ModRules("a/one", conflicts={"b/two": ""})
        plan = build_plan(snapshot)
        row = next(r for r in plan.conflicts if r["kind"] == "exclusive")
        self.assertEqual(row["mods"], ["one", "two"])
        self.assertEqual(row["active"], ["one"])
        self.assertFalse(plan.enabled["two"])

    def test_invalid_keep_selection_blocks_apply(self):
        rules = {"a/one": ModRules("a/one", conflicts={"b/two": ""}),
                 "b/two": ModRules("b/two")}
        snapshot = snap(["one", "two"], rules=rules,
                        aliases={"one": "a/one", "two": "b/two"})
        plan = build_plan(snapshot, {"keep": {"one|two": ["one", "two"]}})
        self.assertTrue(plan.selection_errors)
        self.assertTrue(plan.blocking_errors)

    def test_requirement_enable_proposal_and_choice(self):
        rules = {
            "a/dep": ModRules("a/dep", requires={"b/lib": ">=1.0.0"}),
            "b/lib": ModRules("b/lib", version="2.0.0"),
        }
        snapshot = snap(["dep", "lib"], enabled={"dep": True, "lib": False},
                        rules=rules,
                        aliases={"dep": "a/dep", "lib": "b/lib"})
        plan = build_plan(snapshot)
        row = next(r for r in plan.dependencies if r["action"] == "enable")
        self.assertEqual(row["target"], "lib")
        self.assertTrue(plan.enabled["lib"])
        plan2 = build_plan(snapshot, {"enable": {"lib": False}})
        self.assertFalse(plan2.enabled["lib"])
        self.assertFalse(next(r for r in plan2.dependencies
                              if r["action"] == "enable")["accepted"])

    def test_requirement_missing_warns(self):
        rules = {"a/dep": ModRules("a/dep", requires={"b/none": ""})}
        snapshot = snap(["dep"], rules=rules, aliases={"dep": "a/dep"})
        plan = build_plan(snapshot)
        self.assertTrue(any(r["action"] == "missing"
                            for r in plan.dependencies))

    def test_shared_file_winner_later_p_tier(self):
        state = mod_folders.new_state()
        keys = mod_presets.ensure_preset(state)
        state["assign"]["Tex"] = keys["textures"]
        state["assign"]["UI"] = keys["ui"]
        conflicts = {"Tex": {"romfs/a.arc": {"rivals": ["UI"]}}}
        snapshot = snap(["Tex", "UI"], folders=state, conflicts=conflicts,
                        identities={"Tex": {"gb_category": "Textures"},
                                    "UI": {"gb_category": "UI"}})
        plan = build_plan(snapshot)
        # UI tier 1 must move before Textures tier 8 so Textures wins later
        self.assertLess(plan.screen_order.index("UI"),
                        plan.screen_order.index("Tex"))
        self.assertTrue(any(r["kind"] == "file" for r in plan.conflicts))


class RuleGateTests(unittest.TestCase):
    def test_rule_gate_matches_validator(self):
        rules = {
            "b/first": ModRules("b/first"),
            "a/second": ModRules("a/second", load_after=("b/first",)),
        }
        snapshot = snap(["second", "first"], rules=rules,
                        aliases={"second": "a/second", "first": "b/first"})
        plan = build_plan(snapshot)
        self.assertEqual(plan.screen_order, ["first", "second"])
        self.assertEqual(plan.rule_gate, [])


if __name__ == "__main__":
    unittest.main()
