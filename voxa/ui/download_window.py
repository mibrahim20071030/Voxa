"""The first launch, before setup: how far the downloads of the speech and writing models are."""
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QCloseEvent, QResizeEvent
from PySide6.QtWidgets import QHBoxLayout, QWidget

from voxa.downloads import size_text
from voxa.store import Store
from voxa.ui import icons, theme
from voxa.ui.main_window import fit_to_screen
from voxa.ui.page import Scroller, side_margin
from voxa.ui.sidebar import Brand
from voxa.ui.text import Text
from voxa.ui.widgets import Button, Meter, Panel, column, line

TITLE = "Getting Voxa ready"
NAMES = {"speech": "Speech model", "writing": "Writing model"}
START_SIZE, SMALLEST = (720, 560), (480, 480)
WIDEST = 560


class _Download(QWidget):
    """One model: its name, how far it is, a bar, and what went wrong."""

    def __init__(self, part: str):
        super().__init__()
        self.setObjectName(f"download_{part}")
        self._amount = Text("Waiting", 15, tone="muted", wrap=False)
        self._meter = Meter(f"{NAMES[part]} download", height=8)
        self.problem = Text(size=15, weight=600)
        self.problem.setObjectName(f"download_problem_{part}")
        self.problem.hide()
        words = line(gap=12)
        words.addWidget(Text(NAMES[part], 16, 600, wrap=False))
        words.addStretch(1)
        words.addWidget(self._amount)
        layout = column(self, 10)
        layout.addLayout(words)
        layout.addWidget(self._meter)
        layout.addWidget(self.problem)

    def show_progress(self, done: int, total: int) -> None:
        self._show(f"{size_text(done)} of {size_text(total)}", done / total if total else 0)

    def show_ready(self) -> None:
        self._show("Ready", 1)

    def show_problem(self, message: str) -> None:
        self._amount.setText("Stopped")
        self.problem.setText(message)
        self.problem.show()

    def _show(self, amount: str, share: float) -> None:
        if amount != self._amount.text():
            self._amount.setText(amount)
        self._meter.set_share(share)
        self.problem.hide()


class DownloadWindow(QWidget):
    """`parts` holds what still has to come: "speech", "writing" or both. Voxa can be used as soon as speech is ready.

    `app.py` does the downloading. Closing the window never stops it. Call everything on the main thread.
    """

    retried = Signal()
    left = Signal(bool)  # True for the button "Open Voxa", False when the window was closed

    def __init__(self, store: Store, parts: tuple[str, ...]):
        super().__init__()
        theme.use(store.settings().theme)
        theme.dress(self)
        self.setWindowTitle("Voxa")
        self.setWindowIcon(icons.app_icon())
        self.setMinimumSize(*SMALLEST)
        self._rows = {part: _Download(part) for part in parts}
        self._retry = Button("Try again", "download_retry", "main")
        self._open = Button("Open Voxa", "download_open")
        self._retry.clicked.connect(self.retried)
        self._open.clicked.connect(lambda: self.left.emit(True))
        self._scroller = Scroller()
        column(self).addWidget(self._scroller)
        self._outer = column(self._scroller.content)
        self._outer.addWidget(Brand())
        self._outer.addStretch(1)
        self._outer.addLayout(self._middle())
        self._outer.addStretch(1)
        self._retry.hide()
        self._open.setVisible("speech" not in parts)
        fit_to_screen(self, *START_SIZE)

    def show_progress(self, part: str, done: int, total: int) -> None:
        if part in self._rows:
            self._rows[part].show_progress(done, total)
            self._retry.hide()

    def show_ready(self, part: str) -> None:
        self._rows[part].show_ready()
        if part == "speech":
            self._open.show()

    def show_problem(self, part: str, message: str) -> None:
        self._rows[part].show_problem(message)
        self._retry.show()
        self._retry.setFocus(Qt.FocusReason.OtherFocusReason)

    def _middle(self) -> QHBoxLayout:
        middle = QWidget()
        middle.setMaximumWidth(WIDEST)
        panel = Panel("bg")
        rows = column(panel, 30)
        for row in self._rows.values():
            rows.addWidget(row)
        layout = column(middle, 28, (0, 28, 0, 28))
        layout.addWidget(Text(TITLE, 36, 700, line=1.1, spacing=-0.02))
        layout.addWidget(panel)
        buttons = line(gap=12)
        buttons.addWidget(self._retry)
        buttons.addWidget(self._open)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        centered = line()
        centered.addStretch(1)
        centered.addWidget(middle, 1_000)  # as wide as it may be
        centered.addStretch(1)
        return centered

    # What Qt calls

    def closeEvent(self, event: QCloseEvent) -> None:
        super().closeEvent(event)
        self.left.emit(False)

    def resizeEvent(self, event: QResizeEvent) -> None:
        side = min(40, side_margin(self.width()))
        self._outer.setContentsMargins(side, 28, side, 28)
        super().resizeEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "_scroller"):
            self._scroller.dress_bar()
