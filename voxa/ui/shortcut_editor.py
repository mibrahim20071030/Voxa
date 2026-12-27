"""The Shortcuts part of Settings. New keys are shown first, checked, and saved only when the user says so."""
from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFocusEvent, QKeyEvent, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from voxa.store import Store
from voxa.types import Settings
from voxa.ui import icons, theme
from voxa.ui.key_names import in_order, key_name
from voxa.ui.services import Services
from voxa.ui.text import Text
from voxa.ui.widgets import Button, Control, Group, Keys, Panel, SettingRow, column, fill, line, painter_for

SHORTCUTS = {  # settings field: title, object name
    "dictate_keys": ("Dictate", "shortcut_dictate"),
    "write_keys": ("Write or edit", "shortcut_write"),
}


class ShortcutButton(Control):
    """Shows a shortcut. Clicked, it listens for new keys until `capture` gets them.

    `capture` may be called from any thread; everything else belongs to the main thread.
    """

    captured = Signal(object)  # the new keys
    cancelled = Signal()
    _handed_over = Signal(object)
    _listening = False  # here too, because Qt sends events while the button is still being made

    def __init__(self, title: str, name: str):
        super().__init__("", name)
        self._title, self._keys = title, ()
        self._held: list[str] = []
        self._draft: tuple[str, ...] | None = None  # None = not changing, () = waiting for keys
        self.setToolTip("Change")
        self._caps = Keys(centered=True)
        self._prompt = Text("Press new keys", 15, 600, wrap=False)
        for part in (self._caps, self._prompt):
            part.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._layout = line(self)
        self._layout.addWidget(self._caps, 1, Qt.AlignmentFlag.AlignVCenter)
        self._layout.addWidget(self._prompt, 0, Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self._handed_over.connect(self._take)
        self._redraw()

    def capture(self, keys: tuple[str, ...]) -> None:
        """The key listener calls this with the keys the user pressed. Ignored when not listening."""
        self._handed_over.emit(tuple(keys))

    def show_saved(self, keys: tuple[str, ...]) -> None:
        self._keys, self._draft, self._listening, self._held = keys, None, False, []
        self._redraw()

    def show_draft(self, keys: tuple[str, ...]) -> None:
        self._draft, self._listening = keys, False
        self._redraw()

    def listen(self) -> None:
        self._draft, self._listening, self._held = (), True, []
        self._redraw()

    def is_listening(self) -> bool:
        return self._listening

    def sizeHint(self) -> QSize:
        hint = self._layout.sizeHint()
        return QSize(max(hint.width(), 0 if self._draft is None else 170), max(48, hint.height()))

    def minimumSizeHint(self) -> QSize:
        return QSize(self._layout.minimumSize().width(), 48)

    def event(self, event: QEvent) -> bool:
        """Takes Tab and app shortcuts too, which Qt would otherwise use itself."""
        if self._listening and event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        if self._listening and self._held and event.type() == QEvent.Type.KeyPress:
            self.keyPressEvent(event)
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._listening:
            super().keyPressEvent(event)
            return
        event.accept()
        name = key_name(event)
        if name == "Esc":
            self.cancelled.emit()
        elif name and not event.isAutoRepeat() and name not in self._held:
            self._held.append(name)
            self._draft = in_order(self._held)
            self._redraw()

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if not self._listening:
            super().keyReleaseEvent(event)
            return
        event.accept()
        if self._held and not event.isAutoRepeat():
            self.capture(in_order(self._held))

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        if self._held:  # the keys come up in another window, so start again
            self.listen()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now, box = painter_for(self), theme.colors(), QRectF(self.rect())
        if self._draft is None:
            if self.hot():
                fill(painter, box, now.soft, 12)
            icon = QRectF(self.width() - 26, (self.height() - 18) / 2, 18, 18)
            icons.paint_icon(painter, "edit", icon, now.ink if self.hot() else now.muted)
            return
        pen = QPen(QColor(theme.ACCENT), 2)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        pen.setDashPattern([3, 2])
        painter.setPen(pen)
        painter.setBrush(QColor(now.bg))
        painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), 11, 11)

    def _take(self, keys: tuple[str, ...]) -> None:
        if self._listening:
            self._held = []
            self._draft = keys
            self._redraw()
            self.captured.emit(keys)

    def _redraw(self) -> None:
        shown = self._keys if self._draft is None else self._draft
        self._caps.show_keys(shown)
        self._caps.setVisible(bool(shown))
        self._prompt.setVisible(not shown)
        if self._draft is None:
            self._layout.setContentsMargins(8, 6, 8 + 18 + 6, 6)
            self.setAccessibleName(f"Change the {self._title} shortcut")
        else:
            self._layout.setContentsMargins(14, 6, 14, 6)
            self.setAccessibleName(" + ".join(shown) or "Press new keys")
        self.updateGeometry()
        self.update()


class Problem(Panel):
    """Why the new keys cannot be saved."""

    def __init__(self):
        super().__init__(radius=10)
        self._text = Text(weight=500)
        column(self, margins=(14, 10, 14, 10)).addWidget(self._text)
        self.hide()

    def show_text(self, text: str) -> None:
        self._text.setText(text)
        self.setVisible(bool(text))


class DraftRow(SettingRow):
    """A row where a change is shown, then saved or cancelled."""

    save = Signal()
    cancel = Signal()

    def __init__(self, title: str, control: QWidget, basis: int = 200):
        self._control = control
        self._save, self._cancel = Button("Save", "shortcut_save", "main"), Button("Cancel", "shortcut_cancel")
        self._problem = Problem()
        super().__init__(title, "", control, self._save, self._cancel, basis=basis)
        self.flex.add(self._problem, 10_000, 1)  # always on a line of its own
        self._save.clicked.connect(self.save)
        self._cancel.clicked.connect(self.cancel)
        self.show_buttons(cancel=False, save=False)

    def show_buttons(self, cancel: bool, save: bool, problem: str = "") -> None:
        self._save.setVisible(save)
        self._cancel.setVisible(cancel)
        self._problem.show_text(problem)


class ShortcutSettings(QObject):
    """The two shortcuts and the reset button. Only one change is open at a time."""

    listening = Signal(bool)  # True while a button waits for keys, so that Voxa's own shortcuts can pause

    def __init__(self, store: Store, services: Services, group: Group):
        super().__init__(group)
        self._store, self._services = store, services
        self._changes: dict[str, tuple[str, ...]] = {}  # what Save would store
        self._was_listening = False
        self._buttons: dict[str, ShortcutButton] = {}
        self._rows: dict[str, DraftRow] = {}
        for field, (title, name) in SHORTCUTS.items():
            self._buttons[field] = button = ShortcutButton(title, name)
            self._rows[field] = row = group.add(DraftRow(title, button))
            button.clicked.connect(lambda _=False, field=field: self._listen(field))
            button.captured.connect(lambda keys, field=field: self._check(field, keys))
            button.cancelled.connect(self._cancel)
            row.save.connect(self._save)
            row.cancel.connect(self._cancel)
        self._reset = Button("Reset", "shortcut_reset")
        self._reset.clicked.connect(self._fill_in_defaults)
        self._reset_row = group.add(DraftRow("Default shortcuts", self._reset))
        self._reset_row.save.connect(self._save)
        self._reset_row.cancel.connect(self._cancel)

    def refresh(self) -> None:
        if not self._changes and not self._was_listening:  # leave a change that is under way alone
            self.show_saved()

    def show_saved(self) -> None:
        """Drop any change under way and show what is stored."""
        settings = self._store.settings()
        self._changes = {}
        for field, button in self._buttons.items():
            button.show_saved(getattr(settings, field))
            self._rows[field].show_buttons(cancel=False, save=False)
            self._leave_room(field, for_pencil=True)
        self._reset_row.show_buttons(cancel=False, save=False)
        self._reset.show()
        self._reset.setEnabled(bool(_not_default(settings)))
        self._tell(False)

    def _listen(self, field: str) -> None:
        if self._buttons[field].is_listening():
            return
        self.show_saved()
        self._buttons[field].listen()
        self._buttons[field].setFocus(Qt.FocusReason.OtherFocusReason)
        self._rows[field].show_buttons(cancel=True, save=False)
        self._leave_room(field, for_pencil=False)
        self._tell(True)

    def _check(self, field: str, keys: tuple[str, ...]) -> None:
        other = next(name for name in SHORTCUTS if name != field)
        problem = self._services.shortcut_problem(keys, getattr(self._store.settings(), other))
        self._changes = {} if problem else {field: keys}
        self._rows[field].show_buttons(cancel=True, save=not problem, problem=problem)

    def _fill_in_defaults(self) -> None:
        self.show_saved()
        self._changes = _not_default(self._store.settings())
        for field, keys in self._changes.items():
            self._buttons[field].show_draft(keys)
            self._leave_room(field, for_pencil=False)
        standard = Settings()
        problem = (self._services.shortcut_problem(standard.dictate_keys, standard.write_keys)
                   or self._services.shortcut_problem(standard.write_keys, standard.dictate_keys))
        self._reset.hide()
        self._reset_row.show_buttons(cancel=True, save=not problem, problem=problem)

    def _save(self) -> None:
        if self._changes:
            self._store.update_settings(**self._changes)
            self._services.shortcuts_changed()
        self.show_saved()

    def _cancel(self) -> None:
        self.show_saved()

    def _leave_room(self, field: str, for_pencil: bool) -> None:
        """The pencil button has its own space at the right, so its row needs less."""
        self._rows[field].flex.setContentsMargins(20, 14, 12 if for_pencil else 20, 14)

    def _tell(self, listening: bool) -> None:
        if listening != self._was_listening:
            self._was_listening = listening
            self.listening.emit(listening)


def _not_default(settings: Settings) -> dict[str, tuple[str, ...]]:
    """The default keys of each shortcut that is set to something else."""
    standard = Settings()
    return {
        field: getattr(standard, field) for field in SHORTCUTS if getattr(settings, field) != getattr(standard, field)
    }
