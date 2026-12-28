"""The table of runs: the current one and the pinned ones, with their main scores."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from bathsim import api
from bathsim.gui.compare import Column, best, columns_for, comparable, differences
from bathsim.gui.plots import color_of
from bathsim.gui.theme import ThemeSwitch
from bathsim.gui.workbench import Run, Workbench

Flag = Qt.ItemFlag
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


class Table(QTableWidget):
    """Asks for little height, so that the plots above get the rest."""

    def sizeHint(self) -> QSize:
        return QSize(400, 130)


def make_table() -> QTableWidget:
    """A quiet table: no grid, no row numbers, nothing selected."""
    table = Table()
    table.setMinimumHeight(60)
    table.setFrameShape(QFrame.Shape.NoFrame)
    table.setShowGrid(False)
    table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    table.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(28)
    table.horizontalHeader().setHighlightSections(False)
    table.horizontalHeader().setDefaultAlignment(LEFT)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    return table


def swatch(color: str) -> QIcon:
    pixmap = QPixmap(14, 14)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)


def text_item(text: str = "", right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setFlags(Flag.ItemIsEnabled)
    side = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
    item.setTextAlignment(side | Qt.AlignmentFlag.AlignVCenter)
    return item


def set_bold(item: QTableWidgetItem, bold: bool) -> None:
    font = item.font()
    font.setBold(bold)
    item.setFont(font)


NAME, SETTINGS, FIRST_SCORE = 0, 1, 2


class RunsPanel(QWidget):
    def __init__(self, bench: Workbench, themes: ThemeSwitch) -> None:
        super().__init__()
        self.bench = bench
        self.themes = themes
        self.columns: list[Column] = []
        self._shape: tuple | None = None
        self.table = make_table()
        self.table.itemChanged.connect(self._edited)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        for signal in (
            bench.run_changed,
            bench.scores_changed,
            bench.pins_changed,
            themes.changed,
        ):
            signal.connect(self.refresh)
        self.refresh()

    def runs(self) -> list[tuple[str | None, int, bool, Run | None]]:
        """Name (None for the current run), color, visible, and the run."""
        b = self.bench
        pins = [(name, p.color, p.visible, p.run) for name, p in b.pins.items()]
        return [(None, 0, b.current_visible, b.run), *pins]

    def refresh(self) -> None:
        runs = self.runs()
        # The current run decides on the columns. Without one, they stay as they were.
        if self.bench.scores is not None:
            self.columns = columns_for(self.bench.scores)
        shape = (tuple(name for name, *_ in runs), tuple(self.columns))
        self.table.blockSignals(True)
        if shape != self._shape:
            self._shape = shape
            self._rebuild(runs)
        self._fill(runs)
        self.table.blockSignals(False)

    def _rebuild(self, runs) -> None:
        t = self.table
        t.clear()
        t.setRowCount(len(runs))
        t.setColumnCount(FIRST_SCORE + len(self.columns) + 1)
        titles = ["Run", "Settings that differ"]
        titles += [f"{c.title}\n{c.unit}" for c in self.columns]
        for i, title in enumerate([*titles, ""]):
            head = QTableWidgetItem(title)
            right = FIRST_SCORE <= i < FIRST_SCORE + len(self.columns)
            side = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
            head.setTextAlignment(side | Qt.AlignmentFlag.AlignVCenter)
            t.setHorizontalHeaderItem(i, head)
        for i, column in enumerate(self.columns):
            info = api.METRICS[column.metric]
            t.horizontalHeaderItem(FIRST_SCORE + i).setToolTip(
                info.label.format(**api.MetricOptions().to_dict())
            )
        for row, (name, *_) in enumerate(runs):
            item = text_item()
            item.setFlags(Flag.ItemIsEnabled | Flag.ItemIsUserCheckable)
            if name is not None:
                item.setFlags(item.flags() | Flag.ItemIsEditable)
                item.setToolTip("Double-click to rename")
            t.setItem(row, NAME, item)
            t.setItem(row, SETTINGS, text_item())
            for i in range(len(self.columns)):
                t.setItem(row, FIRST_SCORE + i, text_item(right=True))
            t.setCellWidget(row, t.columnCount() - 1, self._buttons(name))
        t.horizontalHeader().setStretchLastSection(True)

    def _buttons(self, name: str | None) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(12, 0, 8, 0)
        row.setSpacing(14)
        # Queued, because the click rebuilds the table, and with it this very button.
        if name is None:
            actions = [("Pin", "Keep this run to compare with", self._pin)]
        else:
            actions = [
                ("Restore", "Go back to this run's settings", lambda: self.bench.restore(name)),
                ("Remove", "Forget this run", lambda: self.bench.unpin(name)),
            ]
        for title, tip, slot in actions:
            button = QPushButton(title, toolTip=tip)
            button.setProperty("link", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(slot, Qt.ConnectionType.QueuedConnection)
            row.addWidget(button)
        row.addStretch(1)
        return box

    def _pin(self) -> None:
        self.window().pin()

    def _fill(self, runs) -> None:
        t, current, now = self.table, self.bench.run, self.bench.scores
        old = self.bench.scores_are_old
        dim, normal = QColor(self.themes.theme.dim), QColor(self.themes.theme.text)
        table: list[list[float]] = []
        for row, (name, color, visible, run) in enumerate(runs):
            item = t.item(row, NAME)
            item.setText("Current" if name is None else name)
            item.setIcon(swatch(color_of(self.themes.theme, color)))
            item.setCheckState(Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)
            scores = now if name is None else run.scores
            same = scores is not None and (now is None or comparable(scores, now))
            differs = (
                ""
                if name is None or current is None or run is None
                else differences(run.result, current.result)
            )
            t.item(row, SETTINGS).setText(differs)
            t.item(row, SETTINGS).setForeground(dim)
            table.append([c.value(scores) if same else float("nan") for c in self.columns])
            tip = (
                "" if same or scores is None else "This run has other segments than the current one"
            )
            for i in range(len(self.columns)):
                t.item(row, FIRST_SCORE + i).setToolTip(tip)
        for i, column in enumerate(self.columns):
            values = [row[i] for row in table]
            winners = set() if old else best(values)
            for row, value in enumerate(values):
                cell = t.item(row, FIRST_SCORE + i)
                cell.setForeground(dim if old and row == 0 else normal)
                cell.setText(api.format_score(column.metric, value))
                set_bold(cell, row in winners)

    def _edited(self, item: QTableWidgetItem) -> None:
        """A name was typed, or a box ticked."""
        if item.column() != NAME:
            return
        name, _, visible, _ = self.runs()[item.row()]
        checked = item.checkState() == Qt.CheckState.Checked
        if checked != visible:
            self.bench.set_visible(name, checked)
        elif name is not None and item.text() != name:
            self.bench.rename_pin(name, item.text())
