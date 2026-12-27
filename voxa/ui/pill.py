"""The small dark pill that shows Voxa is recording, working, or could not do something."""
from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QPaintEvent, QScreen
from PySide6.QtWidgets import QWidget

from voxa.types import Mode, Phase, State
from voxa.ui import icons, theme
from voxa.ui.text import Text
from voxa.ui.widgets import Control, Wave, fill, line, outline, paint_shadow, painter_for

MODES = {Mode.DICTATE: "Dictate", Mode.PROMPT: "Prompt", Mode.WRITE: "Write", Mode.EDIT: "Edit"}
SHADOW = 24  # room around the pill for its shadow
FROM_BOTTOM = 34
HEIGHT = 52
WIDEST_TEXT = 520
MESSAGE_MS = {Phase.COPIED: 6000, Phase.FAILED: 8000}  # a message with nothing left to do goes away by itself


def label(state: State) -> str:
    if state.phase == Phase.RECORDING:
        return MODES.get(state.mode, "Dictate")
    if state.phase == Phase.WORKING:
        return "Working"
    if state.phase == Phase.COPIED:
        return "Copied. Press Ctrl + V"
    return state.message


class _CancelButton(Control):
    def __init__(self):
        super().__init__("", "pill_cancel")
        self.setAccessibleName("Cancel recording")
        self.setToolTip("Cancel (Esc)")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def sizeHint(self) -> QSize:
        return QSize(36, 36)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = painter_for(self)
        fill(painter, QRectF(self.rect()), theme.FLOATING_HOVER if self.hot() else theme.FLOATING_SOFT, 18)
        icons.paint_icon(painter, "x", QRectF(11, 11, 14, 14), theme.WHITE)


class Pill(QWidget):
    """`show_state` and `set_level` may be called from any thread. Everything else belongs to the main thread."""

    cancelled = Signal()
    _state_given = Signal(object)
    _level_given = Signal(float)

    def __init__(self):
        flags = Qt.WindowType
        super().__init__(None, flags.Tool | flags.FramelessWindowHint | flags.WindowStaysOnTopHint
                         | flags.WindowDoesNotAcceptFocus | flags.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle("Voxa")
        self._phase = Phase.IDLE
        self._screen: QScreen | None = None
        self._label = Text(size=16, weight=600, tone=theme.WHITE)
        self._label.setObjectName("pill_label")
        self._wave = Wave()
        self._cancel = _CancelButton()
        self._cancel.clicked.connect(self.cancelled)
        self._layout = line(self, 16)
        for part in (self._label, self._wave, self._cancel):
            self._layout.addWidget(part, 0, Qt.AlignmentFlag.AlignVCenter)
        self._goes_away = QTimer(self, singleShot=True)
        self._goes_away.timeout.connect(self.hide)
        self._state_given.connect(self._show_state)
        self._level_given.connect(self._show_level)

    def show_state(self, state: State) -> None:
        self._state_given.emit(state)

    def set_level(self, level: float) -> None:
        """How loud the microphone is, from 0 to 1."""
        self._level_given.emit(level)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = painter_for(self)
        box = QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
        radius = min(HEIGHT, box.height()) / 2
        if not box.contains(QRectF(event.rect())):  # the wave redraws only itself
            paint_shadow(painter, box, radius, 0.45)
        fill(painter, box, theme.FLOATING, radius)
        outline(painter, box, theme.FLOATING_EDGE, radius)

    def _show_state(self, state: State) -> None:
        self._goes_away.stop()
        self._phase = state.phase
        recording = state.phase == Phase.RECORDING
        if not recording:
            self._wave.stop()
        if state.phase == Phase.IDLE or not label(state):
            self.hide()
            return
        self._go_to_screen()
        self._wave.setVisible(recording)
        self._cancel.setVisible(recording)
        self._write(label(state), 8 if recording else 24)
        self._place()
        self.show()
        if recording:
            self._wave.start()
        if state.phase in MESSAGE_MS:
            self._goes_away.start(MESSAGE_MS[state.phase])

    def _show_level(self, level: float) -> None:
        if self._phase == Phase.RECORDING:
            self._wave.set_level(level)

    def _write(self, text: str, right: int) -> None:
        self._label.setText(text)
        width = min(WIDEST_TEXT, self._label.sizeHint().width(), self._user_screen().availableSize().width() - 120)
        self._label.setFixedSize(width, self._label.heightForWidth(width))
        inner = max(HEIGHT, self._label.height() + 24)
        self._layout.setContentsMargins(SHADOW + 24, SHADOW, SHADOW + right, SHADOW)
        self._layout.activate()
        self.setFixedSize(self._layout.sizeHint().width(), inner + 2 * SHADOW)

    def _go_to_screen(self) -> None:
        """Move to the right screen before the size is set.

        Windows changes the size of a window that comes to a screen with another scaling, so a size set earlier is lost.
        """
        if not self.isVisible():
            self.winId()  # makes the real window, so that it can move while it is hidden
            self.setScreen(self._user_screen())
            self.move(self._user_screen().availableGeometry().center())

    def _place(self) -> None:
        room = self._user_screen().availableGeometry()
        self.move(room.center().x() - self.width() // 2, room.bottom() + 1 - FROM_BOTTOM - self.height() + SHADOW)

    def _user_screen(self) -> QScreen:
        """The screen the mouse was on when the pill appeared. It stays there until it goes away."""
        if self._screen is None or not self.isVisible():
            self._screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        return self._screen


