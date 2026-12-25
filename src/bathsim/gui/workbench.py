"""The state behind the window: the open file, its session, and what the plots show.

Panels read from here and send their changes here. They don't know each other.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QTimer, Signal

from bathsim import api
from bathsim.gui.traces import Trace, trace_of

#: What a new window shows if there is no file to open: heat up, settle, cool.
STARTER = {
    "controller": {"name": "firmware_pid", "params": {"Ki": 0.00002}},
    "setpoint": {
        "kind": "recipe",
        "segments": [
            {"kind": "step", "to_C": 55, "duration_h": 4},
            {"kind": "ramp", "to_C": 45, "rate_C_per_h": 0.5},
        ],
    },
    "sim": {"record_dt_s": 10},
}


@dataclass(frozen=True)
class Run:
    """A finished run with everything the window shows of it."""

    result: api.SimResult
    trace: Trace
    scores: api.Metrics


def run_of(result: api.SimResult) -> Run:
    return Run(result, trace_of(result), result.metrics())


class Workbench(QObject):
    """One open scenario. All signals arrive on the window's thread."""

    #: The scenario or its controller file changed. Several quick changes give one signal.
    scenario_changed = Signal()
    #: Another file was opened, or this one was saved.
    file_changed = Signal()
    #: A new run is ready, or the old one is gone.
    run_changed = Signal()
    #: ``status`` has a new text.
    status_changed = Signal()
    _event = Signal(object)
    _ready = Signal(object)

    def __init__(self, prefs: QSettings) -> None:
        super().__init__()
        self.prefs = prefs
        self.path: Path | None = None
        self.run: Run | None = None
        self.status = ""
        self.status_is_bad = False
        starter = api.Scenario.from_dict(STARTER)
        self.saved = starter
        self.session = api.Session(starter)
        self._soon = QTimer(self, singleShot=True, interval=0)
        self._soon.timeout.connect(self._scenario_settled)
        self._event.connect(self._handle)
        self._ready.connect(self._show)
        self.session.on_change(self._from_session)

    # ---- files ---------------------------------------------------------------------------

    @property
    def edited(self) -> bool:
        """Whether the scenario differs from its file."""
        return self.session.scenario != self.saved

    @property
    def name(self) -> str:
        return self.path.name if self.path else "New scenario"

    def open(self, path: Path) -> None:
        """Open a scenario file. Raises ``OSError`` or ``ValidationError`` if it can't be read."""
        scenario = api.load_scenario(path)
        self.path = path.resolve()
        self.saved = scenario
        self.prefs.setValue("last_file", str(self.path))
        self.run = None
        self.session.open(scenario)
        self.run_changed.emit()
        self.file_changed.emit()

    # ---- running -------------------------------------------------------------------------

    def start(self) -> None:
        """Run the current scenario in the background."""
        problems = [i for i in self.session.issues if i.severity == "error"]
        if problems:
            self.session.cancel()  # its result would no longer fit what the window shows
            self._say(str(problems[0].message).splitlines()[0], bad=True)
            return
        self.session.run_async()

    def close(self) -> None:
        self.session.cancel()
        self.session.wait(5)

    # ---- events --------------------------------------------------------------------------

    def _from_session(self, event: api.Event) -> None:
        """Called by the session, on the background thread during a run."""
        if event.kind == "result":
            # Scoring takes about as long as the run itself, so it is done here as well.
            self._ready.emit(run_of(event.value))
        else:
            self._event.emit(event)

    def _handle(self, event: api.Event) -> None:
        if event.kind == "scenario":
            self._soon.start()
        elif event.kind == "progress":
            if event.value < 1:
                self._say(f"Running, {100 * event.value:.0f} %")
        elif event.kind == "run_failed":
            self._say(event.value, bad=True)
        elif event.kind == "cancelled":
            self._say("Stopped")

    def _scenario_settled(self) -> None:
        self.scenario_changed.emit()
        self.start()

    def _show(self, run: Run) -> None:
        if run.result is not self.session.result:
            return  # another file was opened, or a newer run is already here
        self.run = run
        self._say(f"Ran in {run.result.meta['wall_time_s']:.2f} s")
        self.run_changed.emit()

    def _say(self, text: str, bad: bool = False) -> None:
        if (text, bad) != (self.status, self.status_is_bad):
            self.status, self.status_is_bad = text, bad
            self.status_changed.emit()
