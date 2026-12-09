# The Partial Arc Support plugin ships under rokk's published id, while
# trimmed mods and older manifests may still name the other two ids. Its
# released manifest.json is missing one comma, which the reader repairs.

import dataclasses
import json
import os
import tempfile
import unittest

from dreamsort.rules.manifest import parse_manifest_text
from dreamsort.rules.model import ModRules
from dreamsort.rules.resolver import validate
from dreamsort.rules.store import (
    PARTIAL_ARC_FAMILY, PARTIAL_ARC_SUPPORT, link_partial_arc_ids,
    with_partial_arc,
)
from dreamsort.ui.main_window import DreamSortView

PLUGIN = "morerokk/partial-arc-support"
TRIMMED = "hdproject/main"
FORGE = "Forge-v2.0.0"

MANIFEST = """{
  "manifest_version": 3,
  "id": "morerokk/partial-arc-support",
  "version": "1.0.0",
  "name": "Partial Arc Support",
  "authors": ["morerokk"],
  "description": "Allows emulators to load partial/trimmed .arc files as made by ArcBarber.",
  "gamebananalink": "https://gamebanana.com/mods/752016",
  "requires": {
    "fexty12573/forge": { "version": ">=2.0.0", "targets": ["game"] }
  },
  "conflicts": {},
  "load": {
    "after": ["fexty12573/forge"],
    "before": []
  }
}
"""

# as released: the comma after "conflicts" is missing
RELEASED_MANIFEST = MANIFEST.replace('  "conflicts": {},\n',
                                     '  "conflicts": {}\n')
assert RELEASED_MANIFEST != MANIFEST

TRIMMED_MANIFEST = {
    "manifest_version": 3,
    "id": TRIMMED,
    "version": "1.0.0",
    "name": "HD Project (Trimmed)",
}

# what the shipped 5-file upload declares: the pre-rename id, object form
UPLOADED_HD_MANIFEST = {
    "manifest_version": 3,
    "id": "handburger/hd-project-main-trimmed",
    "version": "1.2",
    "name": "HD Project (Trimmed) - Main",
    "requires": {
        "fexty12573/forge": {"version": ">=1.5.1", "targets": ["game"]},
        "morerokk/partial-archives": {"version": "*", "targets": ["game"]},
    },
}


class PartialArcManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest, self.warnings = parse_manifest_text(
            MANIFEST, "manifest.json")

    def test_published_manifest_is_clean(self):
        self.assertEqual(self.warnings, [])
        self.assertIsNotNone(self.manifest)
        self.assertEqual(self.manifest["id"], PLUGIN)
        self.assertEqual(self.manifest["page_url"],
                         "https://gamebanana.com/mods/752016")
        self.assertEqual(self.manifest["requires"]["fexty12573/forge"],
                         {"version": ">=2.0.0", "targets": ["game"]})
        self.assertEqual(self.manifest["load_after"],
                         ("fexty12573/forge",))


class PartialArcAliasTests(unittest.TestCase):
    @staticmethod
    def _aliases(installed_id):
        return link_partial_arc_ids({installed_id: installed_id})

    def test_one_install_answers_to_every_id(self):
        # the requirement spelling never matters to the resolver
        for requirement in PARTIAL_ARC_FAMILY:
            aliases = self._aliases(PLUGIN)
            for ident in PARTIAL_ARC_FAMILY:
                self.assertEqual(aliases[ident], PLUGIN, ident)
            rules = {
                PLUGIN: ModRules(mod_id=PLUGIN, version="1.0.0"),
                TRIMMED: ModRules(mod_id=TRIMMED,
                                  requires={requirement: "*"}),
            }
            self.assertEqual(
                validate({PLUGIN, TRIMMED}, {PLUGIN, TRIMMED}, rules, aliases),
                [], requirement)

    def test_legacy_install_satisfies_published_requirement(self):
        aliases = self._aliases("arcbarber/partial-arc-support")
        rules = {
            "arcbarber/partial-arc-support": ModRules(
                mod_id="arcbarber/partial-arc-support", version="1.0.0"),
            TRIMMED: ModRules(mod_id=TRIMMED,
                              requires={PARTIAL_ARC_SUPPORT: "*"}),
        }
        self.assertEqual(
            validate({"arcbarber/partial-arc-support", TRIMMED},
                     {"arcbarber/partial-arc-support", TRIMMED}, rules, aliases),
            [])

    def test_trimmed_mod_gets_published_id(self):
        rules = with_partial_arc(ModRules(mod_id=TRIMMED))
        self.assertEqual(rules.requires, {PARTIAL_ARC_SUPPORT: "*"})

    def test_renamed_install_without_a_manifest_links_by_name(self):
        folder = "03_Partial Arc Support (EMULATORS) - Partial Archives"
        aliases = link_partial_arc_ids({folder: folder})
        for ident in PARTIAL_ARC_FAMILY:
            self.assertEqual(aliases[ident], folder, ident)

    def test_ordinary_names_are_left_alone(self):
        aliases = {TRIMMED: TRIMMED}
        self.assertEqual(link_partial_arc_ids(dict(aliases)), aliases)


class _SnapshotView:
    # the slice of DreamSortView that _rules_snapshot/_rule_violations touch
    mode = "ryujinx"
    rules_overrides = {}

    def __init__(self, folders, enabled):
        self.folders = folders
        self.enabled = set(enabled)
        self._manifest_cache = {}
        self._rules_cache = {}

    def _order_ids(self):
        return list(self.folders)

    def _mod_folder(self, mod_id):
        return self.folders.get(mod_id)

    def _is_mod_enabled(self, mod_id):
        return mod_id in self.enabled

    def _forge_plugin_identities(self):
        return []

    def _load_mod_rules(self, mod_id):
        return DreamSortView._load_mod_rules(self, mod_id)

    def _load_manifest_raw(self, mod_id):
        return DreamSortView._load_manifest_raw(self, mod_id)

    def _match_identity(self, ref, folders):
        return DreamSortView._match_identity(self, ref, folders)

    def _rules_snapshot(self):
        return DreamSortView._rules_snapshot(self)


class PartialArcSnapshotTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = self._tmp.name
        self.plugin = "Partial Arc Support"
        self.folders = {
            FORGE: os.path.join(root, FORGE),
            self.plugin: os.path.join(root, self.plugin),
            "HD Project": os.path.join(root, "HD Project"),
        }
        _write(os.path.join(self.folders[FORGE], "exefs", "subsdk9"))
        _write(os.path.join(self.folders[FORGE], "romfs", "nativeNX",
                            "forge", ".keep"))
        self._release(RELEASED_MANIFEST)
        _write(os.path.join(self.folders["HD Project"], "manifest.json"),
               json.dumps(TRIMMED_MANIFEST))
        _write(os.path.join(self.folders["HD Project"], "romfs", "ui", "cmn",
                            "layout.arc"))
        _write(os.path.join(self.folders["HD Project"], ".dreamsort.json"),
               json.dumps({"trimmed": True}))

    def tearDown(self):
        self._tmp.cleanup()

    def _release(self, manifest):
        folder = self.folders[self.plugin]
        _write(os.path.join(folder, "manifest.json"), manifest)

    def test_released_plugin_satisfies_a_trimmed_mod(self):
        view = _SnapshotView(self.folders, self.folders)
        self.assertEqual(DreamSortView._rule_violations(view), [])

    def _use_uploaded_manifest(self):
        # the 5 uploaded files keep the old id; re-uploading is off the table
        _write(os.path.join(self.folders["HD Project"], "manifest.json"),
               json.dumps(UPLOADED_HD_MANIFEST))

    def test_uploaded_manifest_with_the_old_id_passes_every_mode(self):
        self._use_uploaded_manifest()
        for mode in ("ryujinx", "eden", "recomp"):
            view = _SnapshotView(self.folders, self.folders)
            view.mode = mode
            self.assertEqual(DreamSortView._rule_violations(view), [], mode)

    def test_renamed_plugin_without_a_manifest_still_satisfies_it(self):
        self._use_uploaded_manifest()
        renamed = "03_Partial Arc Support (EMULATORS) - Partial Archives"
        plugin_path = self.folders[self.plugin]
        os.remove(os.path.join(plugin_path, "manifest.json"))
        new_path = os.path.join(os.path.dirname(plugin_path), renamed)
        os.rename(plugin_path, new_path)
        folders = {renamed if key == self.plugin else key: path
                   for key, path in self.folders.items()}
        folders[renamed] = new_path
        view = _SnapshotView(folders, folders)
        self.assertEqual(DreamSortView._rule_violations(view), [])

    def test_requirement_newer_than_the_manifest_is_an_error(self):
        view = _SnapshotView(self.folders, self.folders)
        installed, enabled, rules, aliases, _folders = view._rules_snapshot()
        rules[TRIMMED] = dataclasses.replace(
            rules[TRIMMED], requires={PARTIAL_ARC_SUPPORT: ">=1.1"})
        found = validate(installed, enabled, rules, aliases)
        self.assertEqual([(v.kind, v.severity) for v in found],
                         [("VERSION_MISMATCH", "error")])

    def test_unknown_manifest_version_only_warns(self):
        self._release(MANIFEST.replace('  "version": "1.0.0",\n', ""))
        view = _SnapshotView(self.folders, self.folders)
        installed, enabled, rules, aliases, _folders = view._rules_snapshot()
        rules[TRIMMED] = dataclasses.replace(
            rules[TRIMMED], requires={PARTIAL_ARC_SUPPORT: ">=1.1"})
        found = validate(installed, enabled, rules, aliases)
        self.assertEqual([(v.kind, v.severity) for v in found],
                         [("VERSION_MISMATCH", "warning")])

    def test_a_readable_manifest_still_wins(self):
        self._release(MANIFEST)
        view = _SnapshotView(self.folders, self.folders)
        rules = view._load_mod_rules(self.plugin)
        self.assertEqual(rules.mod_id, PLUGIN)
        self.assertEqual(rules.version, "1.0.0")
        self.assertEqual(rules.requires, {"fexty12573/forge": ">=2.0.0"})

    def test_disabled_plugin_is_a_warning_not_an_error(self):
        view = _SnapshotView(
            self.folders, set(self.folders) - {self.plugin})
        violations = DreamSortView._rule_violations(view)
        self.assertEqual([(v.kind, v.severity) for v in violations
                          if v.mod == TRIMMED],
                         [("REQUIRED_DISABLED", "warning")])

    def test_missing_plugin_blocks_the_trimmed_mod(self):
        folders = {key: path for key, path in self.folders.items()
                   if key != self.plugin}
        view = _SnapshotView(folders, folders)
        violations = DreamSortView._rule_violations(view)
        self.assertEqual([(v.kind, v.severity, v.mod) for v in violations],
                         [("MISSING_REQUIRED", "error", TRIMMED)])


def _write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


if __name__ == "__main__":
    unittest.main()
