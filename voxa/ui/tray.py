"""The icon near the clock and its menu. Everything here must be called on the main thread."""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QPaintEvent
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from voxa.store import Store
from voxa.ui import icons, theme
from voxa.ui.widgets import fill, outline, painter_for

WIDTH, ROW, EDGE = 260, 44, 8


class TrayMenu(QMenu):
    """Dark in both themes. The style sheet sets the sizes, and `paintEvent` draws everything."""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFont(theme.font(15))
        self.setStyleSheet(
            f"QMenu {{ background: transparent; border: 0; padding: {EDGE}px; }}"
            f"QMenu::item {{ width: {WIDTH - 2 * EDGE}px; height: {ROW}px; padding: 0; margin: 0; }}"
            "QMenu::separator { height: 13px; }"
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = painter_for(self)
        fill(painter, QRectF(self.rect()), theme.FLOATING, 14)
        outline(painter, QRectF(self.rect()), theme.FLOATING_EDGE, 14)
        for action in self.actions():
            box = QRectF(self.actionGeometry(action))
            if action.isSeparator():
                painter.fillRect(QRectF(box.left() + 8, box.center().y(), box.width() - 16, 1), QColor(theme.FLOATING_EDGE))
                continue
            if action is self.activeAction():
                fill(painter, box, theme.FLOATING_SOFT, 8)
            painter.setFont(theme.font(15, 600 if action is self.defaultAction() else 400))
            painter.setPen(QColor(theme.WHITE))
            painter.drawText(box.adjusted(14, 0, -14, 0), Qt.AlignmentFlag.AlignVCenter, action.text())
            if action.isChecked():
                icons.paint_icon(painter, "check", QRectF(box.right() - 32, box.center().y() - 9, 18, 18), theme.WHITE)


class Tray(QSystemTrayIcon):
    """`app.py` calls `show()`, saves a change of prompt mode, and ends the app on `quit_requested`."""

    opened = Signal()
    settings_opened = Signal()
    quit_requested = Signal()
    prompt_toggled = Signal(bool)

    def __init__(self, store: Store):
        super().__init__(icons.app_icon())
        self._store = store
        self.setToolTip("Voxa")
        self._menu = TrayMenu()
        self._menu.setDefaultAction(self._add("Open Voxa", self.opened.emit))
        self._prompt = self._add("Prompt mode", lambda: self.prompt_toggled.emit(self._prompt.isChecked()))
        self._prompt.setCheckable(True)
        self._add("Settings", self.settings_opened.emit)
        self._menu.addSeparator()
        self._add("Quit Voxa", self.quit_requested.emit)
        self._menu.aboutToShow.connect(self.refresh)
        self.setContextMenu(self._menu)
        self.activated.connect(self._clicked)
        self.refresh()

    def refresh(self) -> None:
        self._prompt.setChecked(self._store.settings().prompt_mode)

    def _add(self, text: str, on_click) -> QAction:
        action = self._menu.addAction(text)
        action.triggered.connect(lambda _=False: on_click())
        return action

    def _clicked(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.opened.emit()
