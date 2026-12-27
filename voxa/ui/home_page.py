"""Home: what the dictation shortcut does, the shortcuts still to try, and the history."""
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QPainter, QPaintEvent, QResizeEvent
from PySide6.QtWidgets import QWidget

from voxa.store import Store
from voxa.types import Entry, Mode, Settings
from voxa.ui import theme
from voxa.ui.flex import Flex
from voxa.ui.page import BATCH, Page
from voxa.ui.services import Services
from voxa.ui.text import Lines, Text
from voxa.ui.toast import Toast
from voxa.ui.widgets import Empty, Field, Group, IconButton, Keys, Panel, Row, Section, Segments, clear, column

MODE_NAMES = {Mode.DICTATE: "Dictate", Mode.PROMPT: "Prompt", Mode.WRITE: "Write", Mode.EDIT: "Edit"}
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December")
COPIED_MS = 2000


def day_name(day: date, today: date) -> str:
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    if day.year != today.year:
        return f"{MONTHS[day.month - 1]} {day.day}, {day.year}"
    return f"{DAYS[day.weekday()]}, {MONTHS[day.month - 1]} {day.day}"


def clock_time(moment: datetime) -> str:
    return f"{moment.hour % 12 or 12}:{moment.minute:02} {'AM' if moment.hour < 12 else 'PM'}"


class HistoryRow(Row):
    """One dictation. It draws its own text, because history can be hundreds of rows long."""

    LEFT, TOP, BOTTOM, RIGHT, GAP, BUTTON = 20, 14, 14, 8, 14, 44
    FACT_GAP = 12

    def __init__(self, entry: Entry, copy: Callable[[Entry], None], delete: Callable[[Entry], None]):
        super().__init__()
        self.entry = entry
        self.setObjectName(f"history_{entry.id}")
        facts = (MODE_NAMES[entry.mode], entry.app, clock_time(entry.created.astimezone()))
        self.setAccessibleName(", ".join(facts))
        self.setAccessibleDescription(entry.text)
        self._facts = [Lines(fact, theme.font(14, 400 if index else 600)) for index, fact in enumerate(facts)]
        self._text = Lines(entry.text, theme.font(16))
        self._heights: dict[int, int] = {}
        self.copy_button = IconButton("copy", "Copy", f"history_copy_{entry.id}", parent=self)
        self.copy_button.clicked.connect(lambda: self._copy(copy))
        self.delete_button = IconButton("trash", "Delete", f"history_delete_{entry.id}", parent=self)
        self.delete_button.clicked.connect(lambda: delete(entry))
        policy = self.sizePolicy()
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        if width not in self._heights:
            room = self._room(width)
            words = self._place_facts(room)[1] + 3 + self._text.height(room)
            self._heights = {width: self.TOP + max(words, self.BUTTON) + self.BOTTOM}
        return self._heights[width]

    def sizeHint(self) -> QSize:
        return QSize(400, self.TOP + self.BUTTON + self.BOTTOM)

    def minimumSizeHint(self) -> QSize:
        return QSize(260, self.TOP + self.BUTTON + self.BOTTOM)

    def resizeEvent(self, event: QResizeEvent) -> None:
        self.delete_button.move(self.width() - self.RIGHT - self.BUTTON, self.TOP)
        self.copy_button.move(self.width() - self.RIGHT - 2 * self.BUTTON - self.GAP, self.TOP)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter, now, room = QPainter(self), theme.colors(), self._room(self.width())
        places, height = self._place_facts(room)
        for index, (fact, (left, top)) in enumerate(zip(self._facts, places, strict=True)):
            fact.paint(painter, self.LEFT + left, self.TOP + top, room, now.muted if index else now.ink)
        self._text.paint(painter, self.LEFT, self.TOP + height + 3, room, now.ink)

    def _place_facts(self, room: int) -> tuple[list[tuple[int, int]], int]:
        """Where the mode, app and time go, and how tall they are together. They wrap when there is no room."""
        places, left, top, tall = [], 0, 0, 0
        for fact in self._facts:
            width = fact.natural_width()
            if left and left + width > room:
                left, top = 0, top + tall
            places.append((left, top))
            tall = fact.height(room)
            left += width + self.FACT_GAP
        return places, top + tall

    def _room(self, width: int) -> int:
        return max(1, width - self.LEFT - 2 * self.GAP - 2 * self.BUTTON - self.RIGHT)

    def _copy(self, copy: Callable[[Entry], None]) -> None:
        copy(self.entry)
        self.copy_button.set_icon("check")
        QTimer.singleShot(COPIED_MS, self.copy_button, lambda: self.copy_button.set_icon("copy"))


class ShortcutHints(Panel):
    """The shortcuts that have not been used yet."""

    def __init__(self):
        super().__init__()
        self.setObjectName("shortcut_hints")
        self._flex = Flex(self, gap=32, line_gap=20, align=Qt.AlignmentFlag.AlignTop)
        self._flex.setContentsMargins(24, 22, 24, 22)
        self._shown: list[tuple[str, tuple[str, ...]]] | None = None

    def show_unused(self, settings: Settings) -> None:
        hints = [("Dictate", settings.dictate_keys)] if not settings.used_dictate else []
        hints += [("Write or edit", settings.write_keys)] if not settings.used_write else []
        if hints != self._shown:
            self._shown = hints
            clear(self._flex)
            for name, keys in hints:
                self._flex.add(self._hint(name, keys), 240, 1).show()
        self.setVisible(bool(hints))

    def _hint(self, name: str, keys: tuple[str, ...]) -> QWidget:
        hint = QWidget()
        layout = column(hint, 10)
        layout.addWidget(Text(name, 16, 600))
        layout.addWidget(Keys(keys))
        return hint


class HomePage(Page):
    def __init__(self, store: Store, services: Services, toast: Toast):
        self._modes = Segments(
            "What the dictation shortcut does",
            [("mode_dictate", "Dictate", False), ("mode_prompt", "Prompt", True)],
            lambda prompt: store.update_settings(prompt_mode=prompt),
        )
        super().__init__("History", self._modes)
        self._store, self._services, self._toast = store, services, toast
        self._days: list[tuple[str, list[Entry]]] | None = None  # what is on the screen, to skip needless work
        self._rows: dict[int, HistoryRow] = {}
        self._hints = ShortcutHints()
        self._search = Field("history_search", "Search history", "Search", icon="search")
        self._search.textChanged.connect(lambda _: self._show_history(from_top=True))
        self._history = QWidget()
        self._groups = column(self._history, 26)
        self._no_match = Empty("No matches", "Try another word.")
        self._nothing = Empty("Nothing dictated yet", "Your dictations will show up here.")
        for widget in (self._hints, self._search, self._history, self._no_match, self._nothing):
            self.body.addWidget(widget)

    def refresh(self) -> None:
        settings = self._store.settings()
        self._modes.pick(settings.prompt_mode)
        self._hints.show_unused(settings)
        self._show_history()

    def leave(self) -> None:
        if self.built > 2 * BATCH:  # drop a long list, so the hidden page costs nothing
            self._rebuild(BATCH)

    def _show_history(self, from_top: bool = False) -> None:
        query = self._search.text().strip()
        found = self._store.history(query)
        any_history = bool(found) or bool(query and self._store.history())
        self._search.setVisible(any_history)
        self._no_match.setVisible(any_history and not found)
        self._nothing.setVisible(not any_history)
        self._history.setVisible(bool(found))
        days = _by_day(found)
        if days != self._days:
            self._days = days
            self._rebuild(BATCH if from_top else max(BATCH, self.built + 1))

    def _rebuild(self, at_least: int) -> None:
        self._rows = {}
        clear(self._groups)
        self.build(self._add_rows(), at_least)

    def _add_rows(self) -> Iterator[Callable[[], None]]:
        for name, entries in self._days or []:
            group = Group()
            self._groups.addWidget(Section(name, group))
            for entry in entries:
                yield lambda group=group, entry=entry: self._add_row(group, entry)

    def _add_row(self, group: Group, entry: Entry) -> None:
        self._rows[entry.id] = group.add(HistoryRow(entry, self._copy, self._delete))

    def _copy(self, entry: Entry) -> None:
        self._services.copy_text(entry.text)

    def _delete(self, entry: Entry) -> None:
        with_keyboard = self._rows[entry.id].delete_button.hasFocus()
        order = list(self._rows)
        place = order.index(entry.id)
        self._store.delete_entry(entry.id)
        self._show_history()
        self._toast.offer("Deleted", lambda: self._restore([entry]))
        neighbours = [entry_id for entry_id in order[place + 1:] + order[:place][::-1] if entry_id in self._rows]
        if with_keyboard and neighbours:  # so the keyboard stays in the list
            self._rows[neighbours[0]].delete_button.setFocus(Qt.FocusReason.TabFocusReason)

    def _restore(self, entries: list[Entry]) -> None:
        self._store.restore_entries(entries)
        self._show_history()


def _by_day(entries: list[Entry]) -> list[tuple[str, list[Entry]]]:
    today = datetime.now().astimezone().date()
    days: list[tuple[str, list[Entry]]] = []
    for entry in entries:
        name = day_name(entry.created.astimezone().date(), today)
        if not days or days[-1][0] != name:
            days.append((name, []))
        days[-1][1].append(entry)
    return days
