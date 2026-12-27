"""Dictionary: the names and terms Voxa should spell the user's way."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from voxa.store import Store
from voxa.types import VoxaError
from voxa.ui.page import BATCH, Page
from voxa.ui.text import Text
from voxa.ui.toast import Toast
from voxa.ui.widgets import Button, Empty, Field, Group, IconButton, Row, clear, column, line


class WordRow(Row):
    def __init__(self, word: str, delete):
        super().__init__()
        layout = line(self, 14, (20, 6, 8, 6))
        layout.addWidget(Text(word, 16, 500), 1)
        self.delete_button = IconButton("trash", f"Delete {word}", f"word_remove_{word}", hint="Delete")
        self.delete_button.clicked.connect(lambda: delete(word))
        layout.addWidget(self.delete_button)


class DictionaryPage(Page):
    def __init__(self, store: Store, toast: Toast):
        super().__init__("Dictionary")
        self._store, self._toast = store, toast
        self._shown: list[str] | None = None
        self._rows: dict[str, WordRow] = {}
        self._list = QWidget()
        self._list_layout = column(self._list)
        self._empty = Empty("No words yet", "Add a name Voxa keeps misspelling.")
        for widget in (self._form(), self._list, self._empty):
            self.body.addWidget(widget)

    def refresh(self) -> None:
        words = self._store.words()
        self._list.setVisible(bool(words))
        self._empty.setVisible(not words)
        if words == self._shown:
            return
        self._shown = words
        self._rows = {}
        clear(self._list_layout)
        group = Group()
        self._list_layout.addWidget(group)
        self.build((lambda word=word: self._add_row(group, word) for word in words), max(BATCH, self.built + 1))

    def leave(self) -> None:
        self._error.hide()

    def _form(self) -> QWidget:
        form = QWidget()
        layout = column(form, 12)
        self._word = Field("word_input", "New word", "Add a name or term")
        self._word.returnPressed.connect(self._add)
        self._word.textEdited.connect(lambda _: self._error.hide())
        add = Button("Add", "word_add", "main")
        add.clicked.connect(self._add)
        top = line(gap=10)
        top.addWidget(self._word, 1)
        top.addWidget(add)
        self._error = Text(weight=500)
        self._error.setObjectName("word_error")
        self._error.hide()
        layout.addLayout(top)
        layout.addWidget(self._error)
        return form

    def _add_row(self, group: Group, word: str) -> None:
        self._rows[word] = group.add(WordRow(word, self._delete))

    def _add(self) -> None:
        try:
            self._store.add_word(self._word.text().strip())
        except VoxaError as problem:
            self._error.setText(str(problem))
            self._error.show()
        else:
            self._word.clear()
            self._error.hide()
            self.refresh()
        self._word.setFocus(Qt.FocusReason.OtherFocusReason)

    def _delete(self, word: str) -> None:
        self._store.remove_word(word)
        self.refresh()
        self._toast.offer("Deleted", lambda: self._restore(word))

    def _restore(self, word: str) -> None:
        try:
            self._store.add_word(word)
        except VoxaError:
            pass  # the user already added it again
        self.refresh()
