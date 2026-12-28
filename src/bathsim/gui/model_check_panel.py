"""The table of the model check: how the controller does on every model."""

from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel, QPushButton, QTableWidgetItem, QVBoxLayout, QWidget

from bathsim import api
from bathsim.gui import edits
from bathsim.gui.compare import Column, columns_for, worst
from bathsim.gui.model_check import ModelCheck, ModelRow
from bathsim.gui.plots import color_of
from bathsim.gui.runs_panel import Flag, make_table, set_bold, swatch, text_item
from bathsim.gui.theme import ThemeSwitch


class ModelCheckPanel(QWidget):
    def __init__(self, check: ModelCheck, themes: ThemeSwitch) -> None:
        super().__init__()
        self.check = check
        self.themes = themes
        self.columns: list[Column] = []
        self._shape: tuple | None = None
        self.note = QLabel()
        self.note.setProperty("dim", True)
        self.note.setContentsMargins(10, 6, 10, 2)
        self.note.setMinimumWidth(1)
        self.table = make_table()
        self.table.itemChanged.connect(self._ticked)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.note)
        layout.addWidget(self.table)
        check.changed.connect(self.refresh)
        check.bench.scores_changed.connect(self.refresh)
        themes.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        rows = self.check.rows
        self.note.setText(
            "Running…"
            if self.check.running
            else "The same controller and target on every model. ▲ marks the worst score. "
            "Other models use their own default values."
        )
        if rows and rows[0].run is not None and rows[0].run.scores is not None:
            self.columns = columns_for(rows[0].run.scores)
        shape = (tuple(r.name for r in rows), tuple(self.columns))
        self.table.blockSignals(True)
        if shape != self._shape:
            self._shape = shape
            self._rebuild(rows)
        self._fill(rows)
        self.table.blockSignals(False)

    def _rebuild(self, rows: list[ModelRow]) -> None:
        t = self.table
        t.clear()
        t.setRowCount(len(rows))
        t.setColumnCount(len(self.columns) + 2)
        for i, title in enumerate(["Model", *(f"{c.title}\n{c.unit}" for c in self.columns), ""]):
            head = QTableWidgetItem(title)
            right = 1 <= i <= len(self.columns)
            side = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
            head.setTextAlignment(side | Qt.AlignmentFlag.AlignVCenter)
            t.setHorizontalHeaderItem(i, head)
        about = {e.name: e.description for e in api.list_models()}
        for i, row in enumerate(rows):
            item = text_item(row.name + (" (current)" if i == 0 else ""))
            if row.color is not None:
                item.setFlags(Flag.ItemIsEnabled | Flag.ItemIsUserCheckable)
            item.setToolTip(about.get(row.name, ""))
            t.setItem(i, 0, item)
            for j in range(len(self.columns)):
                t.setItem(i, 1 + j, text_item(right=True))
            t.setItem(i, t.columnCount() - 1, text_item())
            if i:
                use = QPushButton("Use", toolTip="Switch the scenario to this model")
                use.setProperty("link", True)
                use.setCursor(Qt.CursorShape.PointingHandCursor)
                use.setStyleSheet("text-align: left; padding-left: 12px;")
                use.clicked.connect(
                    lambda _=False, n=row.name: self.use(n), Qt.ConnectionType.QueuedConnection
                )
                t.setCellWidget(i, t.columnCount() - 1, use)
        t.horizontalHeader().setStretchLastSection(True)

    def _fill(self, rows: list[ModelRow]) -> None:
        t, theme = self.table, self.themes.theme
        for i, row in enumerate(rows):
            if row.color is not None:
                item = t.item(i, 0)
                item.setIcon(swatch(color_of(theme, row.color)))
                on = Qt.CheckState.Checked if row.visible else Qt.CheckState.Unchecked
                item.setCheckState(on)
            if self.columns:
                self._show_problem(i, row.problem)
        for j, column in enumerate(self.columns):
            scores = [r.run.scores if r.run else None for r in rows]
            numbers = [column.value(s) if s else math.nan for s in scores]
            losers = worst(numbers)
            for i, value in enumerate(numbers):
                if rows[i].problem:
                    continue
                cell = t.item(i, 1 + j)
                text = "…" if scores[i] is None else api.format_score(column.metric, value)
                cell.setText(("▲ " if i in losers else "") + text)
                set_bold(cell, i in losers)
                cell.setForeground(QColor(theme.error if i in losers else theme.text))

    def _show_problem(self, i: int, problem: str) -> None:
        """Across all columns, since there are no scores to show."""
        t = self.table
        span = len(self.columns) if problem else 1
        if t.columnSpan(i, 1) != span:
            t.setSpan(i, 1, 1, span)
        cell = t.item(i, 1)
        cell.setToolTip(problem)
        if problem:
            cell.setText(problem)
            set_bold(cell, False)
            cell.setForeground(QColor(self.themes.theme.error))
        side = Qt.AlignmentFlag.AlignLeft if problem else Qt.AlignmentFlag.AlignRight
        cell.setTextAlignment(side | Qt.AlignmentFlag.AlignVCenter)

    def use(self, name: str) -> None:
        session = self.check.bench.session
        session.set_values(edits.model_name(session.scenario, name))

    def _ticked(self, item: QTableWidgetItem) -> None:
        if item.column() == 0:
            row = self.check.rows[item.row()]
            self.check.set_visible(row.name, item.checkState() == Qt.CheckState.Checked)
