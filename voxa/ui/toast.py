"""The short message at the bottom of the window with an Undo button."""
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPaintEvent
from PySide6.QtWidgets import QWidget

from voxa.ui import theme
from voxa.ui.focus import FocusRing
from voxa.ui.text import Text
from voxa.ui.widgets import Button, fill, line, outline, paint_shadow, painter_for

SHOWN_MS = 6000
SHADOW = 26  # room around the message for its shadow
FROM_BOTTOM = 24


class _Shadow(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        paint_shadow(painter, QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW), 14, darkness=0.3, blur=20)


class Toast(QWidget):
    """Says what was removed, for a few seconds. Only the newest removal can be undone."""

    def __init__(self, window: QWidget):
        super().__init__(window)
        self._undo: Callable[[], None] | None = None
        self._shadow = _Shadow(window)
        self._timer = QTimer(self, singleShot=True, interval=SHOWN_MS)
        self._timer.timeout.connect(self.dismiss)
        self._text = Text(tone=theme.WHITE, wrap=False)
        button = Button("Undo", "undo_button", "plain", tone=theme.FLOATING_ACCENT, side=14, radius=10, hover=theme.FLOATING_SOFT)
        button.clicked.connect(self._undo_now)
        layout = line(self, 8, (20, 6, 8, 6))
        layout.addWidget(self._text)
        layout.addWidget(button)
        FocusRing(self)
        self.hide()
        window.installEventFilter(self)

    def offer(self, text: str, undo: Callable[[], None]) -> None:
        self._undo = undo
        self._text.setText(text)
        self.setAccessibleName(text)
        self._place()
        self._shadow.show()
        self.show()
        self._shadow.raise_()
        self.raise_()
        self._timer.start()

    def dismiss(self) -> None:
        self._timer.stop()
        self._undo = None
        self.hide()
        self._shadow.hide()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize and self.isVisible():
            self._place()
        return False

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, box = painter_for(self), QRectF(self.rect())
        fill(painter, box, theme.FLOATING, 14)
        outline(painter, box, theme.FLOATING_EDGE, 14)

    def _place(self) -> None:
        window = self.parentWidget()
        self.adjustSize()
        self.move((window.width() - self.width()) // 2, window.height() - self.height() - FROM_BOTTOM)
        self._shadow.setGeometry(self.geometry().adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW))

    def _undo_now(self) -> None:
        undo = self._undo
        self.dismiss()
        if undo:
            undo()
