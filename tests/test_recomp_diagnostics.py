# recomp log rules, monitor, watcher, and overlay tests

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton

from dreamsort import i18n
from dreamsort.analyzers import recomp_log
from dreamsort.analyzers.recomp_monitor import (
    RecompLogSession, snapshot_log,
)
from dreamsort.ui.recomp_issues_overlay import (
    RecompIssuesOverlay, blur_pixmap,
)
from dreamsort.ui.recomp_watch import RecompWatch

def _line(tag, text):
    return "[12:00:00.123] [%s] %s" % (tag, text)


class RuleTests(unittest.TestCase):
    def test_stable_failure_phrases(self):
        cases = [
            (_line("mods", "Cool Mod: no such folder in exefs"),
             "mods.folder_missing", {"name": "Cool Mod", "where": "exefs"}),
            (_line("mods", "A and B both have exefs/main.nso: A's is used"),
             "mods.exefs_conflict",
             {"first": "A", "second": "B", "file": "main.nso", "used": "A"}),
            (_line("mods", "Later changes 4 place(s) of sdk that Earlier "
                            "changes too"),
             "mods.code_conflict",
             {"later": "Later", "earlier": "Earlier", "module": "sdk",
              "count": "4"}),
            (_line("mods", "Bad Mod: sub/main.nso: 2 jump(s) lead where no "
                            "module's code is"),
             "mods.bad_jump", {"mod": "Bad Mod", "file": "sub/main.nso",
                               "count": "2"}),
            (_line("mods", "Old Mod: patch has no effect"),
             "mods.patch_ineffective", {"mod": "Old Mod"}),
            (_line("forge", "Plugin Builtin (x) not started: built into the "
                             "port"),
             "forge.builtin_plugin", {"plugin": "Builtin"}),
            (_line("forge", "Plugin Fancy requires Forge version 2.0.0, but "
                             "loader is version 1.9.0"),
             "forge.version_mismatch",
             {"plugin": "Fancy", "required": "2.0.0", "current": "1.9.0"}),
            (_line("forge", "Failed to load plugin Breaky: bad file"),
             "forge.load_failed", {"plugin": "Breaky"}),
            (_line("forge", "Skipped, at most 16 plugins"),
             "forge.too_many", {}),
            (_line("forge", "Failed to hook function 0x123"),
             "forge.hook_failed", {}),
            (_line("forge", "[WARN] Mem Plugin: bad memory write"),
             "forge.memory_warning", {"plugin": "Mem Plugin"}),
            (_line("forge", "[ERROR] something odd happened"),
             "forge.other_error", {"detail": "something odd happened"}),
            (_line("engine modules", "enabled.txt: \"bad name.txt\" is not a "
                                      "folder name"),
             "engine_modules.enabled_invalid", {"entry": "bad name.txt"}),
            (_line("engine modules", "too many modules, at most 8 modules"),
             "engine_modules.too_many", {}),
            (_line("engine modules", "core: could not load library"),
             "engine_modules.load_failed", {"module": "core",
                                            "detail": "could not load library"}),
            (_line("cheats", "broken.txt: invalid code line"),
             "cheats.invalid", {"file": "broken.txt"}),
        ]
        for text, rule_id, params in cases:
            with self.subTest(rule_id=rule_id):
                finding = recomp_log.match_line(text, 7)
                self.assertIsNotNone(finding)
                self.assertEqual(finding["id"], rule_id)
                self.assertEqual(finding["line_number"], 7)
                for key, value in params.items():
                    self.assertEqual(finding["params"].get(key), value)

    def test_global_rules_and_noise(self):
        self.assertEqual(recomp_log.match_line(
            "FATAL: boom")["id"], "crash.fatal")
        self.assertEqual(recomp_log.match_line(
            "device lost while presenting")["id"], "gpu.error")
        self.assertEqual(recomp_log.match_line(
            "out of memory")["id"], "memory.out")
        self.assertEqual(recomp_log.match_line(
            "save data corrupt")["id"], "save.error")
        self.assertEqual(recomp_log.match_line(
            "access denied to path")["id"], "access.denied")
        self.assertEqual(recomp_log.match_line(
            "no such file or directory")["id"], "file.missing")
        self.assertEqual(recomp_log.match_line(
            "the game files are incomplete")["id"], "game.files_missing")
        self.assertIsNone(recomp_log.match_line(
            _line("engine modules", "loaded core: ok")))
        self.assertIsNone(recomp_log.match_line(
            _line("forge", "[INFO] plugin Fancy loaded")))
        self.assertIsNone(recomp_log.match_line(
            _line("forge", "[ERROR] [crown] ready: signatures OK")))
        self.assertIsNone(recomp_log.match_line(
            _line("mods", "Cool Mod: applied 12 patches")))
        self.assertIsNone(recomp_log.match_line(
            "MHGU Recomp 1.4.0"))
        self.assertIsNone(recomp_log.match_line(
            _line("vulkan", "device initialized successfully")))

    def test_collector_latest_session_and_analyze(self):
        lines = [
            _line("mods", "Bad: sub/main.nso: 1 jump(s) lead where no "
                          "module's code is"),
            _line("mods", "Bad: sub/main.nso: 3 jump(s) lead where no "
                          "module's code is"),
            _line("mods", "Bad: sub/main.nso: 2 jump(s) lead where no "
                          "module's code is"),
        ]
        findings = recomp_log.collect_findings(lines)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["count"], 3)
        self.assertEqual(findings[0]["severity"], "critical")
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "log.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("old line\n")
                handle.write("MHGU Recomp 1.4.0\n")
                handle.write("first\n")
                handle.write("MHGU Recomp 1.4.1\n")
                handle.write("second\n")
            lines = recomp_log.latest_session_lines(
                recomp_log.read_tail_lines(path))
            self.assertEqual(lines[0], "MHGU Recomp 1.4.1")
            self.assertEqual(lines[-1], "second")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("[old]\nerror\n")
                handle.write("MHGU Recomp 1.4.0\n")
                handle.write("FATAL: new crash\n")
            tail = recomp_log.read_tail_lines(path, max_bytes=30)
            self.assertIn("FATAL: new crash", tail[-1])
        with tempfile.TemporaryDirectory() as root:
            report = recomp_log.analyze(root)
            self.assertFalse(report["found"])
            with open(os.path.join(root, "log.txt"), "w",
                      encoding="utf-8") as handle:
                handle.write("MHGU Recomp 1.4.0\n")
                handle.write(_line("mods", "Good: applied 1 patch") + "\n")
                handle.write(_line(
                    "forge", "[ERROR] [crown] ready: signatures OK") + "\n")
            report = recomp_log.analyze(root)
            self.assertTrue(report["found"])
            self.assertEqual(report["findings"], [])
            self.assertEqual(report["summary"], i18n.t("recomp.report.clean"))

    def test_localized_finding_and_summary(self):
        i18n.clear_cache()
        i18n.set_locale("de")
        try:
            raw = recomp_log.match_line(
                _line("forge", "Failed to load plugin Breaky: bad file"), 3)
            shown = recomp_log.localize_finding(raw)
            self.assertIn("Breaky", shown["title"])
            self.assertIn("Forge", shown["title"])
            self.assertEqual(shown["severity_label"], "Fehler")
            summary = recomp_log.summarize([raw])
            self.assertIn("1 Problem", summary)
        finally:
            i18n.set_locale("en")


class MonitorTests(unittest.TestCase):
    def test_incremental_append_header_wait_and_reset(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "log.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("MHGU Recomp 1.4.0\nold noise\n")
            now = [10.0]
            before = snapshot_log(path)
            session = RecompLogSession(path, before, clock=lambda: now[0],
                                       header_grace=2.0)
            # an old line appended without a new header is held back
            with open(path, "a", encoding="utf-8") as handle:
                handle.write("FATAL: old?\n")
            self.assertEqual(session.poll(), [])
            self.assertEqual(session.findings(), [])
            # a new session header releases only what follows
            # header releases buffered content; unterminated tail waits
            with open(path, "a", encoding="utf-8") as handle:
                handle.write("MHGU Recomp 1.4.1\n")
                handle.write(_line("forge", "Failed to hook func") + "\n")
                handle.write("FATAL: partial")
            new = session.poll()
            self.assertEqual(len(new), 1)
            self.assertEqual(new[0]["id"], "forge.hook_failed")
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(" crash\n")
            new = session.poll()
            self.assertEqual([item["id"] for item in new], ["crash.fatal"])
            self.assertEqual(session.finish(), [])
            self.assertEqual(session.poll(), [])

    def test_header_grace_and_truncation(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "log.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("old header\nold\n")
            now = [0.0]
            session = RecompLogSession(path, snapshot_log(path),
                                       clock=lambda: now[0], header_grace=1.0)
            with open(path, "a", encoding="utf-8") as handle:
                handle.write("FATAL: no header build\n")
            self.assertEqual(session.poll(), [])
            now[0] = 1.5
            found = session.poll()
            self.assertEqual([f["id"] for f in found], ["crash.fatal"])
            # truncation restarts from byte zero without waiting for a header
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("[mods] X: patch has no effect\n")
            found = session.poll()
            self.assertEqual([f["id"] for f in found],
                             ["mods.patch_ineffective"])
            self.assertTrue(session.poll() == [])


class WatchTests(unittest.TestCase):
    def test_debounce_ready_and_update(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "log.txt")
            now = [0.0]
            watch = RecompWatch(path, clock=lambda: now[0], quiet_ms=1000,
                                max_wait_ms=4000, header_grace=10.0)
            ready, updated = [], []
            watch.ready.connect(ready.append)
            watch.updated.connect(updated.append)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(_line("forge", "Failed to hook func") + "\n")
            watch.poll_once()
            self.assertEqual(ready, [])
            now[0] = 1.1
            watch.poll_once()
            self.assertEqual(len(ready), 1)
            self.assertEqual(ready[0][0]["id"], "forge.hook_failed")
            # repeats only bump the count, without spamming updates
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(_line("forge", "Failed to hook func") + "\n")
            watch.poll_once()
            self.assertEqual(len(updated), 0)
            # a new actionable finding updates the open popup
            with open(path, "a", encoding="utf-8") as handle:
                handle.write("FATAL: crash later\n")
            watch.poll_once()
            self.assertEqual(len(updated), 1)
            self.assertEqual(len(updated[0]), 2)

    def test_max_wait_and_finish_flush(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "log.txt")
            now = [0.0]
            watch = RecompWatch(path, clock=lambda: now[0], quiet_ms=5000,
                                max_wait_ms=1000, header_grace=10.0)
            ready = []
            watch.ready.connect(ready.append)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(_line("forge", "Failed to hook func") + "\n")
            watch.poll_once()
            now[0] = 0.5
            watch.poll_once()
            self.assertEqual(ready, [])
            now[0] = 1.1
            watch.poll_once()
            self.assertEqual(len(ready), 1)
            # a second watch flushes on process exit even before debounce
            path2 = os.path.join(root, "log2.txt")
            watch2 = RecompWatch(path2, clock=lambda: now[0], quiet_ms=5000,
                                 max_wait_ms=5000, header_grace=10.0)
            ready2 = []
            watch2.ready.connect(ready2.append)
            with open(path2, "w", encoding="utf-8") as handle:
                handle.write("FATAL: exit crash\n")
            result = watch2.finish()
            self.assertEqual(len(ready2), 1)
            self.assertEqual(result[0]["id"], "crash.fatal")

            path3 = os.path.join(root, "log3.txt")
            watch3 = RecompWatch(path3, clock=lambda: 100.0, quiet_ms=0)
            ready3 = []
            watch3.ready.connect(ready3.append)
            with open(path3, "w", encoding="utf-8") as handle:
                handle.write(_line("forge", "Plugin Builtin not started: "
                                           "built into the port") + "\n")
            watch3.poll_once()
            watch3.finish()
            self.assertEqual(ready3, [])

class OverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QMainWindow()
        self.window.resize(920, 620)
        self.container = QLabel("background content", self.window)
        self.window.setCentralWidget(self.container)
        self.menu = self.window.menuBar().addMenu("File")
        self.action = self.menu.addAction("Exit")
        self.button = QPushButton("Behind", self.container)
        self.window.show()
        self.app.processEvents()
        self.overlay = RecompIssuesOverlay(self.window,
                                           log_folder=tempfile.gettempdir())
        self.closed = []
        self.open_folder = []
        self.overlay.closed.connect(lambda: self.closed.append(True))
        self.overlay.open_folder_requested.connect(
            lambda: self.open_folder.append(True))
        self.findings = [
            {"id": "forge.load_failed", "severity": "error",
             "params": {"plugin": "Breaky"}, "line": "Failed to load plugin",
             "line_number": 4, "count": 1, "notify": True, "include": True},
            {"id": "crash.fatal", "severity": "critical", "params": {},
             "line": "FATAL: boom", "line_number": 5, "count": 3,
             "notify": True, "include": True},
            {"id": "forge.builtin_plugin", "severity": "info",
             "params": {"plugin": "Builtin"}, "line": "built in",
             "line_number": 2, "count": 1, "notify": False, "include": True},
        ]

    def tearDown(self):
        try:
            if self.overlay.is_active():
                self.overlay.dismiss()
        except RuntimeError:
            pass
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_blur_present_blocking_and_localized_overlay(self):
        source = QPixmap(160, 120)
        source.fill(Qt.red)
        blurred = blur_pixmap(source, factor=2, radius=3)
        self.assertFalse(blurred.isNull())
        self.assertEqual(blurred.size(), source.size())

        self.overlay.present(self.findings, None, tempfile.gettempdir())
        self.assertTrue(self.overlay.is_active())
        self.assertTrue(self.overlay.isVisible())
        self.assertEqual(self.overlay.geometry(), self.window.rect())
        self.assertIsNotNone(self.overlay._background)
        self.assertFalse(self.overlay._background.isNull())
        self.assertFalse(self.container.isEnabled())
        self.assertFalse(self.action.isEnabled())
        self.assertFalse(self.button.isEnabled())
        # three findings, severity sorted; the count line is translated
        self.assertEqual(
            self.overlay.title_label.text(), "Found 3 issues")
        self.assertIn("MHGU Recomp is still running",
                      self.overlay.lead_label.text())
        self.assertTrue(self.overlay.exit_label.isHidden())
        # Escape and outside mouse clicks are swallowed
        QTest.keyClick(self.overlay.close_btn, Qt.Key_Escape)
        self.assertTrue(self.overlay.is_active())
        QTest.mouseClick(self.overlay, Qt.LeftButton, Qt.NoModifier,
                         QPoint(5, 5))
        self.assertTrue(self.overlay.is_active())
        # Tab cycles only between the two footer buttons
        self.overlay._cycle_focus()
        # Close restores the UI and emits once
        self.overlay.close_btn.click()
        self.assertFalse(self.overlay.is_active())
        self.assertFalse(self.overlay.isVisible())
        self.assertTrue(self.container.isEnabled())
        self.assertTrue(self.action.isEnabled())
        self.assertTrue(self.button.isEnabled())
        self.assertEqual(self.closed, [True])
        self.overlay.close_btn.click()
        self.assertEqual(self.closed, [True])

        from dreamsort import i18n
        i18n.clear_cache()
        i18n.set_locale("de")
        try:
            overlay = RecompIssuesOverlay(self.window, log_folder="")
            overlay.present(self.findings[:2], None, "")
            self.assertEqual(overlay.title_label.text(),
                             "2 Probleme gefunden")
            self.assertIn("MHGU Recomp läuft noch",
                          overlay.lead_label.text())
            overlay.dismiss()
            overlay.deleteLater()
        finally:
            i18n.set_locale("en")

    def test_set_report_updates_exit_and_open_folder_signal(self):
        self.overlay.present(self.findings[:1], None,
                             tempfile.gettempdir())
        exit_info = {"code": "20", "title": "Crashed in the port's own code",
                     "meaning": "runtime"}
        self.overlay.set_report(self.findings[:2], exit_info,
                                tempfile.gettempdir())
        self.assertEqual(self.overlay.title_label.text(), "Found 2 issues")
        self.assertEqual(self.overlay.exit_label.text(),
                         "Exit code 20 — Crashed in the port's own code")
        self.assertIn("has closed", self.overlay.lead_label.text())
        self.assertFalse(self.overlay.exit_label.isHidden())
        self.overlay.open_btn.click()
        self.assertEqual(self.open_folder, [True])

if __name__ == "__main__":
    unittest.main()
