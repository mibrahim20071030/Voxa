"""Settings. Every switch and choice is saved at once, except new shortcut keys."""
from collections.abc import Callable

from PySide6.QtCore import Signal

from voxa.store import Store
from voxa.types import Settings, VoxaError
from voxa.ui import theme
from voxa.ui.page import Page
from voxa.ui.services import Services
from voxa.ui.shortcut_editor import ShortcutSettings
from voxa.ui.toast import Toast
from voxa.ui.widgets import Button, Choice, Group, Section, Segments, SettingRow, Toggle

SWITCHES = {  # settings field: title, about
    "start_with_windows": ("Start with Windows", ""),
    "sounds": ("Sound when recording starts and stops", ""),
    "prompt_mode": ("Prompt mode", "Turns rambling into a clear prompt"),
    "exact_words": ("Exact words", "Keeps every um"),
    "press_enter": ("Press Enter after pasting", ""),
}


def microphone_choices(services: Services, chosen: str) -> list[tuple[str, str]]:
    """The microphones to pick from. The chosen one stays in the list while it is unplugged."""
    try:
        found = services.microphones()
    except VoxaError:
        found = []
    names = list(dict.fromkeys([*found, *([chosen] if chosen else [])]))
    return [("Windows default", ""), *((name, name) for name in names)]


class SettingsPage(Page):
    setup_requested = Signal()

    def __init__(self, store: Store, services: Services, toast: Toast):
        super().__init__("Settings")
        self._store, self._services, self._toast = store, services, toast
        self._switches: dict[str, Toggle] = {}
        self._theme = Segments("Appearance", [("theme_light", "Light", "light"), ("theme_dark", "Dark", "dark")], self._pick_theme)
        self._keep = Segments(
            "Keep history for",
            [("keep_7", "7 days", 7), ("keep_30", "30 days", 30), ("keep_0", "Forever", 0)],
            lambda days: self._store.update_settings(history_days=days),
        )
        self._microphone = Choice("microphone", "Microphone")
        self._microphone.currentIndexChanged.connect(
            lambda _: self._store.update_settings(microphone=self._microphone.currentData() or ""))
        self._folder = SettingRow("Project folder", "", self._button("Change", "project_folder", self._pick_folder))
        shortcuts = Group()
        self.shortcuts = ShortcutSettings(store, services, shortcuts)
        self._section("General", SettingRow("Appearance", "", self._theme), self._switch("start_with_windows"), self._switch("sounds"))
        self.body.addWidget(Section("Shortcuts", shortcuts))
        self._section(
            "Dictation", SettingRow("Microphone", "", self._microphone), self._switch("prompt_mode"),
            self._switch("exact_words"), self._switch("press_enter"), self._folder,
        )
        self._section(
            "History", SettingRow("Keep history for", "", self._keep),
            SettingRow("All history", "", self._button("Clear", "history_clear", self._clear_history)),
        )
        self._section("Help", SettingRow("Setup", "", self._button("Run again", "setup_again", self.setup_requested.emit)))

    def refresh(self) -> None:
        settings = self._store.settings()
        self._theme.pick(settings.theme)
        self._keep.pick(settings.history_days)
        for field, switch in self._switches.items():
            switch.set_on(getattr(settings, field))
        self._show_folder(settings)
        self.shortcuts.refresh()

    def showEvent(self, event) -> None:
        """Look for microphones only when the page opens, because asking Windows can take a moment."""
        super().showEvent(event)
        chosen = self._store.settings().microphone
        self._microphone.show_items(microphone_choices(self._services, chosen), chosen)

    def leave(self) -> None:
        self.shortcuts.show_saved()

    def _section(self, title: str, *rows: SettingRow) -> None:
        group = Group()
        for row in rows:
            group.add(row)
        self.body.addWidget(Section(title, group))

    def _switch(self, field: str) -> SettingRow:
        title, about = SWITCHES[field]
        switch = Toggle(title, f"toggle_{field}")
        switch.clicked.connect(lambda on: self._flip(field, on))
        self._switches[field] = switch
        return SettingRow(title, about, switch)

    def _button(self, text: str, name: str, on_click: Callable[[], None]) -> Button:
        button = Button(text, name)
        button.clicked.connect(lambda: on_click())
        return button

    def _flip(self, field: str, on: bool) -> None:
        if field == "start_with_windows":
            try:
                self._services.set_autostart(on)
            except (VoxaError, OSError):  # Windows refused, so the switch goes back and nothing is saved
                self._switches[field].set_on(not on)
                return
        self._store.update_settings(**{field: on})

    def _pick_theme(self, name: str) -> None:
        self._store.update_settings(theme=name)
        theme.use(name)

    def _pick_folder(self) -> None:
        folder = self._services.choose_folder()
        if folder:
            self._show_folder(self._store.update_settings(project_folder=folder))

    def _show_folder(self, settings: Settings) -> None:
        self._folder.about.setText(settings.project_folder)
        self._folder.about.setVisible(bool(settings.project_folder))

    def _clear_history(self) -> None:
        removed = self._store.clear_history()
        if removed:
            self._toast.offer("History cleared", lambda: self._store.restore_entries(removed))
