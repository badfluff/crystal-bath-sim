"""The state behind the window: the open file, its session, and what the plots show.

Panels read from here and send their changes here. They don't know each other.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QTimer, Signal

from bathsim import api
from bathsim.gui.ranges import RangeStore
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


#: While a slider moves, runs up to this long (seconds) still reach the plots. Dropping them
#: earlier would freeze the plots until the slider stops.
GRACE_S = 1.0


@dataclass(frozen=True)
class Run:
    """A finished run with everything the window shows of it."""

    result: api.SimResult
    trace: Trace
    scores: api.Metrics


@dataclass
class Pin:
    """A run kept for comparison."""

    run: Run
    #: Position in the theme's list of curve colors. 0 is the current run's.
    color: int
    visible: bool = True


#: As many as there are curve colors besides the current run's.
MOST_PINS = 7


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
    #: A run was pinned, renamed, hidden or removed.
    pins_changed = Signal()
    #: ``status`` has a new text.
    status_changed = Signal()
    _event = Signal(object)
    _ready = Signal(object, int)

    def __init__(self, prefs: QSettings) -> None:
        super().__init__()
        self.prefs = prefs
        self.ranges = RangeStore(prefs)
        self._auto = prefs.value("run_on_change", True, type=bool)
        self.path: Path | None = None
        self.run: Run | None = None
        self.pins: dict[str, Pin] = {}
        self.current_visible = True
        self.status = ""
        self.status_is_bad = False
        starter = api.Scenario.from_dict(STARTER)
        self.saved = starter
        self._opened = 0  # counts files, to tell apart what belongs to which
        self.session = api.Session(starter, grace_s=GRACE_S)
        # Checking and showing a change takes a few milliseconds, so a fast drag is thinned out.
        self._soon = QTimer(self, singleShot=True, interval=25)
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
        self._start_with(scenario, path.resolve())
        self.prefs.setValue("last_file", str(self.path))

    def new(self) -> None:
        """Start over with a simple scenario that has no file yet."""
        self._start_with(api.Scenario.from_dict(STARTER), None)

    def _start_with(self, scenario: api.Scenario, path: Path | None) -> None:
        self.path = path
        self.saved = scenario
        self.run = None
        self.ranges.forget_automatic()
        self.session.open(scenario)
        self._opened += 1
        self.run_changed.emit()
        self.file_changed.emit()

    def save(self, path: Path) -> None:
        """Write the scenario to a file, which is then the open one."""
        self.session.save(path)
        scenario = api.load_scenario(path)
        if scenario.base_dir != self.session.scenario.base_dir:
            self.session.set_scenario(scenario)  # file names are now relative to another folder
        self.path = path.resolve()
        self.saved = scenario
        self.prefs.setValue("last_file", str(self.path))
        self.file_changed.emit()

    def saving_loses_comments(self, path: Path) -> bool:
        """Whether a file holds comments, which are not kept when it is written again."""
        try:
            lines = path.read_text("utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            return False
        return any(line.lstrip().startswith("#") or " #" in line for line in lines)

    @property
    def updating(self) -> bool:
        """Whether a change is still on its way to the panels."""
        return self._soon.isActive()

    @property
    def busy(self) -> bool:
        """Whether a change is still on its way to the panels, or a run is going."""
        return self.updating or self.session.running

    # ---- running -------------------------------------------------------------------------

    @property
    def auto(self) -> bool:
        """Whether every change starts a run."""
        return self._auto

    def set_auto(self, on: bool) -> None:
        self._auto = on
        self.prefs.setValue("run_on_change", on)
        if on and not self.session.is_current:
            self.start()

    def start(self) -> None:
        """Run the current scenario in the background."""
        try:
            self.session.run_async()
        except api.ValidationError as exc:
            self.session.cancel()  # a run in progress no longer fits what the window shows
            self._say(exc.issues[0].message.splitlines()[0], bad=True)

    def close(self) -> None:
        self.session.cancel()
        self.session.wait(5)

    # ---- pinned runs ---------------------------------------------------------------------

    def pin(self) -> str:
        """Keep the run on the plots, and return the name it got."""
        if self.run is None:
            raise ValueError("there is no run to pin yet")
        free = set(range(1, MOST_PINS + 1)) - {p.color for p in self.pins.values()}
        if not free:
            raise ValueError(f"{MOST_PINS} runs are pinned already. Remove one first")
        number = 1
        while f"Run {number}" in self.pins:
            number += 1
        self.pins[f"Run {number}"] = Pin(self.run, min(free))
        self.pins_changed.emit()
        return f"Run {number}"

    def unpin(self, name: str) -> None:
        del self.pins[name]
        self.pins_changed.emit()

    def rename_pin(self, old: str, new: str) -> None:
        """Rename a pinned run. An empty or taken name is ignored."""
        new = new.strip()
        if new and new not in self.pins:
            self.pins = {new if k == old else k: p for k, p in self.pins.items()}
        self.pins_changed.emit()

    def set_visible(self, name: str | None, on: bool) -> None:
        """Show or hide a pinned run, or with None the current one."""
        if name is None:
            self.current_visible = on
        else:
            self.pins[name].visible = on
        self.pins_changed.emit()

    def restore(self, name: str) -> None:
        """Go back to the settings of a pinned run. This can be undone."""
        self.session.set_scenario(self.pins[name].run.result.scenario)

    # ---- events --------------------------------------------------------------------------

    def _from_session(self, event: api.Event) -> None:
        """Called by the session, on the background thread during a run."""
        if event.kind == "result":
            # Scoring takes about as long as the run itself, so it is done here as well.
            self._ready.emit(run_of(event.value), self._opened)
        else:
            self._event.emit(event)

    def _handle(self, event: api.Event) -> None:
        if event.kind == "scenario":
            if not self._soon.isActive():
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
        if self._auto or self.run is None:
            self.start()
        elif not self.session.is_current:
            self._say("Changed since this run. Press F5 to run")
        else:
            self._say(_time_of(self.run))

    def _show(self, run: Run, opened: int) -> None:
        if opened != self._opened:
            return  # another file was opened in the meantime
        self.run = run
        self._say(_time_of(run))
        self.run_changed.emit()

    def _say(self, text: str, bad: bool = False) -> None:
        if (text, bad) != (self.status, self.status_is_bad):
            self.status, self.status_is_bad = text, bad
            self.status_changed.emit()


def _time_of(run: Run) -> str:
    return f"Ran in {run.result.meta['wall_time_s']:.2f} s"
