"""Snippets: short spoken phrases that paste a longer text."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QWidget

from voxa.store import Store
from voxa.types import Snippet, VoxaError
from voxa.ui.flex import Flex
from voxa.ui.page import BATCH, Page
from voxa.ui.text import Text
from voxa.ui.toast import Toast
from voxa.ui.widgets import Button, Empty, Field, Group, IconButton, Row, clear, column, line


class SnippetRow(Row):
    def __init__(self, snippet: Snippet, edit, delete):
        super().__init__()
        layout = line(self, 4, (20, 12, 8, 12))
        words = QWidget()
        text = column(words)
        text.addWidget(Text(snippet.say, 16, 600))
        text.addWidget(Text(snippet.paste, tone="muted"))
        layout.addWidget(words, 1)
        change = IconButton("edit", f"Edit {snippet.say}", f"snippet_edit_{snippet.say}", hint="Edit")
        change.clicked.connect(lambda: edit(snippet))
        remove = IconButton("trash", f"Delete {snippet.say}", f"snippet_remove_{snippet.say}", hint="Delete")
        remove.clicked.connect(lambda: delete(snippet))
        layout.addWidget(change)
        layout.addWidget(remove)


def labelled(label: str, field: Field) -> QWidget:
    """A text box with its name above it."""
    box = QWidget()
    layout = column(box, 6)
    name = Text(label, weight=600)
    name.setBuddy(field)
    layout.addWidget(name)
    layout.addWidget(field)
    return box


class SnippetsPage(Page):
    def __init__(self, store: Store, toast: Toast):
        super().__init__("Snippets")
        self._store, self._toast = store, toast
        self._shown: list[Snippet] | None = None
        self._editing: Snippet | None = None
        self._list = QWidget()
        self._list_layout = column(self._list)
        self._empty = Empty("No snippets yet", "Add a short phrase and the full text it should paste.")
        for widget in (self._form(), self._list, self._empty):
            self.body.addWidget(widget)

    def refresh(self) -> None:
        snippets = self._store.snippets()
        self._list.setVisible(bool(snippets))
        self._empty.setVisible(not snippets)
        if snippets == self._shown:
            return
        self._shown = snippets
        clear(self._list_layout)
        group = Group()
        self._list_layout.addWidget(group)
        rows = (lambda one=one: group.add(SnippetRow(one, self._edit, self._delete)) for one in snippets)
        self.build(rows, max(BATCH, self.built + 1))

    def leave(self) -> None:
        self._error.hide()
        if self._editing:
            self._start_over()

    def _form(self) -> QWidget:
        form = QWidget()
        layout = column(form, 12)
        self._say = Field("snippet_say", "When I say", "run the checks")
        self._paste = Field("snippet_paste", "Paste", "Run all the checks and show me the output.")
        self._save_button = Button("Add", "snippet_save", "main")
        self._save_button.clicked.connect(self._save)
        fields = QWidget()
        flex = Flex(fields, gap=12, align=Qt.AlignmentFlag.AlignBottom)
        flex.add(labelled("When I say", self._say), 180, 1)
        flex.add(labelled("Paste", self._paste), 260, 2)
        flex.add(self._save_button)
        for field in (self._say, self._paste):
            field.returnPressed.connect(self._save)
            field.textEdited.connect(lambda _: self._error.hide())
        self._error = Text(weight=500)
        self._error.setObjectName("snippet_error")
        self._error.hide()
        layout.addWidget(fields)
        layout.addWidget(self._error)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), form, self._stop_editing, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        return form

    def _edit(self, snippet: Snippet) -> None:
        self._editing = snippet
        self._say.setText(snippet.say)
        self._paste.setText(snippet.paste)
        self._save_button.setText("Save")
        self._save_button.updateGeometry()
        self._error.hide()
        self.verticalScrollBar().setValue(0)
        self._say.setFocus(Qt.FocusReason.OtherFocusReason)

    def _stop_editing(self) -> None:
        if self._editing:
            self._start_over()

    def _start_over(self) -> None:
        self._editing = None
        self._say.clear()
        self._paste.clear()
        self._save_button.setText("Add")
        self._save_button.updateGeometry()

    def _save(self) -> None:
        snippet = Snippet(self._say.text().strip(), self._paste.text().strip())
        try:
            self._store.save_snippet(snippet, replaces=self._editing.say if self._editing else None)
        except VoxaError as problem:
            self._error.setText(str(problem))
            self._error.show()
            return
        self._error.hide()
        self._start_over()
        self.refresh()
        self._say.setFocus(Qt.FocusReason.OtherFocusReason)

    def _delete(self, snippet: Snippet) -> None:
        self._store.remove_snippet(snippet.say)
        if self._editing == snippet:
            self._start_over()
        self.refresh()
        self._toast.offer("Deleted", lambda: self._restore(snippet))

    def _restore(self, snippet: Snippet) -> None:
        try:
            self._store.save_snippet(snippet)
        except VoxaError:
            pass  # the user already added that phrase again
        self.refresh()
