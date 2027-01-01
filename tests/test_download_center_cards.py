# 2/3-column card grid: sizes stay exact and the scroll area settles

import math
import os
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QPoint
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QFontMetricsF, QImage,
)
from PySide6.QtWidgets import QApplication, QLabel, QToolButton

from dreamsort.ui import download_center
from dreamsort.ui import scale as ui_scale


def _png(width=640, height=360):
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor("#c83b3b"))
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


PNG = _png()


class _FakeClient:
    def __init__(self, count=24):
        self.items = [{
            "mod_id": str(100000 + index),
            "name": "Fixture Mod %d" % index,
            "preview_image_url": "https://example.invalid/%d.png" % index,
            "category": "Recomp Plugins",
            "updated_at": "2026-12-18",
            "modified_at": 1000 - index,
            "created_at": 1000 - index,
            "searchable": "fixture mod %d" % index,
            "restricted": False,
        } for index in range(count)]

    def search_mods(self, query="", limit=None):
        return list(self.items)

    def search_tools(self, query="", limit=None):
        return list(self.items)

    def fetch_profile(self, mod_id, force=False):
        return {
            "kind": "mod", "name": "Fixture Mod %s" % mod_id,
            "author": "tester", "version": "1.2.3",
            "category": "Recomp Plugins", "updated_at": "2026-12-18",
            "text": "<p>hello</p>", "screenshot_urls": [],
            "files": [{"id": "1", "name": "mod.zip", "size": 1024}],
            "restricted": False,
        }

    def fetch_tool_profile(self, mod_id, force=False):
        return self.fetch_profile(mod_id)

    def fetch_image(self, url, max_bytes=1 << 20):
        return PNG


class DownloadCenterCardsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)

    def open_dialog(self, layout, count=24, width=1290, height=840):
        dialog = download_center.DownloadCenterDialog(
            None, _FakeClient(count), "",
            prefs={"layout": layout, "desc_minimised": False,
                   "gb_kind": "mods", "gh_source": ""},
            save_prefs=lambda _prefs: None)
        dialog.resize(width, height)
        dialog.show()
        self.pump(0.15)
        return dialog

    def snapshot(self, pane):
        scroll = pane._scroll
        bar = scroll.verticalScrollBar()
        cards = list(pane.cards.values())
        rows = []
        for index in range(pane._grid.count()):
            widget = pane._grid.itemAt(index).widget()
            if widget is not None:
                rows.append((widget.width(), widget.height()))
        return {
            "viewport": (scroll.viewport().width(), scroll.viewport().height()),
            "host": (pane._grid_host.width(), pane._grid_host.height()),
            "bar": (bar.isVisible(), bar.maximum()),
            "cards": sorted({(card.width(), card.height()) for card in cards}),
            "rows": sorted(set(rows)),
        }

    def wait_until(self, predicate, timeout=4.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.005)
        self.fail("timed out waiting for grid to settle")

    def assert_stable(self, pane, seconds=0.5):
        self.app.processEvents()
        first = self.snapshot(pane)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.pump(0.05)
            self.assertEqual(first, self.snapshot(pane),
                             "card grid kept changing after settling")
        return first

    def expected_card(self, avail, columns):
        # avail is the grid host width minus the 2 + 6 px margins
        spacing = 14 if columns == 2 else 12
        width = max(120, (max(120, avail)
                          - spacing * (columns - 1)) // columns)
        return width, max(48, round((width - 16) * 9 / 16)) + 46

    def test_default_layout_is_three_columns(self):
        self.assertEqual(download_center.VIEW_DEFAULTS["layout"], "cards3")
        self.assertEqual(
            download_center.GameBananaPane._normalised_layout(None),
            "cards3")
        self.assertEqual(
            download_center.GameBananaPane._normalised_layout("bad"),
            "cards3")
        self.assertEqual(
            download_center.GameBananaPane._normalised_layout("cards4"),
            "cards4")
        with patch.object(download_center, "read_config", return_value={}):
            self.assertEqual(
                download_center.read_view_prefs()["layout"], "cards3")
        dialog = self.open_dialog(None)
        self.assertTrue(dialog.layout_buttons["cards3"].isChecked())
        self.assertEqual(list(dialog.layout_buttons),
                         ["list", "cards2", "cards3", "cards4"])
        self.assertEqual(dialog.gb_pane.layout_mode, "cards3")
        self.assertEqual(dialog.gh_pane.layout_mode, "cards3")
        dialog.dispose()
        self.pump(0.2)

    def test_cards_grids_settle_with_exact_sizes(self):
        for layout, columns in (("cards2", 2), ("cards3", 3),
                                ("cards4", 4)):
            with self.subTest(layout=layout):
                dialog = self.open_dialog(layout)
                pane = dialog.gb_pane
                calls = []
                layout_grid = pane._layout_card_grid
                pane._layout_card_grid = lambda width=None: (
                    calls.append(1), layout_grid(width))[1]
                pane.search()
                self.wait_until(lambda: len(pane.cards) == 24
                                and pane._scroll.verticalScrollBar().maximum() > 0)
                self.pump(0.1)
                state = self.assert_stable(pane)
                self.assertLessEqual(len(calls), 4)
                self.assertEqual(len(pane.cards), 24)
                self.assertTrue(state["bar"][0] and state["bar"][1] > 0)
                avail = state["viewport"][0] - 8
                want = self.expected_card(avail, columns)
                self.assertEqual(state["cards"], [want])
                self.assertEqual(state["rows"], [(avail, want[1])])
                self.assertGreaterEqual(state["host"][1], state["viewport"][1])
                dialog.dispose()
                self.pump(0.2)

    def test_layout_switch_and_resize_stay_stable(self):
        dialog = self.open_dialog("cards2")
        dialog.gb_pane.search()
        self.wait_until(lambda: len(dialog.gb_pane.cards) == 24
                        and dialog.gb_pane._scroll.verticalScrollBar().maximum() > 0)
        self.pump(0.1)
        self.assert_stable(dialog.gb_pane, 0.3)
        dialog._layout_selected(2)
        self.pump(0.1)
        self.wait_until(lambda: self.snapshot(dialog.gb_pane)["cards"] == [
            self.expected_card(self.snapshot(dialog.gb_pane)["viewport"][0] - 8, 3)])
        state = self.assert_stable(dialog.gb_pane, 0.4)
        avail = state["viewport"][0] - 8
        self.assertEqual(state["cards"], [self.expected_card(avail, 3)])
        dialog.resize(1120, 720)
        self.pump(0.1)
        self.wait_until(lambda: dialog.width() == 1120
                        and self.snapshot(dialog.gb_pane)["cards"] == [
                            self.expected_card(self.snapshot(dialog.gb_pane)["viewport"][0] - 8, 3)])
        state = self.assert_stable(dialog.gb_pane, 0.4)
        avail = state["viewport"][0] - 8
        self.assertEqual(state["cards"], [self.expected_card(avail, 3)])
        dialog.dispose()
        self.pump(0.2)

    def test_sparse_grid_hides_scrollbar_without_flapping(self):
        dialog = self.open_dialog("cards2", count=4)
        pane = dialog.gb_pane
        pane.search()
        self.wait_until(lambda: len(pane.cards) == 4
                        and not pane._scroll.verticalScrollBar().isVisible())
        self.pump(0.1)
        state = self.assert_stable(pane, 0.4)
        self.assertEqual(len(pane.cards), 4)
        self.assertFalse(state["bar"][0])
        scroll = pane._scroll
        stable_width = (scroll.width() - 2 * scroll.frameWidth()
                        - scroll.verticalScrollBar().sizeHint().width())
        self.assertEqual(state["cards"],
                         [self.expected_card(stable_width - 8, 2)])
        dialog.dispose()
        self.pump(0.2)

    def test_seg_buttons_fit_bold_label_at_every_scale(self):
        old = ui_scale.current_percent()
        dialog = self.open_dialog("cards3")
        try:
            self.assertEqual(dialog.gb_btn.text(), "Mod Sites")
            self.assertEqual(dialog.gb_btn.toolTip(), "GameBanana, GitHub")
            buttons = [dialog.gb_btn, dialog.gh_btn,
                       dialog.gb_pane.kind_buttons["mods"],
                       dialog.gb_pane.kind_buttons["tools"]]
            icon_buttons = list(dialog.layout_buttons.values())
            for percent in (100, 125, 150):
                ui_scale.apply_scale(percent, self.app)
                self.app.processEvents()
                for button in buttons:
                    bold = QFont(button.font())
                    bold.setBold(True)
                    legacy = QFontMetrics(bold).horizontalAdvance(
                        button.text())
                    self.assertGreaterEqual(
                        button.width(),
                        legacy + 2 * download_center.SEG_PAD_X + 2,
                        "segBtn %r clips its checked bold label" % button.text())
                    font = ui_scale.make_font(bold=True)
                    advance = QFontMetricsF(font).horizontalAdvance(
                        button.text())
                    need = (int(math.ceil(advance))
                            + 2 * ui_scale.px(download_center.SEG_PAD_X)
                            + ui_scale.px(4) + ui_scale.px(8))
                    self.assertGreaterEqual(
                        button.width(), need,
                        "segBtn %r clips its checked bold label at %d%%"
                        % (button.text(), percent))
                for button in icon_buttons:
                    self.assertEqual(button.text(), "")
                    self.assertFalse(button.icon().isNull())
                    self.assertTrue(button.toolTip())
                    self.assertEqual(button.toolTip(),
                                     button.accessibleName())
                    side = button.iconSize().width()
                    self.assertEqual(side, ui_scale.px(16))
                    self.assertGreaterEqual(
                        button.width(), side + 2 * ui_scale.px(8))
        finally:
            ui_scale.apply_scale(old, self.app)
            dialog.dispose()
            self.pump(0.2)

    def test_search_icon_button_is_centered_at_every_scale(self):
        old = ui_scale.current_percent()
        dialog = self.open_dialog("cards3")
        try:
            for percent in (100, 125, 150):
                ui_scale.apply_scale(percent, self.app)
                self.app.processEvents()
                self.pump(0.05)
                edit = dialog.gb_pane.search_edit
                buttons = edit.findChildren(QToolButton)
                self.assertTrue(buttons)
                geom = buttons[0].geometry()
                top = geom.top()
                bottom = edit.height() - geom.top() - geom.height()
                self.assertGreaterEqual(top, 0, "search icon button clipped at top")
                self.assertGreaterEqual(bottom, 0, "search icon button clipped at bottom")
                self.assertLessEqual(abs(top - bottom), 1)
                self.assertGreaterEqual(geom.left(), 0)
                self.assertLessEqual(geom.right(), edit.width())
        finally:
            ui_scale.apply_scale(old, self.app)
            dialog.dispose()
            self.pump(0.2)

    def test_toolbar_is_one_row_per_source(self):
        dialog = self.open_dialog("cards3", width=1600, height=840)
        try:
            def assert_row(widgets):
                centers = set()
                for widget in widgets:
                    self.assertTrue(widget.isVisible(), widget)
                    pos = widget.mapTo(dialog, QPoint(0, 0))
                    self.assertGreaterEqual(pos.x(), 0)
                    self.assertLessEqual(pos.x() + widget.width(),
                                         dialog.width())
                    centers.add(pos.y() + widget.height() / 2.0)
                self.assertLessEqual(max(centers) - min(centers), 2.0)

            gb = dialog.gb_pane
            assert_row([
                dialog.gb_btn, dialog.gh_btn,
                gb.kind_buttons["mods"], gb.kind_buttons["tools"],
                gb.search_edit, gb.category, gb.sort, gb.blur_nsfw,
                *dialog.layout_buttons.values()])
            self.assertTrue(gb.toolbar.isVisible())
            self.assertFalse(dialog.gh_pane.toolbar.isVisible())
            self.assertFalse(hasattr(gb, "search_btn"))
            self.assertEqual(gb.search_edit.actions(), [gb.search_action])
            self.assertEqual(gb.search_action.toolTip(), "Search")
            self.assertTrue(gb.search_action.isEnabled())
            self.assertEqual(gb.category.toolTip(), "Category")
            self.assertEqual(gb.sort.toolTip(), "Order by")

            dialog.gh_pane.start = lambda: None
            dialog.source_group.button(1).click()
            self.pump(0.05)
            gh = dialog.gh_pane
            assert_row([
                dialog.gb_btn, dialog.gh_btn, gh.repo_combo, gh.add_btn,
                gh.pre_releases, *dialog.layout_buttons.values()])
            self.assertFalse(gb.toolbar.isVisible())
            self.assertTrue(gh.toolbar.isVisible())
            self.assertFalse(gh.repo_combo.isHidden())
            dialog.source_group.button(0).click()
            self.pump(0.05)
            self.assertTrue(gb.toolbar.isVisible())
            self.assertFalse(gh.toolbar.isVisible())
        finally:
            dialog.dispose()
            self.pump(0.2)

    def test_titlebar_close_works_with_running_threads(self):
        dialog = self.open_dialog("cards3")

        class RunningThread:
            def isRunning(self):
                return True

        with patch.object(dialog, "_all_threads",
                          return_value=[(RunningThread(), None)]):
            dialog.close()
            self.pump(0.05)
            self.assertFalse(dialog.isVisible())
        dialog.dispose()
        self.pump(0.2)

    def test_download_options_use_larger_default_fonts(self):
        old_scale = ui_scale.current_percent()
        if old_scale != 100:
            ui_scale.apply_scale(100, self.app)
        dialog = self.open_dialog("cards3")
        try:
            gb = dialog.gb_pane
            self.assertEqual(gb.files.font().pointSizeF(), 10.5)
            self.assertEqual(gb.file_hint.font().pointSizeF(), 10.0)
            heading = gb.findChild(QLabel, "sectionHeading")
            self.assertIsNotNone(heading)
            self.assertEqual(heading.font().pointSizeF(), 11.0)

            gh = dialog.gh_pane
            gh._source = {"owner": "Fexty12573", "repo": "forge",
                          "kind": "mod"}
            gh._populate_options({
                "tag": "v1",
                "assets": [{"name": "some-mod-v1.zip", "size": 2048}],
            })
            self.pump(0.1)
            role = gh.options.findChild(QLabel, "optionRole")
            filename = gh.options.findChild(QLabel, "optionFile")
            self.assertIsNotNone(role)
            self.assertIsNotNone(filename)
            self.assertEqual(role.font().pointSizeF(), 10.5)
            self.assertEqual(filename.font().pointSizeF(), 9.5)
            self.assertEqual(gh.file_hint.font().pointSizeF(), 10.0)
            ui_scale.apply_scale(125, self.app)
            self.pump(0.05)
            self.assertEqual(gh.options.item(0).sizeHint().height(),
                             ui_scale.px(44))
        finally:
            ui_scale.apply_scale(old_scale, self.app)
            dialog.dispose()
            self.pump(0.2)


if __name__ == "__main__":
    unittest.main()