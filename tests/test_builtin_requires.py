import unittest

from dreamsort.rules.store import is_builtin


class BuiltinRequiresTests(unittest.TestCase):
    def test_forge_is_builtin_only_in_recomp(self):
        self.assertTrue(is_builtin("fexty12573/forge", "recomp"))
        self.assertTrue(is_builtin("Forge", "recomp"))
        self.assertFalse(is_builtin("fexty12573/forge", "ryujinx"))
        self.assertFalse(is_builtin("fexty12573/forge", None))
        self.assertFalse(is_builtin("katt404/katlib", "recomp"))


if __name__ == "__main__":
    unittest.main()
