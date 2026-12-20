# a button that opens its menu on click, Enter or Space

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QPushButton


class PopupButton(QPushButton):
    # QPushButton keeps the toolbar row's height and text baseline; a
    # QToolButton's own menu layout drifts when the app scale changes
    def __init__(self, text, menu, parent=None):
        super().__init__(text, parent)
        self.setObjectName("moreBtn")
        self._menu = menu
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self._open_menu)

    def _open_menu(self, *_args):
        self.showMenu()

    def showMenu(self):
        if self._menu is None:
            return
        self._menu.popup(self.mapToGlobal(QPoint(0, self.height())))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.showMenu()
            return
        super().keyPressEvent(event)
