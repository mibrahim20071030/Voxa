"""Voxa's colors and font, in one place. Widgets ask for them each time they draw, so a theme change shows at once.

Everything here must be called on the main thread.
"""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontInfo, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QToolTip, QWidget

FONT_FILE = Path(__file__).parent / "fonts" / "Figtree.ttf"
THEMED = "voxa_themed"  # marks the windows that follow the theme

ACCENT = "#ff7a3d"
ACCENT_HOVER = "#ff8b56"
ON_ACCENT = "#10292b"  # text on the accent, and on the key caps
WHITE = "#ffffff"

# The pill, the menu near the clock and the Undo message are dark in both themes.
FLOATING = "#101314"
FLOATING_EDGE = "#3c4547"
FLOATING_SOFT = "#2c3335"
FLOATING_HOVER = "#3c4547"
FLOATING_ACCENT = "#ffa073"


@dataclass(frozen=True)
class Colors:
    bg: str
    ink: str
    muted: str
    hint: str
    side: str  # the sidebar
    sidetext: str
    active: str  # the open page in the sidebar
    deep: str  # what is chosen or switched on
    onink: str  # text on `deep`
    panel: str
    soft: str
    soft_hover: str
    picked: str
    rule: str  # lines between rows
    field: str  # the edge of a text box
    off: str  # a switch that is off
    ring: str  # a choice that is not picked
    key: str  # the edge of a key cap
    bar: str


LIGHT = Colors(
    bg="#ffffff", ink="#1c1c1d", muted="#5b5b60", hint="#66666b", side="#f1f1f2", sidetext="#1c1c1d", active="#dcdcdf",
    deep="#1c1c1d", onink="#ffffff", panel="#ffe6da", soft="#f1f1f2", soft_hover="#e6e6e8", picked="#f6f6f7",
    rule="#e2e2e4", field="#929297", off="#85858a", ring="#7c7c81", key="#c9c9ce", bar="#1c1c1d",
)
DARK = Colors(
    bg="#222427", ink="#f1f2f3", muted="#b4b9be", hint="#b4b9be", side="#17181a", sidetext="#f1f2f3", active="#34373b",
    deep="#ff7a3d", onink="#1b1c1e", panel="#2f3236", soft="#34373b", soft_hover="#3f4348", picked="#34373b",
    rule="#3c4045", field="#80868d", off="#6b7178", ring="#a0a6ac", key="#9aa0a6", bar="#8d949b",
)
THEMES = {"light": LIGHT, "dark": DARK}
_active = LIGHT


def colors() -> Colors:
    return _active


def use(name: str) -> None:
    """Switch to "light" or "dark" and redraw every open window."""
    global _active
    _active = THEMES.get(name, LIGHT)
    # Also makes Windows draw a matching title bar.
    scheme = Qt.ColorScheme.Dark if _active is DARK else Qt.ColorScheme.Light
    if QGuiApplication.styleHints().colorScheme() != scheme:
        QGuiApplication.styleHints().setColorScheme(scheme)
    for window in QApplication.topLevelWidgets():
        if window.property(THEMED):
            window.setPalette(palette())
    QToolTip.setPalette(palette())
    QToolTip.setFont(font(13))


def dress(window: QWidget) -> None:
    """Give a window Voxa's font and colors, now and after each theme change."""
    window.setProperty(THEMED, True)
    window.setFont(font(15))
    window.setPalette(palette())


def palette() -> QPalette:
    result = QPalette()
    role = QPalette.ColorRole
    for target, color in {
        role.Window: _active.bg, role.WindowText: _active.ink, role.Base: _active.bg, role.Text: _active.ink,
        role.Button: _active.soft, role.ButtonText: _active.ink, role.PlaceholderText: _active.hint,
        role.Highlight: ACCENT, role.HighlightedText: ON_ACCENT, role.ToolTipBase: _active.bg, role.ToolTipText: _active.ink,
    }.items():
        result.setColor(target, QColor(color))
    return result


@lru_cache(maxsize=1)
def _family() -> str:
    """Load Figtree from Voxa's own folder, so it does not have to be installed. Segoe UI stands in for it."""
    found = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(FONT_FILE)))
    return found[0] if found else "Segoe UI"


def font(size: int, weight: int = 400, spacing: float = 0.0) -> QFont:
    """`size` is in pixels before display scaling. `spacing` is a share of the letter size, such as -0.02."""
    result = QFont(_family())
    result.setPixelSize(size)
    result.setWeight(QFont.Weight(weight))
    result.setVariableAxis(QFont.Tag("wght"), weight)  # Figtree keeps every weight in one file
    result.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    if spacing:
        result.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing * size)
    return result


def font_is_loaded() -> bool:
    return QFontInfo(font(15)).family() == _family()
