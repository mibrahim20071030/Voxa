"""Stats: how much was dictated, how fast, and where."""
from datetime import date

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPaintEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from voxa.store import Store
from voxa.ui import theme
from voxa.ui.flex import Flex
from voxa.ui.page import Page
from voxa.ui.text import Text
from voxa.ui.widgets import Meter, Panel, Section, Segments, clear, column, fill, line, painter_for

SHORT_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def duration(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest} min"
    return f"{hours:,} h {rest} min" if rest else f"{hours:,} h"


class BigNumber(QWidget):
    """A number with what it means under it."""

    def __init__(self, about: str, size: int, weight: int, lines: float, spacing: float = 0.0):
        super().__init__()
        layout = column(self)
        self.number = Text("0", size, weight, line=lines, spacing=spacing)
        layout.addWidget(self.number)
        self.about = Text(about)
        layout.addWidget(self.about)


class WeekChart(QWidget):
    """One bar for each of the last seven days, with today in orange."""

    TALLEST, BARS, NAMES, GAP = 130, 170, 29, 10

    def __init__(self):
        super().__init__()
        self._days: list[tuple[date, int]] = []
        self.setFont(theme.font(14))
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def show_days(self, days: list[tuple[date, int]]) -> None:
        self._days = days
        self.setAccessibleName("Words in the last 7 days")
        self.setAccessibleDescription(", ".join(f"{SHORT_DAYS[day.weekday()]} {words:,}" for day, words in days))
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(320, self.BARS + self.NAMES)

    def minimumSizeHint(self) -> QSize:
        return QSize(260, self.BARS + self.NAMES)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter, now = painter_for(self), theme.colors()
        most = max((words for _, words in self._days), default=0) or 1
        step = (self.width() + self.GAP) / max(1, len(self._days))
        for index, (day, words) in enumerate(self._days):
            left, wide = index * step, step - self.GAP
            tall = round(words / most * self.TALLEST)
            if tall:
                today = index == len(self._days) - 1
                fill(painter, QRectF(left, self.BARS - tall, wide, tall), theme.ACCENT if today else now.bar, min(8, tall / 2))
            label = QRectF(left - self.GAP / 2, 0, step, 21)  # the numbers may use the gaps too
            painter.setPen(QColor(now.ink))
            painter.drawText(label.translated(0, self.BARS - tall - 27), Qt.AlignmentFlag.AlignCenter, f"{words:,}")
            painter.setPen(QColor(now.muted))
            painter.drawText(label.translated(0, self.BARS + 8), Qt.AlignmentFlag.AlignCenter, SHORT_DAYS[day.weekday()])


class AppShare(QWidget):
    def __init__(self, name: str, percent: int):
        super().__init__()
        layout = column(self, 6)
        top = line(gap=12)
        top.addWidget(Text(name, weight=500), 1)
        top.addWidget(Text(f"{percent}%", weight=500, wrap=False), 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)
        layout.addWidget(Meter(name, percent / 100))


class StatsPage(Page):
    def __init__(self, store: Store):
        self._periods = Segments(
            "Time range",
            [("stats_today", "Today", "today"), ("stats_week", "Week", "week"), ("stats_all", "All time", "all")],
            self._pick,
        )
        super().__init__("Stats", self._periods)
        self._store, self._period = store, "week"
        self._words = BigNumber("words dictated", 52, 700, 1.05, -0.03)
        self._speed = BigNumber("words per minute", 30, 600, 1.2)
        self._saved = BigNumber("saved, estimated", 30, 600, 1.2)
        self._saved.setToolTip("Compared with typing 40 words per minute")
        summary = Panel()
        flex = Flex(summary, gap=48, line_gap=28, align=Qt.AlignmentFlag.AlignTop)
        flex.setContentsMargins(28, 26, 28, 26)
        for number, basis in ((self._words, 200), (self._speed, 150), (self._saved, 150)):
            flex.add(number, basis, 1)
        self._chart = WeekChart()
        apps = QWidget()
        self._apps = column(apps, 16)
        self._where = Section("Where you use it", apps)
        details = QWidget()
        flex = Flex(details, gap=40, line_gap=26, align=Qt.AlignmentFlag.AlignTop)
        flex.add(Section("Last 7 days", self._chart), 320, 3)
        flex.add(self._where, 260, 2)
        self.body.addWidget(summary)
        self.body.addWidget(details)

    def refresh(self) -> None:
        stats = self._store.stats(self._period)
        self._periods.pick(self._period)
        self._words.number.setText(f"{stats.words:,}")
        self._speed.number.setText(f"{stats.words_per_minute:,}")
        self._saved.number.setText(duration(stats.minutes_saved))
        self._chart.show_days(stats.days)
        clear(self._apps)
        for name, percent in stats.apps:
            self._apps.addWidget(AppShare(name, percent))
        self._where.setVisible(bool(stats.apps))

    def _pick(self, period: str) -> None:
        self._period = period
        self.refresh()
