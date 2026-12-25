"""A log of the real bath, and the current model's answer to the same heater duty."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal

from bathsim import api
from bathsim.gui import edits
from bathsim.gui.traces import Trace, trace_of_log, trace_of_replay
from bathsim.gui.workbench import Workbench


class RealLog(QObject):
    """Follows the scenario's model, but only while someone looks.

    A few hours of log take the model milliseconds, so this needs no thread.
    """

    changed = Signal()

    def __init__(self, bench: Workbench) -> None:
        super().__init__()
        self.bench = bench
        self.watched = False
        self.log: api.MeasuredRun | None = None
        self.trace: Trace | None = None
        self.replay: Trace | None = None
        self.comparison: api.LogComparison | None = None
        #: Why there is no comparison.
        self.problem = ""
        self.show_log = self.show_model = True
        self.show_run = False
        bench.scenario_changed.connect(self._scenario_changed)

    def open(self, path: Path) -> None:
        """Load a log. Raises ``OSError`` or ``ValueError`` if that isn't possible."""
        log = api.clean_log(api.load_log(path))
        self.log, self.trace = log, trace_of_log(log)
        self._compare()

    def close(self) -> None:
        self.log = self.trace = self.replay = self.comparison = None
        self.problem = ""
        self.changed.emit()

    @property
    def T_room(self) -> float:
        return edits.room_C(self.bench.session.scenario)

    def watch(self, on: bool) -> None:
        """Say whether the results are on the screen."""
        if on != self.watched:
            self.watched = on
            self._compare() if on else self.changed.emit()

    def show(self, what: str, on: bool) -> None:
        """Show or hide ``"log"``, ``"model"`` or ``"run"``."""
        setattr(self, f"show_{what}", on)
        self.changed.emit()

    def _scenario_changed(self) -> None:
        if self.watched and self.log is not None:
            self._compare()

    def _compare(self) -> None:
        self.comparison = self.replay = None
        self.problem = ""
        if self.log is not None:
            try:
                self.comparison = api.compare_with_log(
                    self.bench.session.scenario, self.log, self.T_room
                )
                self.replay = trace_of_replay(self.comparison.trajectory, self.log)
            except (ValueError, RuntimeError) as exc:
                text = exc.issues[0].message if isinstance(exc, api.ValidationError) else str(exc)
                self.problem = text.splitlines()[0]
        self.changed.emit()
