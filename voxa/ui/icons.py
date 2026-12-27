"""Voxa's icons and logo, kept as SVG paths and drawn at any size and color."""
from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from voxa.ui import theme

PATHS = {
    "home": "M3 9l7-6 7 6v8h-5v-5H8v5H3z",
    "dictionary": "M4 3h10a2 2 0 0 1 2 2v12H6a2 2 0 0 1-2-2zM4 15a2 2 0 0 1 2-2h10",
    "snippets": "M3 5h14M3 10h9M3 15h6M15 12v6M12 15h6",
    "stats": "M4 17V10M10 17V3M16 17v-9",
    "models": "M6 6h8v8H6zM8 3v3M12 3v3M8 14v3M12 14v3M3 8h3M3 12h3M14 8h3M14 12h3",
    "settings": "M3 6h8M15 6h2M3 14h2M9 14h8M13 4v4M7 12v4",
    "copy": "M7 7h9v9H7zM4 13V4h9",
    "trash": "M4 6h12M8 6V4h4v2M6 6l1 11h6l1-11",
    "edit": "M4 16l1-4 8-8 3 3-8 8zM11 6l3 3",
    "check": "M4 10l4 4 8-9",
    "lock": "M5 9h10v8H5zM7 9V6a3 3 0 0 1 6 0v3",
    "search": "M9 4a5 5 0 1 0 0 10A5 5 0 0 0 9 4zM13 13l4 4",
    "x": "M5 5l10 10M15 5L5 15",
    "down": "M5 7.5l5 5 5-5",
}
LOGO = "M3 10v4M9 5v14M15 2v20M21 7v10M27 10v4"
LOGO_SHAPE = 30 / 24  # width / height
APP_ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


@lru_cache(maxsize=256)
def _renderer(path: str, box: str, stroke: float, color: str) -> QSvgRenderer:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{box}" fill="none" stroke="{color}" stroke-width="{stroke}" '
        f'stroke-linecap="round" stroke-linejoin="round"><path d="{path}"/></svg>'
    )
    return QSvgRenderer(QByteArray(svg.encode()))


def paint_icon(painter: QPainter, name: str, box: QRectF, color: str) -> None:
    _renderer(PATHS[name], "0 0 20 20", 1.7, color).render(painter, box)


def paint_logo(painter: QPainter, box: QRectF) -> None:
    _renderer(LOGO, "0 0 30 24", 3.4, theme.ACCENT).render(painter, box)


def app_icon() -> QIcon:
    """The icon of the windows and the menu near the clock: the wave on a dark tile, clear on any taskbar."""
    icon = QIcon()
    for size in APP_ICON_SIZES:
        icon.addPixmap(_app_pixmap(size))
    return icon


def _app_pixmap(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.FLOATING))
    painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
    width = size * 0.74
    paint_logo(painter, QRectF((size - width) / 2, (size - width / LOGO_SHAPE) / 2, width, width / LOGO_SHAPE))
    painter.end()
    return pixmap
