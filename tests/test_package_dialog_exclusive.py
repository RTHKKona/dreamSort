import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from dreamsort.ui.gamebanana_catalog import GameBananaPackageDialog


def _groups():
    return [
        {"name": "01 - Endemic Life Standard", "install_kind": "mod",
         "default_enabled": False},
        {"name": "02 - Endemic Life Easy", "install_kind": "mod",
         "default_enabled": False},
        {"name": "03 - Endemic Life Very Easy", "install_kind": "mod",
         "default_enabled": False},
        {"name": "04 - Endemic Life Scaredycat", "install_kind": "mod",
         "default_enabled": False},
    ]


class PackageDialogExclusiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_tick_greys_the_other_flavours(self):
        dialog = GameBananaPackageDialog(
            {}, _groups(), None, single_selection=True, prompt="which one?")
        checks = dialog.group_checks
        self.assertTrue(all(check.isEnabled() for check in checks))

        checks[0].setChecked(True)
        self.assertTrue(checks[0].isEnabled())
        self.assertFalse(any(check.isEnabled() for check in checks[1:]))

        # clearing the choice makes every flavour selectable again
        checks[0].setChecked(False)
        self.assertTrue(all(check.isEnabled() for check in checks))

        checks[3].setChecked(True)
        self.assertFalse(any(check.isEnabled() for check in checks[:3]))
        dialog.deleteLater()

    def test_multi_select_keeps_every_box_live(self):
        dialog = GameBananaPackageDialog(
            {}, _groups(), None, single_selection=False)
        dialog.group_checks[0].setChecked(True)
        self.assertTrue(all(check.isEnabled()
                            for check in dialog.group_checks))
        dialog.deleteLater()

    def test_preselected_flavour_greys_the_rest(self):
        groups = _groups()
        groups[1]["default_enabled"] = True
        dialog = GameBananaPackageDialog(
            {}, groups, None, single_selection=True)
        self.assertFalse(dialog.group_checks[0].isEnabled())
        self.assertTrue(dialog.group_checks[1].isEnabled())
        dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()
