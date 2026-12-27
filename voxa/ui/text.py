"""Text the user reads. It wraps anywhere when it has to, so a long word or path is never cut off."""
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPaintEvent, QTextLayout, QTextOption
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from voxa.ui import theme

LINE = 1.5  # line height, as a multiple of the letter size
UNLIMITED = 1_000_000.0


class Lines:
    """Text broken into lines for a width, and painted. `line` is the line height as a multiple of the letter size."""

    def __init__(self, text: str, font: QFont, line: float = LINE):
        self._text = text.replace("\r\n", "\n").replace("\n", "\u2028")
        self._font, self._tall = font, font.pixelSize() * line
        self._cache: dict[float, QTextLayout] = {}

    def height(self, width: float) -> int:
        return math.ceil(self._layout(width).lineCount() * self._tall)

    def natural_width(self) -> int:
        """The width it takes when nothing wraps."""
        layout = self._layout(UNLIMITED)
        return math.ceil(max((layout.lineAt(i).naturalTextWidth() for i in range(layout.lineCount())), default=0))

    def paint(self, painter: QPainter, left: float, top: float, width: float, color: str, centered: bool = False) -> None:
        painter.setPen(QColor(color))
        layout = self._layout(width)
        for index in range(layout.lineCount()):
            line = layout.lineAt(index)
            indent = (width - line.naturalTextWidth()) / 2 if centered else 0
            line.draw(painter, QPointF(left + indent, top + index * self._tall + (self._tall - line.height()) / 2 - line.y()))

    def _layout(self, width: float) -> QTextLayout:
        if width not in self._cache:
            if len(self._cache) > 3:
                self._cache.clear()
            self._cache[width] = self._broken(width)
        return self._cache[width]

    def _broken(self, width: float) -> QTextLayout:
        layout = QTextLayout(self._text, self._font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.setCacheEnabled(True)
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(max(1.0, width))
        layout.endLayout()
        return layout


class Text(QLabel):
    """`tone` is a field of theme.Colors, or a color such as "#ffffff" that stays the same in both themes."""

    def __init__(self, text: str = "", size: int = 15, weight: int = 400, tone: str = "ink", *, wrap: bool = True,
                 line: float = LINE, spacing: float = 0.0, centered: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self._font, self._tone, self._line = theme.font(size, weight, spacing), tone, line
        self._centered, self._wrap = centered, wrap
        self.setFont(self._font)
        self.setTextFormat(Qt.TextFormat.PlainText)  # what the user said is never read as HTML
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(wrap)
        self.setSizePolicy(policy)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._lines = Lines(text, self._font, self._line)
        super().setText(text)
        self.updateGeometry()

    def hasHeightForWidth(self) -> bool:
        return self._wrap

    def heightForWidth(self, width: int) -> int:
        return self._lines.height(width)

    def sizeHint(self) -> QSize:
        return QSize(self._lines.natural_width(), self._lines.height(UNLIMITED))

    def minimumSizeHint(self) -> QSize:
        hint = self.sizeHint()
        return QSize(min(hint.width(), 48), math.ceil(self._font.pixelSize() * self._line)) if self._wrap else hint

    def paintEvent(self, event: QPaintEvent) -> None:
        width = self.width() if self._wrap else max(self.width(), self._lines.natural_width())
        top = (self.height() - self._lines.height(width)) / 2
        color = getattr(theme.colors(), self._tone, self._tone)
        self._lines.paint(QPainter(self), 0, top, width, color, self._centered)


class KeyCap(Text):
    """One key of a shortcut, drawn like a key."""

    SIDE, TOP, BASE = 12, 7, 3

    def __init__(self, name: str, parent: QWidget | None = None):
        super().__init__(name, 14, 600, theme.ON_ACCENT, wrap=False, line=1.2, parent=parent)

    def sizeHint(self) -> QSize:
        text = super().sizeHint()
        return QSize(text.width() + 2 * self.SIDE + 2, text.height() + 2 * self.TOP + 1 + self.BASE)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.colors().key))
        painter.drawRoundedRect(QRectF(self.rect()), 9, 9)
        face = QRectF(self.rect()).adjusted(1, 1, -1, -self.BASE)
        painter.setBrush(QColor(theme.WHITE))
        painter.drawRoundedRect(face, 8, 8)
        painter.setFont(self._font)
        painter.setPen(QColor(theme.ON_ACCENT))
        painter.drawText(face, Qt.AlignmentFlag.AlignCenter, self.text())


def text_width(text: str, font: QFont) -> int:
    return math.ceil(QFontMetricsF(font).horizontalAdvance(text))
