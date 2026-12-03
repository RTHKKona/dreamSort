import os
import tempfile
import unittest

from dreamsort.helpers.layout import classify_layout, is_mode_mismatch


class LayoutTests(unittest.TestCase):
    def test_romfs_mod_is_not_mismatched_in_recomp_mode(self):
        with tempfile.TemporaryDirectory() as source:
            os.mkdir(os.path.join(source, "romfs"))

            layout = classify_layout(source)

        self.assertEqual(layout, "emulator")
        self.assertFalse(is_mode_mismatch("recomp", layout))
        self.assertFalse(is_mode_mismatch("ryujinx", layout))

    def test_recomp_only_mod_is_mismatched_in_emulator_mode(self):
        with tempfile.TemporaryDirectory() as source:
            os.mkdir(os.path.join(source, "scenes"))

            layout = classify_layout(source)

        self.assertEqual(layout, "recomp")
        self.assertTrue(is_mode_mismatch("eden", layout))
        self.assertFalse(is_mode_mismatch("recomp", layout))
