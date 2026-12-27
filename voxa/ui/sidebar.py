"""The list of pages at the left. In a small window it shrinks to icons."""
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPaintEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from voxa.ui import icons, theme
from voxa.ui.focus import FocusRing
from voxa.ui.widgets import Control, column, fill, painter_for

PAGES = {
    "home": "Home", "dictionary": "Dictionary", "snippets": "Snippets", "stats": "Stats", "models": "Models",
    "settings": "Settings",
}
WIDE, NARROW = 224, 72


class Brand(QWidget):
    """The logo, with the name beside it when there is room."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._with_name = True
        self.setFont(theme.font(22, 700, -0.02))
        self.setAccessibleName("Voxa")
        self.setFixedSize(100, 33)

    def show_name(self, shown: bool) -> None:
        self._with_name = shown
        self.setFixedSize(100 if shown else 28, 33 if shown else 22)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = painter_for(self)
        icons.paint_logo(painter, QRectF(0.25, (self.height() - 22) / 2, 27.5, 22))
        if self._with_name:
            painter.setPen(QColor(theme.colors().ink))
            painter.drawText(self.rect().adjusted(38, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, "Voxa")


class NavButton(Control):
    def __init__(self, page: str, parent: QWidget):
        super().__init__(PAGES[page], f"nav_{page}", parent)
        self._icon, self._narrow = page, False
        self.setAccessibleName(PAGES[page])
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFont(theme.font(15, 500))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def show_name(self, shown: bool) -> None:
        self._narrow = not shown
        self.setToolTip("" if shown else self.text())
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(44, 44)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = painter_for(self), theme.colors()
        if self.isChecked() or self.hot():
            painter.setOpacity(1 if self.isChecked() else 0.5)
            fill(painter, QRectF(self.rect()), now.active, 12)
            painter.setOpacity(1)
        icons.paint_icon(painter, self._icon, QRectF(12, 12, 20, 20), now.sidetext)
        if not self._narrow:
            painter.setPen(QColor(now.sidetext))
            painter.drawText(self.rect().adjusted(44, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())


class Sidebar(QWidget):
    picked = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._narrow: bool | None = None
        self._brand = Brand()
        self._layout = column(self, 4, (14, 24, 14, 18))
        self._top = column(margins=(8, 0, 0, 20))
        self._top.addWidget(self._brand)
        self._layout.addLayout(self._top)
        self._buttons = {page: NavButton(page, self) for page in PAGES}
        for page, button in self._buttons.items():
            if page == "settings":
                self._layout.addStretch(1)
            button.clicked.connect(lambda _=False, page=page: self.picked.emit(page))
            self._layout.addWidget(button)
        FocusRing(self)
        self.set_narrow(False)

    def set_narrow(self, narrow: bool) -> None:
        if narrow != self._narrow:
            self._narrow = narrow
            self.setFixedWidth(NARROW if narrow else WIDE)
            self._brand.show_name(not narrow)
            for button in self._buttons.values():
                button.show_name(not narrow)

    def mark(self, page: str) -> None:
        self._buttons[page].setChecked(True)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter_for(self).fillRect(self.rect(), QColor(theme.colors().side))
