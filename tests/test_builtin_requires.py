import unittest

from dreamsort.rules.store import is_builtin, rules_from_manifest

MANIFEST = {
    "id": "nikanel/monster-crown-indicator",
    "requires": {"fexty12573/forge": ">=2.0.0", "katt404/katlib": ">=1.0"},
}


class BuiltinRequiresTests(unittest.TestCase):
    def test_forge_is_builtin_only_in_recomp(self):
        self.assertTrue(is_builtin("fexty12573/forge", "recomp"))
        self.assertTrue(is_builtin("Forge", "recomp"))
        self.assertFalse(is_builtin("fexty12573/forge", "ryujinx"))
        self.assertFalse(is_builtin("fexty12573/forge", None))
        self.assertFalse(is_builtin("katt404/katlib", "recomp"))

    def test_recomp_drops_forge_and_keeps_other_requirements(self):
        rules = rules_from_manifest(MANIFEST, "recomp")
        self.assertEqual(set(rules.requires), {"katt404/katlib"})

    def test_other_modes_keep_forge(self):
        rules = rules_from_manifest(MANIFEST, "ryujinx")
        self.assertIn("fexty12573/forge", rules.requires)


if __name__ == "__main__":
    unittest.main()
