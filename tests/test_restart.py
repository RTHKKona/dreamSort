# restart prompt for startup-only settings (language)

import os
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

from dreamsort import main as app_main
from dreamsort import restart
from dreamsort.ui import dialogs
from dreamsort.ui import main_window as mw


class RestartCommandTests(unittest.TestCase):
    def test_frozen_command_drops_one_shot_args(self):
        argv = ["dreamSort.exe", "--lang", "ja", "--lang=ko",
                "drmsrt:gamebanana.com/mods/1", "--dev"]
        with patch.object(restart.sys, "frozen", True, create=True):
            command = restart.restart_command(argv)
        self.assertEqual(command, [
            sys.executable, "--relaunch", str(os.getpid()), "--dev"])

    def test_source_command_keeps_the_script_first(self):
        folder = tempfile.mkdtemp()
        script = os.path.join(folder, "dreamSort.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write("# stub\n")
        with patch.object(restart.sys, "frozen", False, create=True):
            command = restart.restart_command(
                [script, "--lang=pt-BR", "gamebanana.com/mods/9", "--dev"])
            missing = restart.restart_command([os.path.join(folder, "gone.py")])
        self.assertEqual(command, [
            sys.executable, os.path.abspath(script), "--relaunch",
            str(os.getpid()), "--dev"])
        self.assertEqual(missing, [])

    def test_relaunch_spawns_detached_and_reports_failures(self):
        with patch.object(restart, "restart_command",
                          return_value=["prog", "a"]), \
                patch.object(restart.subprocess, "Popen") as popen:
            self.assertTrue(restart.relaunch())
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["prog", "a"])
        self.assertTrue(kwargs["close_fds"])
        with patch.object(restart, "restart_command", return_value=[]):
            self.assertFalse(restart.relaunch())
        with patch.object(restart, "restart_command", return_value=["prog"]), \
                patch.object(restart.subprocess, "Popen",
                             side_effect=OSError("no")):
            self.assertFalse(restart.relaunch())

    def test_main_takes_the_relaunch_pid_out_of_argv(self):
        pid, kept = app_main._take_relaunch_arg(
            ["dreamSort.py", "--relaunch", "4321", "--dev"])
        self.assertEqual(pid, "4321")
        self.assertEqual(kept, ["dreamSort.py", "--dev"])
        pid, kept = app_main._take_relaunch_arg(["dreamSort.py", "--dev"])
        self.assertEqual(pid, "")
        self.assertEqual(kept, ["dreamSort.py", "--dev"])
        # --lang still gets stripped by its own parser afterwards
        _pid, rest = app_main._take_relaunch_arg(
            ["dreamSort.py", "--relaunch", "5", "--lang", "ja"])
        override, rest = app_main._take_lang_arg(rest)
        self.assertEqual((override, rest), ("ja", ["dreamSort.py"]))

    def test_wait_for_exit_polls_until_the_old_pid_is_gone(self):
        states = iter([True, True, False])
        calls = []

        def alive(pid):
            calls.append(pid)
            return next(states)

        with patch.object(app_main, "_pid_alive", side_effect=alive), \
                patch.object(app_main.time, "sleep") as sleep:
            app_main._wait_for_exit(1234, timeout=5.0)
        self.assertEqual(calls, [1234, 1234, 1234])
        self.assertEqual(sleep.call_count, 2)
        with patch.object(app_main, "_pid_alive", return_value=True), \
                patch.object(app_main.time, "sleep"):
            app_main._wait_for_exit(1234, timeout=0.0)


class RestartDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _answer_with(self, wanted_text):
        seen = {}

        def click():
            for widget in QApplication.topLevelWidgets():
                if not isinstance(widget, QDialog) or not widget.isVisible():
                    continue
                buttons = {button.text(): button
                           for button in widget.findChildren(QPushButton)}
                seen["labels"] = set(buttons)
                seen["primary"] = [button.text()
                                   for button in buttons.values()
                                   if button.objectName() == "primaryBtn"]
                seen["title"] = widget.windowTitle()
                if wanted_text in buttons:
                    buttons[wanted_text].click()

        QTimer.singleShot(20, click)
        return seen

    def test_restart_button_accepts_and_is_primary(self):
        seen = self._answer_with("Restart now")
        answer = dialogs.ask_restart(
            None, "Language",
            "Language set to Deutsch. Restart dreamSort to apply it.",
            "Restart now", "Later")
        self.assertTrue(answer)
        self.assertEqual(seen["labels"], {"Restart now", "Later"})
        self.assertEqual(seen["primary"], ["Restart now"])
        self.assertEqual(seen["title"], "Language")

    def test_later_button_declines(self):
        seen = self._answer_with("Later")
        answer = dialogs.ask_restart(
            None, "Language", "Language set to Deutsch.", "Restart now",
            "Later")
        self.assertFalse(answer)
        self.assertEqual(seen["labels"], {"Restart now", "Later"})

    def test_change_language_prompts_and_quits_only_after_relaunch(self):
        window = mw.MainWindow.__new__(mw.MainWindow)
        window.view = SimpleNamespace(save_config=Mock())
        calls = {"answer": True}

        def ask_restart(parent, title, text, restart_label="", later_label=""):
            calls["ask"] = (title, text, restart_label, later_label)
            return calls["answer"]

        fake_i18n = Mock()
        fake_i18n.normalize_locale.side_effect = lambda code: code
        fake_i18n.resolve_preference.side_effect = lambda code: code
        fake_i18n.language_name.side_effect = lambda code: "Name-" + code
        fake_i18n.t.side_effect = lambda key, **kw: "[%s]" % key
        with patch.object(mw, "language_preference", return_value="en"), \
                patch.object(mw, "set_language_preference") as setter, \
                patch.object(mw, "i18n", fake_i18n), \
                patch.object(mw.dialogs, "ask_restart",
                             side_effect=ask_restart), \
                patch.object(mw.dialogs, "info") as info, \
                patch.object(mw, "relaunch", return_value=True) as relaunch, \
                patch.object(mw, "QApplication") as qapp:
            mw.MainWindow._change_language(window, "de")
            setter.assert_called_once_with("de")
            self.assertEqual(calls["ask"], (
                "[dialog.language.title]",
                "[dialog.language.restart]",
                "[dialog.language.restart_now]",
                "[dialog.language.later]"))
            window.view.save_config.assert_called_once()
            relaunch.assert_called_once()
            qapp.quit.assert_called_once()
            info.assert_not_called()

            # Later: the preference stays saved, nothing restarts
            qapp.quit.reset_mock()
            relaunch.reset_mock()
            window.view.save_config.reset_mock()
            calls["answer"] = False
            mw.MainWindow._change_language(window, "fr")
            setter.assert_called_with("fr")
            relaunch.assert_not_called()
            qapp.quit.assert_not_called()

            # same language again: no prompt
            fake_i18n.normalize_locale.side_effect = None
            fake_i18n.normalize_locale.return_value = "en"
            calls["ask"] = None
            mw.MainWindow._change_language(window, "en")
            self.assertIsNone(calls["ask"])

            # spawn failure: tell the user to restart by hand
            fake_i18n.normalize_locale.side_effect = lambda code: code
            calls["answer"] = True
            relaunch.reset_mock()
            relaunch.return_value = False
            qapp.quit.reset_mock()
            mw.MainWindow._change_language(window, "ja")
            relaunch.assert_called_once()
            info.assert_called_once()
            qapp.quit.assert_not_called()


class LocaleRestartKeyTests(unittest.TestCase):
    def test_every_catalog_has_the_restart_labels(self):
        from dreamsort import i18n
        for info in i18n.SUPPORTED_LOCALES:
            code = info.code
            strings = i18n.catalog_strings(code)
            self.assertTrue(str(strings.get(
                "dialog.language.restart_now") or "").strip(), code)
            self.assertTrue(str(strings.get(
                "dialog.language.later") or "").strip(), code)


if __name__ == "__main__":
    unittest.main()