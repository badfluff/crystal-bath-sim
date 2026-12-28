"""Every score of every visible run, for one segment or all of them."""

from __future__ import annotations

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLabel, QVBoxLayout, QWidget

from bathsim import api
from bathsim.gui.compare import best, comparable
from bathsim.gui.plots import color_of
from bathsim.gui.runs_panel import make_table, set_bold, swatch, text_item
from bathsim.gui.segment_bar import describe_phase
from bathsim.gui.theme import ThemeSwitch
from bathsim.gui.widgets import ChoiceBox
from bathsim.gui.workbench import Workbench

#: These say what the heater did. Lower isn't better.
NEUTRAL = ("duty_mean", "duty_at_zero", "duty_at_full")
SIGNALS = [("true", "true temperature"), ("measured", "sensor readings")]


class ScoresPanel(QWidget):
    def __init__(self, bench: Workbench, themes: ThemeSwitch) -> None:
        super().__init__()
        self.bench = bench
        self.themes = themes
        self.segment: int | None = None
        self.signal = "true"
        self._on_screen = False
        self.table = make_table()
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.note = QLabel()
        self.note.setProperty("dim", True)
        self.source = ChoiceBox()
        self.source.show_choice(SIGNALS, self.signal)
        self.source.setMinimumContentsLength(16)
        self.source.setToolTip(
            "True: for comparing controllers. Sensor: for comparing with a log of the real bath."
        )
        self.source.chosen.connect(self._set_signal)
        top = QHBoxLayout()
        top.setContentsMargins(10, 4, 10, 2)
        top.addWidget(self.note, 1)
        top.addWidget(QLabel("Scored on the"))
        top.addWidget(self.source)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(top)
        layout.addWidget(self.table)
        for signal in (
            bench.run_changed,
            bench.scores_changed,
            bench.pins_changed,
            themes.changed,
        ):
            signal.connect(self.refresh)

    def set_on_screen(self, on: bool) -> None:
        """Only a table that can be seen is kept up to date."""
        self._on_screen = on
        self.refresh()

    def set_segment(self, i: int | None) -> None:
        """Show one segment, or with None all of them."""
        self.segment = i
        self.refresh()

    def _set_signal(self, signal: str) -> None:
        self.signal = signal
        self.refresh()

    def runs(self) -> list[tuple[str, int, api.Metrics]]:
        """The scores of the visible runs that can be compared with the first one."""
        b = self.bench
        out = [("Current", 0, b.scores)] if b.run is not None and b.current_visible else []
        out += [(name, p.color, p.run.scores) for name, p in b.pins.items() if p.visible]
        out = [r for r in out if r[2] is not None]
        return [r for r in out if comparable(r[2], out[0][2])]

    def refresh(self) -> None:
        if not self._on_screen:
            return
        runs, t = self.runs(), self.table
        t.clear()
        t.setRowCount(0)
        t.setColumnCount(2 + len(runs))
        t.setHorizontalHeaderLabels(["Score", "", *(name for name, *_ in runs)])
        if not runs:
            self.note.setText("")
            return
        for i, (_, color, _) in enumerate(runs):
            t.horizontalHeaderItem(2 + i).setIcon(swatch(color_of(self.themes.theme, color)))
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        scores = runs[0][2]
        only = self.segment if self.segment in range(len(scores.scores)) else None
        self.note.setText(
            "Click a segment above the plots to see only its scores."
            if only is None and len(scores.scores) > 1
            else ""
        )
        for phase in range(len(scores.scores)) if only is None else (only,):
            self._add_phase(phase, [s for *_, s in runs])

    def _add_phase(self, phase: int, runs: list[api.Metrics]) -> None:
        t = self.table
        row = t.rowCount()
        t.insertRow(row)
        head = text_item(f"{phase + 1} · {describe_phase(runs[0].scores[phase].phase)}")
        set_bold(head, True)
        t.setItem(row, 0, head)
        t.setSpan(row, 0, 1, t.columnCount())
        options = runs[0].options.to_dict()
        for name in runs[0].scores[phase].names():
            values = [m.get(phase, name, self.signal) for m in runs]
            if all(v != v for v in values):  # NaN: this score needs the other temperature
                continue
            row = t.rowCount()
            t.insertRow(row)
            info = api.METRICS[name]
            t.setItem(row, 0, text_item(f"   {info.label.format(**options)}"))
            unit = text_item(info.unit)
            unit.setForeground(QColor(self.themes.theme.dim))
            t.setItem(row, 1, unit)
            distances = [abs(v) for v in values]  # a mean error of -1 is worse than 0.1
            old = self.bench.scores_are_old and self.bench.current_visible
            winners = set() if old or name in NEUTRAL else best(distances)
            for i, value in enumerate(values):
                cell = text_item(api.format_score(name, value), right=True)
                set_bold(cell, i in winners)
                if old and i == 0:
                    cell.setForeground(QColor(self.themes.theme.dim))
                t.setItem(row, 2 + i, cell)
