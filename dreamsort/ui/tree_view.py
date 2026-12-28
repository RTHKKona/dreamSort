# conflict tree

from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QTreeWidget, QTreeWidgetItem,
)

from .. import i18n
from ..constants import Colors

# tag -> Colors attribute
_TAG_COLOR_ATTRS = {
    "winner": "RESOLVED_CONFLICT",
    "loser": "CONFLICT",
    "loaded": "NO_CONFLICT_TEXT",
    "noconflict": "TEXT",
    "cheat": "CHEAT_MOD",
    "module": "ENGINE_MODULE",
    "disabled": "DISABLED",
}


class ConflictTree(QTreeWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(2)
        self.setHeaderLabels([i18n.t("tree.column.item"),
                              i18n.t("tree.column.status")])
        self.setRootIsDecorated(True)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(False)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        header = self.header()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setStretchLastSection(False)

    def clear_items(self):
        self.clear()

    def add_item(self, parent_item, text, status="", tag="noconflict"):
        if parent_item is None:
            item = QTreeWidgetItem(self)
        else:
            item = QTreeWidgetItem(parent_item)
        item.setText(0, text)
        item.setText(1, status)
        attr = _TAG_COLOR_ATTRS.get(tag)
        color = getattr(Colors, attr) if attr else ""
        if color:
            brush = QBrush(QColor(color))
            item.setForeground(0, brush)
            item.setForeground(1, brush)
        return item
