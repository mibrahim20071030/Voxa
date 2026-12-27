"""What every page of the main window shares: scrolling, margins that fit the window, and long lists built bit by bit."""
from collections.abc import Callable, Iterator
from itertools import islice

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QFrame, QScrollArea, QWidget

from voxa.ui import theme
from voxa.ui.flex import Flex
from voxa.ui.focus import FocusRing
from voxa.ui.text import Text
from voxa.ui.widgets import column

WIDEST = 880
TOP, BOTTOM = 34, 96
BATCH = 30  # rows built at a time
AHEAD = 800  # build more when this many pixels are left below


def side_margin(window_width: int) -> int:
    return round(min(52, max(16, window_width * 0.04)))


class Scroller(QScrollArea):
    """A scrolling area without a frame. Its content always has the width of the area."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.verticalScrollBar().setSingleStep(24)
        self.content = QWidget()
        self.setWidget(self.content)
        self.viewport().setAutoFillBackground(False)
        self.content.setAutoFillBackground(False)
        self._ring = FocusRing(self.content)
        self._bar_colors = ""
        self.dress_bar()

    def dress_bar(self) -> None:
        now = theme.colors()
        style = (
            "QScrollBar:vertical { background: transparent; width: 12px; margin: 0; }"
            f"QScrollBar::handle:vertical {{ background: {now.key}; border-radius: 3px; min-height: 40px; margin: 3px; }}"
            f"QScrollBar::handle:vertical:hover {{ background: {now.field}; }}"
            "QScrollBar::add-line, QScrollBar::sub-line { height: 0; } QScrollBar::add-page, QScrollBar::sub-page { background: none; }"
        )
        if style != self._bar_colors:
            self._bar_colors = style
            self.verticalScrollBar().setStyleSheet(style)


class Page(Scroller):
    """One page. A subclass adds widgets to `self.body` and reads the store in `refresh`."""

    def __init__(self, title: str, aside: QWidget | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._outer = column(self.content)
        inner = QWidget()
        self.body = column(inner, 26)
        self._outer.addWidget(inner)
        self._outer.addStretch(1)  # spare room stays at the bottom
        self._waiting: Iterator[Callable[[], None]] = iter(())
        self.built = 0
        head = QWidget()
        flex = Flex(head, gap=14)
        flex.add(Text(title, 30, 700, line=1.15, spacing=-0.02, wrap=False), grow=1)
        if aside:
            flex.add(aside)
        self.body.addWidget(head)
        self.verticalScrollBar().valueChanged.connect(lambda _: self._build_ahead())
        self.verticalScrollBar().rangeChanged.connect(lambda *_: QTimer.singleShot(0, self, self._build_ahead))

    def refresh(self) -> None:
        """Read the store again. Called each time the page opens, and after a dictation."""

    def leave(self) -> None:
        """The user went to another page or closed the window."""

    def resizeEvent(self, event: QResizeEvent) -> None:
        room = self.viewport().width()
        side = side_margin(self.window().width())
        side = max(side, (room - WIDEST) // 2)
        self._outer.setContentsMargins(side, TOP, side, BOTTOM)
        super().resizeEvent(event)

    # Long lists

    def build(self, rows: Iterator[Callable[[], None]], at_least: int = BATCH) -> None:
        """Start a list. Each item of `rows` adds one row when called; more are built as the user scrolls down."""
        self._waiting = rows
        self.built = 0
        self._build_more(at_least)

    def _build_more(self, count: int) -> None:
        for add_row in islice(self._waiting, count):
            add_row()
            self.built += 1

    def _build_ahead(self) -> None:
        bar = self.verticalScrollBar()
        if self.isVisible() and bar.maximum() - bar.value() < AHEAD:
            self._build_more(BATCH)


