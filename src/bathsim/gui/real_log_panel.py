"""The panel for a real log: what is shown, and how far off the model is."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bathsim.gui.plots import color_of
from bathsim.gui.real_log import RealLog
from bathsim.gui.runs_panel import Flag, make_table, swatch, text_item
from bathsim.gui.theme import ThemeSwitch
from bathsim.gui.widgets import number_text

#: What can be shown, its name, and its place in the theme's list of curve colors.
ROWS = (("log", "Measured", 1), ("model", "Model, same heater duty", 2), ("run", "Current run", 0))


class RealLogPanel(QWidget):
    asked_for_file = Signal()

    def __init__(self, real: RealLog, themes: ThemeSwitch) -> None:
        super().__init__()
        self.real = real
        self.themes = themes
        self.about = QLabel()
        self.about.setMinimumWidth(1)
        self.open_button = QPushButton("Open a log…")
        self.open_button.clicked.connect(self.asked_for_file)
        top = QHBoxLayout()
        top.setContentsMargins(10, 6, 10, 4)
        top.addWidget(self.about, 1)
        top.addWidget(self.open_button)
        self.table = make_table()
        self.table.setColumnCount(4)
        self.table.setRowCount(len(ROWS))
        for i, title in enumerate(
            ("Show", "Difference\nRMS, °C", "Largest\n°C, model minus measured", "")
        ):
            head = QTableWidgetItem(title)
            side = Qt.AlignmentFlag.AlignRight if i in (1, 2) else Qt.AlignmentFlag.AlignLeft
            head.setTextAlignment(side | Qt.AlignmentFlag.AlignVCenter)
            self.table.setHorizontalHeaderItem(i, head)
        self.table.horizontalHeader().setStretchLastSection(True)
        for i, (_, title, _) in enumerate(ROWS):
            item = text_item(title)
            item.setFlags(Flag.ItemIsEnabled | Flag.ItemIsUserCheckable)
            self.table.setItem(i, 0, item)
            for j in (1, 2, 3):
                self.table.setItem(i, j, text_item(right=j < 3))
        self.table.itemChanged.connect(self._ticked)
        self.note = QLabel()
        self.note.setProperty("dim", True)
        self.note.setWordWrap(True)
        self.note.setContentsMargins(10, 2, 10, 8)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(top)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.note)
        real.changed.connect(self.refresh)
        themes.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        real, log = self.real, self.real.log
        self.table.setVisible(log is not None)
        if log is None:
            self.about.setText("Compare the model with a log of the real bath (.csv).")
            self.note.setText("")
            return
        when = f", {log.start:%Y-%m-%d %H:%M}" if log.start else ""
        name = Path(log.source_path).name if log.source_path else log.name
        self.about.setText(f"{name}{when}, {number_text(round(log.duration_s / 3600, 2))} h")
        self.note.setText(
            f"The model gets the logged heater duty and a room of {number_text(real.T_room)} °C "
            "(set under Room). A log that starts warm is assumed to have held that temperature."
        )
        self.table.blockSignals(True)
        for i, (key, _, color) in enumerate(ROWS):
            item = self.table.item(i, 0)
            item.setIcon(swatch(color_of(self.themes.theme, color)))
            on = getattr(real, f"show_{key}")
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        found = real.comparison
        self.table.item(1, 1).setText(f"{found.rms_C:.3f}" if found else "-")
        self.table.item(1, 2).setText(f"{found.worst_C:+.2f}" if found else "-")
        problem = self.table.item(1, 3)
        problem.setText(f"Not possible: {real.problem}" if real.problem else "")
        problem.setForeground(QColor(self.themes.theme.error))
        self.table.blockSignals(False)

    def _ticked(self, item: QTableWidgetItem) -> None:
        if item.column() == 0:
            self.real.show(ROWS[item.row()][0], item.checkState() == Qt.CheckState.Checked)
