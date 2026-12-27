"""The orange ring around the control the keyboard is on. It shows after Tab, not after a mouse click."""
from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFocusEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QWidget

from voxa.ui import theme

THICK = 3
AWAY = 2  # space between the control and its ring
KEYBOARD = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason, Qt.FocusReason.ShortcutFocusReason)
STILL_THERE = (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason)  # focus comes back to the same control


class FocusRing(QWidget):
    """One ring for everything inside `host`. Put it on the widget that scrolls, so it moves with its control."""

    def __init__(self, host: QWidget):
        super().__init__(host)
        self._target: QWidget | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()
        host.installEventFilter(self)

    def show_around(self, target: QWidget) -> None:
        self.release()
        self._target = target
        target.installEventFilter(self)
        self._follow()
        self.show()
        self.raise_()

    def release(self) -> None:
        if self._target:
            self._target.removeEventFilter(self)
        self._target = None
        self.hide()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if self._target and event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            QTimer.singleShot(0, self, self._follow)  # after the layout has moved the control
        elif watched is self._target and event.type() == QEvent.Type.Hide:
            self.release()
        return False

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme.ACCENT), THICK))
        radius = (getattr(self._target, "ring_radius", 12) if self._target else 12) + AWAY + THICK / 2
        half = THICK / 2
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(half, half, -half, -half), radius, radius)

    def _follow(self) -> None:
        if self._target:
            corner = self._target.mapTo(self.parentWidget(), QPoint(0, 0))
            edge = THICK + AWAY
            self.setGeometry(self._target.rect().translated(corner).adjusted(-edge, -edge, edge, edge))


class Focusable:
    """Mix into a control, before its Qt class, to give it the ring."""

    ring_radius = 12
    ring_after_click = False  # text boxes also show it when clicked

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        ring = self._ring()
        if ring and (event.reason() in KEYBOARD or (self.ring_after_click and event.reason() not in STILL_THERE)):
            ring.show_around(self)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        ring = self._ring()
        if ring and event.reason() not in STILL_THERE:
            ring.release()

    def _ring(self) -> FocusRing | None:
        """The ring of the nearest widget around this one that has one."""
        host = self.parentWidget()
        while host:
            ring = host.findChild(FocusRing, options=Qt.FindChildOption.FindDirectChildrenOnly)
            if ring:
                return ring
            host = host.parentWidget()
        return None
