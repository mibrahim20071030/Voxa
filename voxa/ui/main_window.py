"""Voxa's window: the sidebar and its six pages."""
from PySide6.QtCore import QEvent, Signal
from PySide6.QtGui import QGuiApplication, QHideEvent, QResizeEvent, QShowEvent
from PySide6.QtWidgets import QMainWindow, QStackedWidget, QWidget

from voxa.store import Store
from voxa.ui import icons, theme
from voxa.ui.dictionary_page import DictionaryPage
from voxa.ui.home_page import HomePage
from voxa.ui.models_page import ModelsPage
from voxa.ui.page import Page
from voxa.ui.services import Services
from voxa.ui.settings_page import SettingsPage
from voxa.ui.sidebar import Sidebar
from voxa.ui.snippets_page import SnippetsPage
from voxa.ui.stats_page import StatsPage
from voxa.ui.toast import Toast
from voxa.ui.widgets import line

START_SIZE, SMALLEST = (1100, 760), (480, 480)
SIDEBAR_SHRINKS_AT = 820


def fit_to_screen(window: QWidget, width: int, height: int) -> None:
    """Open at this size, or smaller when the screen is."""
    screen = QGuiApplication.primaryScreen()
    room = screen.availableSize() if screen else window.maximumSize()
    window.resize(min(width, room.width() - 40), min(height, room.height() - 60))


class MainWindow(QMainWindow):
    """Closing it only hides it, which is what Qt does by itself. `refresh` may be called from any thread; everything else belongs to the main thread."""

    setup_requested = Signal()  # Settings, Setup, Run again: `app.py` opens the setup window
    shortcut_listening = Signal(bool)  # True while Settings waits for new keys, so `app.py` can pause Voxa's shortcuts
    _refresh_asked = Signal()

    def __init__(self, store: Store, services: Services):
        super().__init__()
        self._store = store
        theme.use(store.settings().theme)
        theme.dress(self)
        self.setWindowTitle("Voxa")
        self.setWindowIcon(icons.app_icon())
        self.setMinimumSize(*SMALLEST)
        self._sidebar = Sidebar()
        self._toast = Toast(self)
        settings = SettingsPage(store, services, self._toast)
        self._pages: dict[str, Page] = {
            "home": HomePage(store, services, self._toast), "dictionary": DictionaryPage(store, self._toast),
            "snippets": SnippetsPage(store, self._toast), "stats": StatsPage(store),
            "models": ModelsPage(store, services), "settings": settings,
        }
        self._stack = QStackedWidget()
        for page in self._pages.values():
            self._stack.addWidget(page)
        middle = QWidget()
        layout = line(middle)
        layout.addWidget(self._sidebar)
        layout.addWidget(self._stack, 1)
        self.setCentralWidget(middle)
        self._sidebar.picked.connect(self.show_page)
        settings.setup_requested.connect(self.setup_requested)
        settings.shortcuts.listening.connect(self.shortcut_listening)
        self._refresh_asked.connect(self._refresh)
        fit_to_screen(self, *START_SIZE)
        self.show_page("home")

    def show_page(self, name: str) -> None:
        """Raises KeyError for a page that does not exist."""
        page = self._pages[name]
        if page is not self._stack.currentWidget():
            self._stack.currentWidget().leave()
        self._sidebar.mark(name)
        page.refresh()
        self._stack.setCurrentWidget(page)

    def current_page(self) -> str:
        return next(name for name, page in self._pages.items() if page is self._stack.currentWidget())

    def refresh(self) -> None:
        self._refresh_asked.emit()

    def _refresh(self) -> None:
        if self.isVisible():  # a hidden window reads the store when it opens
            self._stack.currentWidget().refresh()

    def showEvent(self, event: QShowEvent) -> None:
        self._stack.currentWidget().refresh()
        super().showEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        if not event.spontaneous():  # not when it is only minimized
            self._stack.currentWidget().leave()
            self._toast.dismiss()

    def resizeEvent(self, event: QResizeEvent) -> None:
        self._sidebar.set_narrow(self.width() <= SIDEBAR_SHRINKS_AT)
        super().resizeEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            for page in getattr(self, "_pages", {}).values():
                page.dress_bar()
