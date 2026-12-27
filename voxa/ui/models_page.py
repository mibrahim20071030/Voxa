"""Models: which language model writes, and the user's own keys for the cloud ones."""
from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPaintEvent
from PySide6.QtWidgets import QLineEdit, QSizePolicy, QWidget

from voxa.store import Store
from voxa.types import VoxaError
from voxa.ui import icons, theme
from voxa.ui.flex import Flex
from voxa.ui.page import Page
from voxa.ui.services import Services
from voxa.ui.snippets_page import labelled
from voxa.ui.text import Text, text_width
from voxa.ui.widgets import (
    Button,
    Control,
    Disclosure,
    Field,
    Group,
    Section,
    SettingRow,
    column,
    fill,
    outline,
    paint_row,
    painter_for,
)

LOCAL = "local"
MODELS = {  # what the store saves: name, about, cost
    LOCAL: ("On this laptop", "Qwen3.5-4B", "Free"),
    "claude": ("Claude", "Your own key", "Pay per use"),
    "gemini": ("Gemini", "Your own key", "Pay per use"),
    "deepseek": ("DeepSeek", "Your own key", "Pay per use"),
}


class ModelButton(Control):
    """One model. The dot marks the model in use, and the background the one whose details are shown."""

    def __init__(self, provider: str):
        name, self._about, self._cost = MODELS[provider]
        super().__init__(name, f"model_{provider}")
        self.setAccessibleDescription(f"{self._about}, {self._cost}")
        self.setCheckable(True)
        self.ring_radius = 14
        self._picked = False
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def show_choice(self, in_use: bool, picked: bool) -> None:
        self.setChecked(in_use)
        self._picked = picked
        self.update()

    def nextCheckState(self) -> None:
        """A click asks for the model. The page decides whether it can be used yet."""

    def sizeHint(self) -> QSize:
        return QSize(280, 71)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = painter_for(self), theme.colors()
        paint_row(self, painter, "picked" if self._picked or self.hot() else "")
        dot = QRectF(20, (self.height() - 22) / 2, 22, 22)
        fill(painter, dot, theme.WHITE if self.isChecked() else now.bg, 11)
        outline(painter, dot, now.deep if self.isChecked() else now.ring, 11, 7 if self.isChecked() else 2)
        cost_font = theme.font(15, 600)
        cost = text_width(self._cost, cost_font)
        words = QRect(58, 0, self.width() - 58 - 16 - cost - 20, 0)
        for text, font, tone, top, tall in (
            (self.text(), theme.font(16, 600), now.ink, 12, 24), (self._about, theme.font(15), now.muted, 36, 23),
        ):
            painter.setFont(font)
            painter.setPen(QColor(tone))
            painter.drawText(QRect(words.x(), top, words.width(), tall), Qt.AlignmentFlag.AlignVCenter, text)
        painter.setFont(cost_font)
        painter.setPen(QColor(now.ink))
        painter.drawText(self.rect().adjusted(0, 0, -20, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self._cost)


class PrivateBadge(Text):
    """A lock and the word Private."""

    def __init__(self):
        super().__init__("Private", 15, 600, wrap=False)

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width() + 14 + 18 + 8 + 14, 39)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = painter_for(self), theme.colors()
        fill(painter, QRectF(self.rect()), now.soft, 12)
        icons.paint_icon(painter, "lock", QRectF(14, 10.5, 18, 18), now.ink)
        painter.setPen(QColor(now.ink))
        painter.setFont(self.font())
        painter.drawText(self.rect().adjusted(40, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())


class ModelsPage(Page):
    def __init__(self, store: Store, services: Services):
        super().__init__("Models")
        self._store, self._services = store, services
        self._waiting_for_key = ""  # a cloud model the user picked that has no key yet
        self._buttons = {provider: ModelButton(provider) for provider in MODELS}
        speech, writing = Group(), Group()
        speech.add(SettingRow("On this laptop", "Your voice never leaves it", PrivateBadge()))
        for provider, button in self._buttons.items():
            button.clicked.connect(lambda _=False, provider=provider: self._pick(provider))
            writing.add(button)
        self._cloud = self._cloud_details()
        self.body.addWidget(Section("Speech to text", speech))
        self.body.addWidget(Section("Prompts, writing and edits", writing))
        self.body.addWidget(self._cloud)

    def refresh(self) -> None:
        in_use = self._store.settings().writing_model
        shown = self._waiting_for_key or in_use
        for provider, button in self._buttons.items():
            button.show_choice(provider == in_use, provider == shown)
        self._cloud.setVisible(shown != LOCAL)
        if shown != LOCAL:
            label = f"{MODELS[shown][0]} API key"
            self._key_label.setText(label)
            self._key.setAccessibleName(label)
            self._key.setPlaceholderText("Key saved" if self._services.has_key(shown) else "Paste your key")
        self._name_the_button()

    def leave(self) -> None:
        self._waiting_for_key = ""
        self._forget_typed_key()

    def _cloud_details(self) -> QWidget:
        self._key = Field("api_key", "API key")
        self._key.setEchoMode(QLineEdit.EchoMode.Password)
        self._key.returnPressed.connect(self._save_key)
        self._key.textEdited.connect(lambda _: self._typed())
        self._save_button = Button("Save key", "api_key_save", "main")
        self._save_button.clicked.connect(self._save_key)
        key_box = labelled("API key", self._key)
        self._key_label = key_box.findChild(Text)
        form = QWidget()
        flex = Flex(form, gap=12, align=Qt.AlignmentFlag.AlignBottom)
        flex.add(key_box, 240, 1)
        flex.add(self._save_button)
        self._error = Text(weight=500)
        self._error.setObjectName("api_key_error")
        self._error.hide()
        sent = Group()
        for what, answer in (
            ("The text of what you said", "Sent"), ("Text you highlighted to edit", "Sent"), ("Your voice", "Never sent"),
        ):
            sent.add(SettingRow(what, "", Text(answer, weight=700, wrap=False)))
        details = QWidget()
        layout = column(details, 12)
        layout.addWidget(form)
        layout.addWidget(self._error)
        layout.addWidget(Disclosure("What gets sent?", sent))
        layout.addWidget(sent)
        return details

    def _pick(self, provider: str) -> None:
        self._forget_typed_key()
        if provider == LOCAL or self._services.has_key(provider):
            self._waiting_for_key = ""
            self._store.update_settings(writing_model=provider)
        else:
            self._waiting_for_key = provider
        self.refresh()
        if self._waiting_for_key:
            self._key.setFocus(Qt.FocusReason.OtherFocusReason)

    def _save_key(self) -> None:
        key = self._key.text().strip()
        if not key:
            return
        provider = self._waiting_for_key or self._store.settings().writing_model
        self._forget_typed_key()
        try:
            self._services.save_key(provider, key)
        except VoxaError as problem:
            self._error.setText(str(problem))
            self._error.show()
            return
        self._waiting_for_key = ""
        self._store.update_settings(writing_model=provider)
        self.refresh()

    def _forget_typed_key(self) -> None:
        self._key.clear()
        self._error.hide()
        self._name_the_button()

    def _typed(self) -> None:
        self._error.hide()
        self._name_the_button()

    def _name_the_button(self) -> None:
        shown = self._waiting_for_key or self._store.settings().writing_model
        saved = shown != LOCAL and self._services.has_key(shown) and not self._key.text()
        self._save_button.setText("Saved" if saved else "Save key")
        self._save_button.updateGeometry()
