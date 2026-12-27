"""The controls and boxes every Voxa window is built from. They draw themselves in the colors of the current theme."""
import math
from collections.abc import Callable, Iterable

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QHideEvent, QPainter, QPainterPath, QPaintEvent, QPen, QPolygonF, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListView,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from voxa.ui import icons, theme
from voxa.ui.flex import Flex
from voxa.ui.focus import Focusable
from voxa.ui.text import KeyCap, Text, text_width

Fixed, Expanding, Preferred = QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred


def painter_for(widget: QWidget) -> QPainter:
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    return painter


def fill(painter: QPainter, box: QRectF, color: str, radius: float) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(box, radius, radius)


def outline(painter: QPainter, box: QRectF, color: str, radius: float, thick: float = 1) -> None:
    painter.setPen(QPen(QColor(color), thick))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    half = thick / 2
    painter.drawRoundedRect(box.adjusted(half, half, -half, -half), radius - half, radius - half)


def paint_shadow(painter: QPainter, box: QRectF, radius: float, darkness: float = 0.4, blur: int = 18, drop: int = 6) -> None:
    """A soft shadow made of faint shapes on top of each other, which is much cheaper than a blur."""
    painter.setPen(Qt.PenStyle.NoPen)
    for grow in range(blur, 0, -1):
        painter.setBrush(QColor.fromRgbF(0, 0, 0, darkness * 2 / blur * (1 - grow / (blur + 1))))
        painter.drawRoundedRect(box.adjusted(-grow, drop - grow, grow, drop + grow), radius + grow, radius + grow)


def column(parent: QWidget | None = None, gap: int = 0, margins: tuple[int, int, int, int] = (0, 0, 0, 0)) -> QVBoxLayout:
    layout = QVBoxLayout(parent)
    layout.setSpacing(gap)
    layout.setContentsMargins(*margins)
    return layout


def line(parent: QWidget | None = None, gap: int = 0, margins: tuple[int, int, int, int] = (0, 0, 0, 0)) -> QHBoxLayout:
    layout = QHBoxLayout(parent)
    layout.setSpacing(gap)
    layout.setContentsMargins(*margins)
    return layout


def clear(layout) -> None:
    """Take every widget out of a layout. They are hidden now and deleted once Qt is done with them."""
    while (item := layout.takeAt(0)) is not None:
        if widget := item.widget():
            widget.hide()
            widget.deleteLater()


# Buttons


class Control(Focusable, QAbstractButton):
    """The base of every button: a hand cursor, a redraw when the mouse passes, and Enter as well as Space."""

    def __init__(self, text: str = "", name: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setText(text)
        self.setObjectName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(Fixed, Fixed)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.isAutoRepeat():
            self.click()
        else:
            super().keyPressEvent(event)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def hot(self) -> bool:
        """Whether to draw it as under the mouse."""
        return self.isEnabled() and self.underMouse()


class Button(Control):
    """`main` is the orange one, `second` is grey, and `plain` has no background."""

    def __init__(self, text: str, name: str = "", kind: str = "second", *, tone: str = "ink", side: int = 0, radius: int = 12,
                 hover: str = "", parent: QWidget | None = None):
        super().__init__(text, name, parent)
        self._kind, self._tone, self._hover = kind, tone, hover
        self._side = side or (20 if kind == "main" else 18)
        self.ring_radius = radius
        self.setFont(theme.font(15, 600))

    def sizeHint(self) -> QSize:
        return QSize(text_width(self.text(), self.font()) + 2 * self._side, 46 if self._kind == "main" else 44)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = painter_for(self), theme.colors()
        painter.setOpacity(1 if self.isEnabled() else 0.45)
        normal, hot = {
            "main": (theme.ACCENT, theme.ACCENT_HOVER),
            "second": (now.soft, now.soft_hover),
            "plain": ("#00000000", self._hover or now.soft),
        }[self._kind]
        fill(painter, QRectF(self.rect()), hot if self.hot() else normal, self.ring_radius)
        painter.setPen(QColor(theme.ON_ACCENT if self._kind == "main" else getattr(now, self._tone, self._tone)))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())


class IconButton(Control):
    """A button with only an icon. `label` is what a screen reader says, and `hint` shows under the mouse."""

    def __init__(self, icon: str, label: str, name: str = "", hint: str = "", parent: QWidget | None = None):
        super().__init__("", name, parent)
        self._icon = icon
        self.setAccessibleName(label)
        self.setToolTip(hint or label)

    def set_icon(self, icon: str) -> None:
        self._icon = icon
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(44, 44)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = painter_for(self), theme.colors()
        if self.hot():
            fill(painter, QRectF(self.rect()), now.soft, 12)
        icons.paint_icon(painter, self._icon, QRectF(13, 13, 18, 18), now.ink if self.hot() else now.muted)


class Toggle(Control):
    """An on/off switch."""

    def __init__(self, label: str, name: str = "", parent: QWidget | None = None):
        super().__init__("", name, parent)
        self.setAccessibleName(label)
        self.setCheckable(True)
        self.ring_radius = 18
        self._slide = QVariantAnimation(self, duration=120, startValue=0.0, endValue=1.0)
        self._slide.valueChanged.connect(lambda _: self.update())
        self.toggled.connect(self._animate)

    def sizeHint(self) -> QSize:
        return QSize(56, 44)

    def set_on(self, on: bool) -> None:
        """Show a value from the store, without animation and without reporting a change."""
        if on != self.isChecked():
            self.blockSignals(True)
            self.setChecked(on)
            self.blockSignals(False)
            self._slide.stop()
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = painter_for(self), theme.colors()
        fill(painter, QRectF(0, 6, 56, 32), now.deep if self.isChecked() else now.off, 16)
        fill(painter, QRectF(4 + 24 * self._place(), 10, 24, 24), theme.WHITE, 12)

    def _place(self) -> float:
        """Where the knob is, from 0 (off) to 1 (on)."""
        if self._slide.state() == QVariantAnimation.State.Running:
            return self._slide.currentValue()
        return float(self.isChecked())

    def _animate(self, on: bool) -> None:
        self._slide.setDirection(QVariantAnimation.Direction.Forward if on else QVariantAnimation.Direction.Backward)
        if self.isVisible():
            self._slide.start()


class _Segment(Control):
    def __init__(self, text: str, name: str, parent: QWidget):
        super().__init__(text, name, parent)
        self.ring_radius = 10
        self.setCheckable(True)
        self.setFont(theme.font(15, 600))

    def sizeHint(self) -> QSize:
        return QSize(text_width(self.text(), self.font()) + 36, 44)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = painter_for(self), theme.colors()
        if self.isChecked() or self.hot():
            fill(painter, QRectF(self.rect()), now.deep if self.isChecked() else now.soft_hover, 10)
        painter.setPen(QColor(now.onink if self.isChecked() else now.ink))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())


class Segments(QWidget):
    """A few choices side by side, of which one is on. `options` holds (object name, label, value)."""

    def __init__(self, label: str, options: Iterable[tuple[str, str, object]], on_pick: Callable[[object], None],
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setAccessibleName(label)
        self.setSizePolicy(Fixed, Fixed)
        self._group = QButtonGroup(self)
        self._buttons: dict[object, _Segment] = {}
        layout = line(self, 4, (4, 4, 4, 4))
        for name, text, value in options:
            button = _Segment(text, name, self)
            button.setAccessibleDescription(label)
            button.clicked.connect(lambda _=False, value=value: on_pick(value))
            self._buttons[value] = button
            self._group.addButton(button)
            layout.addWidget(button)

    def pick(self, value: object) -> None:
        """Show which choice is on."""
        if value in self._buttons:
            self._buttons[value].setChecked(True)

    def paintEvent(self, event: QPaintEvent) -> None:
        fill(painter_for(self), QRectF(self.rect()), theme.colors().soft, 14)


class Disclosure(Control):
    """A line of text with an arrow that shows or hides the widget under it."""

    def __init__(self, text: str, shows: QWidget, parent: QWidget | None = None):
        super().__init__(text, "", parent)
        self.setCheckable(True)
        self.setFont(theme.font(15, 600))
        self.toggled.connect(shows.setVisible)
        shows.hide()

    def sizeHint(self) -> QSize:
        return QSize(text_width(self.text(), self.font()) + 24, 44)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = painter_for(self), theme.colors()
        painter.setBrush(QColor(now.ink))
        points = [(0, 4), (9, 4), (4.5, 11)] if self.isChecked() else [(0, 3), (8, 7.5), (0, 12)]
        painter.drawPolygon(QPolygonF([QPointF(x, y + 15) for x, y in points]))
        painter.setPen(QColor(now.ink))
        painter.drawText(self.rect().adjusted(16, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())


# Boxes to type in and choose from


class Field(Focusable, QLineEdit):
    """A one-line text box."""

    ring_after_click = True

    def __init__(self, name: str, label: str, placeholder: str = "", icon: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._icon = icon
        self.setObjectName(name)
        self.setAccessibleName(label)
        self.setPlaceholderText(placeholder)
        self.setFont(theme.font(16))
        self.setFixedHeight(46)
        self.setMinimumWidth(80)
        self.setSizePolicy(Expanding, Fixed)
        self.setFrame(False)
        self._dress()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "_icon"):
            self._dress()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = painter_for(self), theme.colors()
        fill(painter, QRectF(self.rect()), now.bg, 12)
        outline(painter, QRectF(self.rect()), now.field, 12)
        if self._icon:
            icons.paint_icon(painter, self._icon, QRectF(14, 14, 18, 18), now.muted)
        painter.end()
        super().paintEvent(event)

    def _dress(self) -> None:
        now = theme.colors()
        style = (
            f"QLineEdit {{ background: transparent; border: 0; padding: 0 14px 0 {42 if self._icon else 14}px; color: {now.ink};"
            f" placeholder-text-color: {now.hint}; selection-background-color: {theme.ACCENT};"
            f" selection-color: {theme.ON_ACCENT}; }}"
        )
        if self.styleSheet() != style:
            self.setStyleSheet(style)


class Choice(Focusable, QComboBox):
    """A list that drops down. Scrolling the page over it never changes the choice."""

    def __init__(self, name: str, label: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName(name)
        self.setAccessibleName(label)
        self.setFont(theme.font(16))
        self.setFixedHeight(46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setView(QListView(self))
        self.view().setTextElideMode(Qt.TextElideMode.ElideRight)
        self._dress_list()

    def show_items(self, items: list[tuple[str, str]], current: str) -> None:
        """`items` holds (label, value). Nothing is reported as a change."""
        self.blockSignals(True)
        self.clear()
        for text, value in items:
            self.addItem(text, value)
        self.setCurrentIndex(max(0, self.findData(current)))
        self.blockSignals(False)
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        widest = max((text_width(self.itemText(i), self.font()) for i in range(self.count())), default=100)
        return QSize(widest + 58, 46)

    def minimumSizeHint(self) -> QSize:
        return QSize(min(200, self.sizeHint().width()), 46)

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and self.view():
            self._dress_list()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = painter_for(self), theme.colors()
        fill(painter, QRectF(self.rect()), now.bg, 12)
        outline(painter, QRectF(self.rect()), now.field, 12)
        icons.paint_icon(painter, "down", QRectF(self.width() - 32, 14, 18, 18), now.ink)
        room = self.rect().adjusted(16, 0, -38, 0)
        painter.setPen(QColor(now.ink))
        text = self.fontMetrics().elidedText(self.currentText(), Qt.TextElideMode.ElideRight, room.width())
        painter.drawText(room, Qt.AlignmentFlag.AlignVCenter, text)

    def _dress_list(self) -> None:
        now = theme.colors()
        style = (
            f"QListView {{ background: {now.bg}; color: {now.ink}; border: 1px solid {now.rule}; padding: 4px; outline: 0; }}"
            f"QListView::item {{ min-height: 38px; padding: 0 10px; border-radius: 8px; }}"
            f"QListView::item:selected {{ background: {now.soft}; color: {now.ink}; }}"
        )
        if self.view().styleSheet() != style:
            self.view().setStyleSheet(style)


# Boxes that hold other things


class Panel(QFrame):
    """A rounded box filled with one color of the theme."""

    def __init__(self, tone: str = "panel", radius: int = 16, parent: QWidget | None = None):
        super().__init__(parent)
        self._tone, self._radius = tone, radius

    def paintEvent(self, event: QPaintEvent) -> None:
        fill(painter_for(self), QRectF(self.rect()), getattr(theme.colors(), self._tone), self._radius)


class Group(QWidget):
    """Rows in a rounded frame, with a thin line between them."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.rows = column(self, margins=(1, 1, 1, 1))

    def add(self, row: QWidget) -> QWidget:
        self.rows.addWidget(row)
        return row

    def paintEvent(self, event: QPaintEvent) -> None:
        outline(painter_for(self), QRectF(self.rect()), theme.colors().rule, 16)


def paint_row(row: QWidget, painter: QPainter, tone: str = "") -> None:
    """The background of one row, kept inside the rounded corners of its group, and the line above it."""
    frame = row.parentWidget()
    if tone:
        corners = QPainterPath()
        corners.addRoundedRect(QRectF(frame.rect()).translated(-row.pos()).adjusted(1, 1, -1, -1), 15, 15)
        painter.setClipPath(corners)
        painter.fillRect(row.rect(), QColor(getattr(theme.colors(), tone)))
        painter.setClipping(False)
    if row.y() > 1:
        painter.fillRect(QRectF(0, 0, row.width(), 1), QColor(theme.colors().rule))


class Row(QWidget):
    """One line of a group."""

    def paintEvent(self, event: QPaintEvent) -> None:
        paint_row(self, painter_for(self))


class SettingRow(Row):
    """A title, an optional line under it, and controls that move below when there is no room beside it."""

    def __init__(self, title: str, about: str = "", *controls: QWidget, basis: int = 220, parent: QWidget | None = None):
        super().__init__(parent)
        self.flex = Flex(self, gap=24, line_gap=12)
        self.flex.setContentsMargins(20, 14, 20, 14)
        words = QWidget()
        layout = column(words)
        layout.addWidget(Text(title, 16, 600))
        self.about = Text(about, tone="muted")
        self.about.setVisible(bool(about))
        layout.addWidget(self.about)
        self.flex.add(words, basis, 1)
        for control in controls:
            self.flex.add(control)


class Section(QWidget):
    """A small heading and what belongs to it."""

    def __init__(self, title: str, body: QWidget, parent: QWidget | None = None):
        super().__init__(parent)
        layout = column(self, 10)
        layout.addWidget(Text(title, 17, 600))
        layout.addWidget(body)


class Empty(Panel):
    """What a page shows when there is nothing in it."""

    def __init__(self, title: str, about: str, parent: QWidget | None = None):
        super().__init__("soft", parent=parent)
        layout = column(self, margins=(24, 56, 24, 56))
        layout.addWidget(Text(title, 19, 600, centered=True))
        layout.addWidget(Text(about, tone="muted", centered=True))


class Keys(QWidget):
    """The keys of a shortcut, side by side."""

    def __init__(self, keys: Iterable[str] = (), centered: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self._flex = Flex(self, gap=4, centered=centered)
        self.show_keys(keys)

    def show_keys(self, keys: Iterable[str]) -> None:
        keys = tuple(keys)
        clear(self._flex)
        for key in keys:
            self._flex.add(KeyCap(key)).show()
        self.setAccessibleName(" + ".join(keys))
        self.updateGeometry()


class Meter(QWidget):
    """A bar that is filled from the left, from 0 to 1."""

    def __init__(self, label: str, share: float = 0, height: int = 10, parent: QWidget | None = None):
        super().__init__(parent)
        self._label = label
        self.setFixedHeight(height)
        self.set_share(share)

    def set_share(self, share: float) -> None:
        self._share = min(1.0, max(0.0, share))
        self.setAccessibleName(f"{self._label} {round(self._share * 100)}%")
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now, box = painter_for(self), theme.colors(), QRectF(self.rect())
        fill(painter, box, now.soft, box.height() / 2)
        if self._share:
            box.setWidth(max(box.height(), box.width() * self._share))
            fill(painter, box, now.deep, box.height() / 2)


class Wave(QWidget):
    """Bars that move with the voice. They only move between `start` and `stop`, and never while hidden."""

    HEIGHTS = (8, 12, 18, 26, 20, 12, 22, 30, 24, 14, 20, 28, 22, 12, 18, 24, 16, 10, 8)
    WIDE, STEP, LOWEST = 4, 8, 4
    FRAME_MS = 33

    def __init__(self, height: int = 30, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(self.STEP * len(self.HEIGHTS) - (self.STEP - self.WIDE), height)
        self.setAccessibleName("Sound wave moving with your voice")
        self._level = self._shown = self._time = 0.0
        self._timer = QTimer(self, interval=self.FRAME_MS)
        self._timer.timeout.connect(self._step)

    def start(self) -> None:
        if not self._timer.isActive():
            self._level = self._shown = self._time = 0.0
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self._level = self._shown = 0.0
        self.update()

    def is_moving(self) -> bool:
        return self._timer.isActive()

    def set_level(self, level: float) -> None:
        """How loud it is now, from 0 to 1. Quiet speech is lifted, so that it still shows."""
        self._level = math.sqrt(min(1.0, max(0.0, level)))

    def hideEvent(self, event: QHideEvent) -> None:
        self.stop()
        super().hideEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = painter_for(self)
        for index, tallest in enumerate(self.HEIGHTS):
            height = self.LOWEST + max(0.0, tallest * self._swing(index) - self.LOWEST) * self._shown
            fill(painter, QRectF(index * self.STEP, (self.height() - height) / 2, self.WIDE, height), theme.ACCENT, 2)

    def _swing(self, index: int) -> float:
        """Each bar moves at its own speed, so together they look like a voice."""
        seconds = 0.7 + index * 7 % 5 * 0.13
        return 0.675 - 0.325 * math.cos(2 * math.pi * (self._time / seconds + index * 0.17))

    def _step(self) -> None:
        self._time += self.FRAME_MS / 1000
        quick = 0.5 if self._level > self._shown else 0.18  # rises fast and falls slowly
        self._shown += (self._level - self._shown) * quick
        self.update()
