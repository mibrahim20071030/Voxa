"""The first launch: pick a microphone, then try each shortcut once."""
from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QCloseEvent, QColor, QPainter, QPaintEvent, QResizeEvent, QTextOption
from PySide6.QtWidgets import QFrame, QSizePolicy, QTextEdit, QWidget

from voxa.store import Store
from voxa.ui import icons, theme
from voxa.ui.main_window import fit_to_screen
from voxa.ui.page import Scroller, side_margin
from voxa.ui.services import Services
from voxa.ui.settings_page import microphone_choices
from voxa.ui.sidebar import Brand
from voxa.ui.text import Text
from voxa.ui.widgets import Button, Choice, Keys, Meter, Panel, Wave, column, fill, line, outline, painter_for

TITLES = ("Say something", "Dictate", "Ask for something")
HINTS = {1: "Press the keys, talk, then press them again", 2: 'Press the keys and say "write a thank you note to Sam"'}
START_SIZE, SMALLEST = (960, 720), (480, 480)
WIDEST = 560


class Steps(QWidget):
    """Three bars that show how far setup is."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(6)
        self.show_step(0)

    def show_step(self, step: int) -> None:
        self._step = step
        self.setAccessibleName(f"Step {step + 1} of {len(TITLES)}")
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, wide = painter_for(self), (self.width() - 8 * (len(TITLES) - 1)) / len(TITLES)
        for index in range(len(TITLES)):
            color = theme.ACCENT if index <= self._step else theme.colors().rule
            fill(painter, QRectF(index * (wide + 8), 0, wide, 6), color, 3)


class PracticeBox(QTextEdit):
    """An ordinary text box, so Voxa pastes here exactly as it does in any other app."""

    SIDE, TOP, LOWEST = 20, 18, 104

    def __init__(self, hint: str):
        super().__init__()
        self._hint = hint
        self.setAccessibleName(hint)
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFont(theme.font(17))
        self._dress()
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.LOWEST)
        self.document().setDocumentMargin(0)
        self.document().setDefaultTextOption(QTextOption(Qt.AlignmentFlag.AlignHCenter))
        self.document().documentLayout().documentSizeChanged.connect(lambda _: self._center())
        self.textChanged.connect(self._changed)
        self._changed()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._center()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = QPainter(self.viewport()), theme.colors()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.document().isEmpty():
            painter.setFont(self.font())
            painter.setPen(QColor(now.muted))
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._hint)
        painter.end()
        super().paintEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "_hint"):
            self._dress()

    def _dress(self) -> None:
        style = (
            f"QTextEdit {{ background: transparent; border: 0; color: {theme.colors().ink};"
            f" selection-background-color: {theme.ACCENT}; selection-color: {theme.ON_ACCENT}; }}"
        )
        if self.styleSheet() != style:
            self.setStyleSheet(style)

    def _changed(self) -> None:
        self.setCursorWidth(0 if self.document().isEmpty() else 2)  # a blinking line would cross the hint
        self._center()

    def _center(self) -> None:
        """Keep a short text in the middle of the box."""
        spare = self.height() - self.document().size().height()
        top = self.TOP if self.document().isEmpty() else max(self.TOP, int(spare / 2))
        margins = (self.SIDE, top, self.SIDE, self.TOP)
        if self.viewportMargins().top() != top or self.viewportMargins().left() != self.SIDE:
            self.setViewportMargins(*margins)


class PracticeFrame(Panel):
    """The background of the practice box, with an orange edge while the text will land in it."""

    def __init__(self, box: PracticeBox):
        super().__init__("bg", 12)
        self._box = box
        column(self).addWidget(box)
        box.installEventFilter(self)

    def eventFilter(self, watched, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.update()
        return False

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self._box.hasFocus():
            outline(painter_for(self), QRectF(self.rect()), theme.ACCENT, 12, 2)


class SetupWindow(QWidget):
    """Closing the window counts as skipping. `set_level` may be called from any thread, the rest on the main thread."""

    finished = Signal(bool)  # False when skipped
    listening = Signal(bool)  # True while the microphone step is open and wants `set_level`; sent again for a new microphone
    _level_given = Signal(float)

    def __init__(self, store: Store, services: Services):
        super().__init__()
        self._store, self._services = store, services
        self._step, self._done, self._listening = 0, False, False
        settings = store.settings()
        theme.use(settings.theme)
        theme.dress(self)
        self.setWindowTitle("Voxa")
        self.setWindowIcon(icons.app_icon())
        self.setMinimumSize(*SMALLEST)
        self._bodies = [self._microphone_step()]
        self._boxes: dict[int, PracticeBox] = {}
        for step, keys in ((1, settings.dictate_keys), (2, settings.write_keys)):
            self._bodies.append(self._practice_step(step, keys))
        self._scroller = Scroller()
        column(self).addWidget(self._scroller)
        self._outer = column(self._scroller.content)
        self._outer.addWidget(self._head())
        self._outer.addStretch(1)
        self._outer.addWidget(self._middle())
        self._outer.addStretch(1)
        self._outer.addWidget(self._download())
        self._level_given.connect(self._wave.set_level)
        fit_to_screen(self, *START_SIZE)
        self._show_step(0)

    def step(self) -> int:
        """0 microphone, 1 practice dictation, 2 practice write."""
        return self._step

    def set_level(self, level: float) -> None:
        """How loud the microphone is, from 0 to 1. It moves the wave of the first step."""
        self._level_given.emit(level)

    def show_writing_model(self, percent: int) -> None:
        """How much of the writing model is downloaded. The bar at the bottom shows only while that is under way."""
        self._writing.setText(f"Writing model {percent}%")
        self._meter.set_share(percent / 100)
        self._progress.setVisible(percent < 100)

    # The parts of the window

    def _head(self) -> QWidget:
        head = QWidget()
        layout = line(head)
        skip = Button("Skip setup", "setup_skip", "plain", tone="muted")
        skip.clicked.connect(lambda: self._finish(False))
        layout.addWidget(Brand())
        layout.addStretch(1)
        layout.addWidget(skip)
        return head

    def _middle(self) -> QWidget:
        middle = QWidget()
        middle.setMaximumWidth(WIDEST)
        layout = column(middle, 26, (0, 28, 0, 28))
        self._steps = Steps()
        self._title = Text(size=36, weight=700, line=1.1, spacing=-0.02)
        layout.addWidget(self._steps)
        layout.addWidget(self._title)
        for body in self._bodies:
            layout.addWidget(body)
        self._back = Button("Back", "setup_back")
        self._back.clicked.connect(lambda: self._show_step(self._step - 1))
        self._next = Button("Next", "setup_next", "main")
        self._next.clicked.connect(self._go_on)
        buttons = line(gap=12)
        buttons.addWidget(self._back)
        buttons.addStretch(1)
        buttons.addWidget(self._next)
        layout.addLayout(buttons)
        return _centered(middle)

    def _microphone_step(self) -> QWidget:
        panel = Panel(radius=18)
        layout = column(panel, 20, (24, 28, 24, 28))
        self._wave = Wave(34)
        self._microphone = Choice("setup_microphone", "Microphone")
        chosen = self._store.settings().microphone
        self._microphone.show_items(microphone_choices(self._services, chosen), chosen)
        self._microphone.currentIndexChanged.connect(lambda _: self._pick_microphone())
        layout.addWidget(self._wave, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self._microphone, 0, Qt.AlignmentFlag.AlignHCenter)
        return panel

    def _practice_step(self, step: int, keys: tuple[str, ...]) -> QWidget:
        panel = Panel(radius=18)
        layout = column(panel, 26, (26, 34, 26, 26))
        self._boxes[step] = PracticeBox(HINTS[step])
        layout.addWidget(Keys(keys, centered=True))
        layout.addWidget(PracticeFrame(self._boxes[step]))
        return panel

    def _download(self) -> QWidget:
        self._progress = QWidget()
        self._progress.setMaximumWidth(WIDEST)
        layout = column(self._progress, 8)
        self._writing = Text(size=14, weight=500, wrap=False)
        words = line(gap=12)
        words.addWidget(Text("Speech model ready", 14, 500, wrap=False))
        words.addStretch(1)
        words.addWidget(self._writing)
        layout.addLayout(words)
        self._meter = Meter("Writing model download", height=8)
        layout.addWidget(self._meter)
        self._progress.hide()
        return _centered(self._progress)

    # Moving through the steps

    def _show_step(self, step: int) -> None:
        self._step = step
        self._steps.show_step(step)
        self._title.setText(TITLES[step])
        for index, body in enumerate(self._bodies):
            body.setVisible(index == step)
        self._back.setVisible(step > 0)
        self._next.setText("Start using Voxa" if step == len(TITLES) - 1 else "Next")
        self._next.updateGeometry()
        if step in self._boxes:
            self._boxes[step].setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self._next.setFocus(Qt.FocusReason.OtherFocusReason)
        self._listen(self.isVisible() and step == 0)

    def _go_on(self) -> None:
        if self._step == len(TITLES) - 1:
            self._finish(True)
        else:
            self._show_step(self._step + 1)

    def _finish(self, practised: bool) -> None:
        if self._done:
            return
        self._done = True
        used = {"used_dictate": True, "used_write": True} if practised else {}
        self._store.update_settings(setup_done=True, **used)
        self._listen(False)
        self.finished.emit(practised)
        self.close()

    def _pick_microphone(self) -> None:
        self._store.update_settings(microphone=self._microphone.currentData() or "")
        if self._listening:
            self.listening.emit(True)

    def _listen(self, wanted: bool) -> None:
        if wanted:
            self._wave.start()
        else:
            self._wave.stop()
        if wanted != self._listening:
            self._listening = wanted
            self.listening.emit(wanted)

    # What Qt calls

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._listen(self._step == 0)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        if not event.spontaneous():
            self._listen(False)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._finish(False)
        super().closeEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        side = min(40, side_margin(self.width()))
        self._outer.setContentsMargins(side, 28, side, 28)
        super().resizeEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "_scroller"):
            self._scroller.dress_bar()


def _centered(widget: QWidget) -> QWidget:
    """The widget in the middle, as wide as it may be."""
    box = QWidget()
    layout = line(box)
    layout.addStretch(1)
    layout.addWidget(widget, 1_000)
    layout.addStretch(1)
    return box
