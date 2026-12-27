"""A row whose items share the width, and move to a new line when there is no room for them."""
from dataclasses import dataclass

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QWidget, QWidgetItem


@dataclass
class _Cell:
    item: QLayoutItem
    basis: int | None  # the width it asks for; None = its natural width
    grow: int  # its share of the width left over

    def width(self) -> int:
        return max(self.item.minimumSize().width(), self.item.sizeHint().width() if self.basis is None else self.basis)

    def height(self, width: int) -> int:
        return self.item.heightForWidth(width) if self.item.hasHeightForWidth() else self.item.sizeHint().height()


class Flex(QLayout):
    """Like a wrapping flex box on a web page. `end` puts items at the bottom of their line, `center` in the middle."""

    def __init__(self, parent: QWidget | None = None, gap: int = 12, line_gap: int | None = None,
                 align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignVCenter, centered: bool = False):
        super().__init__(parent)
        self._cells: list[_Cell] = []
        self._gap, self._line_gap = gap, gap if line_gap is None else line_gap
        self._align, self._centered = align, centered
        self._cache: tuple[int, int] | None = None
        self.setContentsMargins(0, 0, 0, 0)

    def add(self, widget: QWidget, basis: int | None = None, grow: int = 0) -> QWidget:
        self.addChildWidget(widget)
        self._cells.append(_Cell(QWidgetItem(widget), basis, grow))
        self.invalidate()
        return widget

    # What Qt asks of every layout

    def addItem(self, item: QLayoutItem) -> None:
        self._cells.append(_Cell(item, None, 0))

    def count(self) -> int:
        return len(self._cells)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._cells[index].item if 0 <= index < len(self._cells) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._cells.pop(index).item if 0 <= index < len(self._cells) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation.Horizontal

    def hasHeightForWidth(self) -> bool:
        return True

    def invalidate(self) -> None:
        self._cache = None
        super().invalidate()

    def heightForWidth(self, width: int) -> int:
        if self._cache is None or self._cache[0] != width:
            self._cache = width, self._arrange(QRect(0, 0, width, 0), move=False)
        return self._cache[1]

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, move=True)

    def sizeHint(self) -> QSize:
        margins, cells = self.contentsMargins(), self._shown()
        width = sum(cell.width() for cell in cells) + self._gap * max(0, len(cells) - 1) + margins.left() + margins.right()
        return QSize(width, self.heightForWidth(width))

    def minimumSize(self) -> QSize:
        margins = self.contentsMargins()
        width = max((cell.item.minimumSize().width() for cell in self._shown()), default=0)
        height = max((cell.item.minimumSize().height() for cell in self._shown()), default=0)
        return QSize(width + margins.left() + margins.right(), height + margins.top() + margins.bottom())

    # Placing the items

    def _shown(self) -> list[_Cell]:
        return [cell for cell in self._cells if not cell.item.isEmpty()]

    def _arrange(self, rect: QRect, move: bool) -> int:
        """Place every item, or only measure. Returns the height that takes."""
        area = rect.marginsRemoved(self.contentsMargins())
        top = area.top()
        for line in self._lines(area.width()):
            widths = self._widths(line, area.width())
            heights = [cell.height(width) for cell, width in zip(line, widths, strict=True)]
            if move:
                self._place(line, widths, heights, area, top)
            top += max(heights) + self._line_gap
        bottom = max(top - self._line_gap, area.top())
        return bottom - rect.top() + self.contentsMargins().bottom()

    def _lines(self, width: int) -> list[list[_Cell]]:
        lines: list[list[_Cell]] = []
        used = 0
        for cell in self._shown():
            needed = cell.width()
            if lines and used + self._gap + needed <= width:
                lines[-1].append(cell)
                used += self._gap + needed
            else:
                lines.append([cell])
                used = needed
        return lines

    def _widths(self, line: list[_Cell], width: int) -> list[int]:
        spare = width - sum(cell.width() for cell in line) - self._gap * (len(line) - 1)
        shares = sum(cell.grow for cell in line)
        if spare < 0:  # only when a single item is wider than the line
            return [width]
        return [cell.width() + (spare * cell.grow // shares if shares else 0) for cell in line]

    def _place(self, line: list[_Cell], widths: list[int], heights: list[int], area: QRect, top: int) -> None:
        used = sum(widths) + self._gap * (len(line) - 1)
        left = area.left() + ((area.width() - used) // 2 if self._centered else 0)
        tallest = max(heights)
        for cell, width, height in zip(line, widths, heights, strict=True):
            drop = {Qt.AlignmentFlag.AlignTop: 0, Qt.AlignmentFlag.AlignBottom: tallest - height}.get(
                self._align, (tallest - height) // 2)
            cell.item.setGeometry(QRect(left, top + drop, width, height))
            left += width + self._gap
