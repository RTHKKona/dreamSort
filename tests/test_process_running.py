# process detection should name the emulator, not a path that mentions it

import os
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dreamsort.helpers.files import is_process_running  # noqa: E402


class ProcessRunningTests(unittest.TestCase):
    def test_non_windows_matches_the_process_name_exactly(self):
        # an editor whose command line only contains the recomp folder
        # must not count. pgrep -f does that. -x matches the process name.
        with patch("dreamsort.helpers.files.platform.system", return_value="Linux"), \
                patch("dreamsort.helpers.files.subprocess.check_output",
                      return_value=b"4242\n") as run:
            self.assertTrue(is_process_running("mhgurecomp"))
        command = run.call_args.args[0]
        self.assertEqual(command, ["pgrep", "-x", "mhgurecomp"])

    def test_exe_name_is_a_literal_pattern(self):
        with patch("dreamsort.helpers.files.platform.system", return_value="Linux"), \
                patch("dreamsort.helpers.files.subprocess.check_output",
                      return_value=b"7\n") as run:
            self.assertTrue(is_process_running("mhgurecomp.exe"))
        command = run.call_args.args[0]
        self.assertEqual(command[0], "pgrep")
        self.assertNotIn("-f", command)
        self.assertIn("-x", command)
        self.assertIn(r"mhgurecomp\.exe", command)

    def test_no_match_and_missing_pgrep_are_not_running(self):
        missing = subprocess.CalledProcessError(1, ["pgrep"])
        with patch("dreamsort.helpers.files.platform.system", return_value="Linux"):
            with patch("dreamsort.helpers.files.subprocess.check_output",
                       side_effect=missing):
                self.assertFalse(is_process_running("mhgurecomp"))
            with patch("dreamsort.helpers.files.subprocess.check_output",
                       side_effect=FileNotFoundError):
                self.assertFalse(is_process_running("mhgurecomp"))

    def test_blank_pgrep_output_is_not_running(self):
        with patch("dreamsort.helpers.files.platform.system", return_value="Darwin"), \
                patch("dreamsort.helpers.files.subprocess.check_output",
                      return_value=b"\n"):
            self.assertFalse(is_process_running("eden"))


if __name__ == "__main__":
    unittest.main()
