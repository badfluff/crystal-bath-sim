"""Running the current scenario on every model, in the background."""

from __future__ import annotations

import threading
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal

from bathsim import api
from bathsim.gui.workbench import Run, Workbench, run_of

#: Wait this long after the last change, so that a moving slider doesn't start it.
QUIET_MS = 300


@dataclass
class ModelRow:
    name: str
    #: Position in the theme's list of curve colors, or None if they ran out.
    color: int | None
    run: Run | None = None
    #: Why this model can't run the scenario.
    problem: str = ""
    visible: bool = True


class ModelCheck(QObject):
    """Follows the current run, but only while someone looks."""

    changed = Signal()
    _done = Signal(int, str, object)
    _finished = Signal(int)

    def __init__(self, bench: Workbench, colors: int) -> None:
        super().__init__()
        self.bench = bench
        self.rows: list[ModelRow] = []
        self.watched = False
        #: Whether the rows belong to an older run than the current one.
        self.outdated = True
        self._colors = colors
        self._hidden: set[str] = set()
        self._round = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._timer = QTimer(self, singleShot=True, interval=QUIET_MS)
        self._timer.timeout.connect(self._start)
        self._done.connect(self._take)
        self._finished.connect(self._finish)
        bench.run_changed.connect(self._run_changed)

    @property
    def running(self) -> bool:
        return self._timer.isActive() or self._thread is not None

    def watch(self, on: bool) -> None:
        """Say whether the results are on the screen."""
        if on == self.watched:
            return
        self.watched = on
        if on and self.outdated:
            self._timer.start(0)
        elif not on:
            self._cancel()
        self.changed.emit()

    def set_visible(self, name: str, on: bool) -> None:
        (self._hidden.discard if on else self._hidden.add)(name)
        for row in self.rows:
            if row.name == name:
                row.visible = on
        self.changed.emit()

    def close(self) -> None:
        thread = self._thread
        self._cancel()
        if thread is not None:
            thread.join(10)

    def _cancel(self) -> None:
        self._timer.stop()
        self._stop.set()
        self._round += 1
        self._thread = None

    def _run_changed(self) -> None:
        self._cancel()
        self.outdated = True
        if self.bench.run is None:
            self.rows = []
            self.changed.emit()
        elif self.watched:
            self._timer.start(QUIET_MS)

    def _start(self) -> None:
        now = self.bench.run
        if now is None:
            return
        self._cancel()
        scenario = now.result.scenario
        own = scenario.model.name
        others = [e.name for e in api.list_models() if e.name != own]
        old = {row.name: row for row in self.rows}
        self.rows = [ModelRow(own, 0, now, visible=own not in self._hidden)]
        for i, name in enumerate(others, start=1):
            before = old.get(name)
            self.rows.append(
                ModelRow(
                    name,
                    i if i < self._colors else None,
                    before.run if before else None,  # shown until the new one is there
                    visible=name not in self._hidden,
                )
            )
        stop = self._stop = threading.Event()
        number = self._round

        def work() -> None:
            def tell(name: str, outcome: api.SimResult | Exception) -> None:
                good = isinstance(outcome, api.SimResult)
                if good:
                    run = run_of(outcome)
                    run.scores = outcome.metrics()
                self._done.emit(number, name, run if good else _reason(outcome))

            try:
                api.check_models(scenario, others, on_done=tell, cancel=stop.is_set)
            except api.SimulationCancelled:
                return
            self._finished.emit(number)

        self._thread = threading.Thread(target=work, name="model check", daemon=True)
        self._thread.start()
        self.changed.emit()

    def _take(self, number: int, name: str, outcome: Run | str) -> None:
        if number != self._round:
            return
        row = next(r for r in self.rows if r.name == name)
        good = isinstance(outcome, Run)
        row.run, row.problem = (outcome, "") if good else (None, outcome)
        self.changed.emit()

    def _finish(self, number: int) -> None:
        if number == self._round:
            self._thread = None
            self.outdated = False
            self.changed.emit()


def _reason(failure: Exception) -> str:
    if isinstance(failure, api.ValidationError):
        issue = failure.issues[0]
        return f"{issue.path}: {issue.message}".splitlines()[0]
    return str(failure).splitlines()[0] if str(failure) else type(failure).__name__
