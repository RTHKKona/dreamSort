import os
import tempfile
import unittest

from dreamsort.rules import sniffer, store
from dreamsort.rules.forge import rules_for_folder
from dreamsort.rules.resolver import validate

FORGE_ONLY = {
    "id": "test/mod",
    "requires": {"fexty12573/forge": ">=2.0.0"},
}


def forge_install(root):
    # manifest-less loader, version only in the folder name
    folder = os.path.join(root, "01_forge-v2.0.0")
    os.makedirs(os.path.join(folder, "exefs"))
    os.makedirs(os.path.join(folder, "romfs", "nativeNX", "forge"))
    with open(os.path.join(folder, "exefs", "subsdk9"), "wb"):
        pass
    return folder


class ForgeSnifferTests(unittest.TestCase):
    def test_every_spelling_is_forge(self):
        for ref in ("fexty12573/forge", "Forge", "FORGE.NRO", "forge"):
            self.assertTrue(sniffer.is_forge(ref), ref)
        self.assertFalse(sniffer.is_forge("katt404/katlib"))
        self.assertEqual(sniffer.canonical("forge.nro"), sniffer.FORGE_ID)

    def test_expectation_follows_the_content_family(self):
        self.assertEqual(sniffer.expectation("recomp"), sniffer.PROVIDED)
        self.assertEqual(sniffer.expectation("game"), sniffer.REQUIRED)
        self.assertEqual(sniffer.expectation(None), sniffer.UNKNOWN)

    def test_recomp_drops_forge_from_requires_and_conflicts(self):
        rules = store.rules_from_manifest(
            {"id": "test/mod",
             "requires": {"fexty12573/forge": ">=2.0.0", "katt404/katlib": "*"},
             "conflicts": {"forge": "*"}}, "recomp")
        self.assertEqual(set(rules.requires), {"katt404/katlib"})
        self.assertEqual(rules.conflicts, {})

    def test_game_keeps_forge_as_a_requirement(self):
        rules = store.rules_from_manifest(FORGE_ONLY, "ryujinx")
        self.assertEqual(rules.requires.get("fexty12573/forge"), ">=2.0.0")

    def test_unknown_mode_fails_closed(self):
        rules = store.rules_from_manifest(FORGE_ONLY, None)
        self.assertIn("fexty12573/forge", rules.requires)

    def test_audit_explains_both_sides(self):
        provided = sniffer.audit(FORGE_ONLY["requires"], "recomp")
        self.assertEqual([f["kind"] for f in provided], [sniffer.PROVIDED])
        self.assertIn("built into the Recomp", provided[0]["message"])
        required = sniffer.audit(FORGE_ONLY["requires"], "game")
        self.assertEqual([f["kind"] for f in required], [sniffer.REQUIRED])

    def test_recomp_manifest_needs_no_forge_install(self):
        rules = {"test/mod": store.rules_from_manifest(FORGE_ONLY, "recomp")}
        self.assertEqual(validate({"test/mod"}, {"test/mod"}, rules), [])

    def test_manifest_less_forge_satisfies_a_game_manifest(self):
        with tempfile.TemporaryDirectory() as root:
            forge = rules_for_folder(forge_install(root))
            mod = store.rules_from_manifest(FORGE_ONLY, "ryujinx")
            rules = {"fexty12573/forge": forge, "test/mod": mod}
            nodes = set(rules)
            self.assertEqual(validate(nodes, nodes, rules), [])


if __name__ == "__main__":
    unittest.main()
