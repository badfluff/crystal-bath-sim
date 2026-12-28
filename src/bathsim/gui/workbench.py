"""The state behind the window: the open file, its session, and what the plots show.

Panels read from here and send their changes here. They don't know each other.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QTimer, Signal

from bathsim import api
from bathsim.gui.filewatch import FileWatch
from bathsim.gui.messages import messages_of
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
#: At least this long (ms) between two checks of a changing scenario, and at most this long to
#: wait for a run in progress. A check costs the window's thread about 10 ms.
LEAST_GAP_MS, MOST_WAIT_MS = 25, 150
#: Scoring takes about as long as a run, so it starts when nothing has changed for this long (ms).
QUIET_MS = 100

_log = logging.getLogger(__name__)


@dataclass(eq=False)
class Run:
    """A finished run with everything the window shows of it."""

    result: api.SimResult
    trace: Trace
    #: None until they have been worked out.
    scores: api.Metrics | None = None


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
    return Run(result, trace_of(result))


class Workbench(QObject):
    """One open scenario. All signals arrive on the window's thread."""

    #: The scenario or its controller file changed. Several quick changes give one signal.
    scenario_changed = Signal()
    #: Another file was opened, or this one was saved.
    file_changed = Signal()
    #: A new run is ready, or the old one is gone.
    run_changed = Signal()
    #: A run got its scores.
    scores_changed = Signal()
    #: A run was pinned, renamed, hidden or removed.
    pins_changed = Signal()
    #: ``status`` has a new text.
    status_changed = Signal()
    #: The controller file was saved, but it doesn't compile.
    compile_failed = Signal()
    _compiled = Signal(object)
    _event = Signal(object)
    _ready = Signal(object, int)
    _scored = Signal(object, object)

    def __init__(self, prefs: QSettings) -> None:
        super().__init__()
        self.prefs = prefs
        self.ranges = RangeStore(prefs)
        self._auto = prefs.value("run_on_change", True, type=bool)
        self.path: Path | None = None
        self.run: Run | None = None
        self.pins: dict[str, Pin] = {}
        self.current_visible = True
        #: Problems of the scenario as of the last ``scenario_changed``. Unlike asking the
        #: session, reading this never waits for the compiler.
        self.issues: list[api.Issue] = []
        self.status = ""
        self.status_is_bad = False
        starter = api.Scenario.from_dict(STARTER)
        self.saved = starter
        self._opened = 0  # counts files, to tell apart what belongs to which
        self.session = api.Session(starter, grace_s=GRACE_S)
        # A change is checked at once if nothing is going on. During a run the changes are
        # collected, because only the newest will be run next.
        self._soon = QTimer(self, singleShot=True)
        self._soon.timeout.connect(self._scenario_settled)
        self._checked_at = -math.inf
        self._quiet = QTimer(self, singleShot=True, interval=QUIET_MS)
        self._quiet.timeout.connect(self._score_next)
        self._scoring: threading.Thread | None = None
        self._scored.connect(self._take_scores)
        self._last_scores: api.Metrics | None = None
        self._event.connect(self._handle)
        self._ready.connect(self._show)
        self._compiling: threading.Thread | None = None
        self._compiled.connect(self._use_new_controller)
        self.watch = FileWatch(self)
        self.watch.changed.connect(self._controller_saved)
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
        self.run = self._last_scores = None
        self.ranges.forget_automatic()
        self.session.open(scenario)
        self.issues = self.session.issues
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
        """Whether a change is still on its way to the panels, or a run or its scores are."""
        return self.updating or self.session.running or self.scoring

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

    def start(self, prepared: api.PreparedRun | None = None) -> None:
        """Run the current scenario in the background. ``prepared`` saves checking it again."""
        try:
            self.session.run_async(prepared)
        except api.ValidationError as exc:
            self.session.cancel()  # a run in progress no longer fits what the window shows
            first = messages_of(exc.issues, self.session.scenario.controller_path())[0]
            where = f"{first.where}: " if first.file is not None else ""
            self._say(where + first.text.splitlines()[0], bad=True)

    def close(self) -> None:
        self.watch.stop()
        if self._compiling is not None:
            self._compiling.join(10)
        self.session.cancel()
        self.session.wait(5)
        self._quiet.stop()
        if self._scoring is not None:
            self._scoring.join(10)

    # ---- the controller file -------------------------------------------------------------

    def copy_controller(self, path: Path) -> None:
        """Copy the current built-in controller to a file, and use the copy with the same values."""
        spec = self.session.scenario.controller
        own = {e.name: e.obj for e in api.list_controllers()}[spec.name].Params().to_dict()
        prefix = "controller.params."
        now = {
            s.path.removeprefix(prefix): s.value
            for s in self.session.settings
            if s.path.startswith(prefix)
        }
        api.copy_controller(spec.name, path)
        found = api.load_controller_file(path)
        self.session.begin_edit()
        self.session.choose_controller(found.name, path)
        # Saved values belong to the built-in one, so everything they changed is written out.
        changed = {prefix + k: v for k, v in now.items() if v != own[k]}
        self.session.set_values(changed)
        self.session.end_edit()

    def _controller_saved(self) -> None:
        """Compile in the background, so that the window stays usable."""
        path = self.session.scenario.controller_path()
        if path is None:
            return
        self._say(f"Compiling {path.name}")

        def work() -> None:
            try:
                found = api.load_controller_file(path)
            except ValueError:
                found = None  # the scenario's problems say why
            self._compiled.emit((path, found))

        self._compiling = threading.Thread(target=work, name="compile", daemon=True)
        self._compiling.start()

    def _use_new_controller(self, loaded: tuple[Path, type | None]) -> None:
        path, found = loaded
        scn = self.session.scenario
        if path != scn.controller_path():
            return  # another controller was chosen in the meantime
        if found is not None:
            # What the new version no longer has would only be in the way.
            have = found.Params().to_dict()
            gone = [name for name in scn.controller.params if name not in have]
            edits = {f"controller.params.{name}": None for name in gone}
            if found.name != scn.controller.name:
                edits["controller.name"] = found.name
            if edits:
                self.session.set_values(edits)
        self.session.reload_controller()
        if found is None:
            self.compile_failed.emit()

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
            self._ready.emit(run_of(event.value), self._opened)
        else:
            self._event.emit(event)

    def _handle(self, event: api.Event) -> None:
        if event.kind == "scenario":
            if self._quiet.isActive():
                self._quiet.start()  # not quiet yet
            if not self._soon.isActive():
                gap = LEAST_GAP_MS - 1000 * (time.monotonic() - self._checked_at)
                self._soon.start(MOST_WAIT_MS if self.session.running else math.ceil(max(gap, 0)))
        elif event.kind == "progress":
            if event.value < 1:
                self._say(f"Running, {100 * event.value:.0f} %")
        elif event.kind == "run_failed":
            self._say(event.value, bad=True)
            self._run_ended()
        elif event.kind == "cancelled":
            self._say("Stopped")
            self._run_ended()

    def _run_ended(self) -> None:
        """Changes that waited for the run needn't wait any longer."""
        if self._soon.isActive():
            self._soon.start(0)

    def _scenario_settled(self) -> None:
        path = self.session.scenario.controller_path()
        self.watch.watch(api.controller_files(path) if path else ())
        checked = self.session.check()
        self._checked_at = time.monotonic()
        self.issues = checked.issues
        self.scenario_changed.emit()
        if self._auto or self.run is None:
            self.start(checked.run)
        elif not self.session.is_current:
            self._say("Changed since this run. Press F5 to run")
        else:
            self._say(_time_of(self.run))

    def _show(self, run: Run, opened: int) -> None:
        if opened != self._opened:
            return  # another file was opened in the meantime
        self.run = run
        self._quiet.start()
        self._say(_time_of(run))
        self.run_changed.emit()
        self._run_ended()

    # ---- scores --------------------------------------------------------------------------

    @property
    def scores(self) -> api.Metrics | None:
        """The current run's scores. Until they are ready, those of the last run that has them."""
        return self.run.scores if self.run and self.run.scores else self._last_scores

    @property
    def scores_are_old(self) -> bool:
        """Whether :attr:`scores` still belongs to an earlier run."""
        return self.run is not None and self.run.scores is None

    @property
    def scoring(self) -> bool:
        """Whether scores are being worked out, or soon will be."""
        return self._quiet.isActive() or self._scoring is not None

    def _score_next(self) -> None:
        """Score one run in the background: the current one first, then pinned ones."""
        if self._scoring is not None:
            return  # it calls this again when it is done
        if self.updating or self.session.running:
            self._quiet.start()
            return
        runs = [self.run, *(p.run for p in self.pins.values())]
        run = next((r for r in runs if r is not None and r.scores is None), None)
        if run is None:
            return

        def work() -> None:
            scores = None
            try:
                scores = run.result.metrics()
            except Exception:
                _log.exception("scoring failed")
            finally:
                self._scored.emit(run, scores)

        self._scoring = threading.Thread(target=work, name="scores", daemon=True)
        self._scoring.start()

    def _take_scores(self, run: Run, scores: api.Metrics | None) -> None:
        self._scoring = None
        if scores is None:
            return
        run.scores = scores
        if run is self.run:
            self._last_scores = scores
        self.scores_changed.emit()
        self._score_next()

    def _say(self, text: str, bad: bool = False) -> None:
        if (text, bad) != (self.status, self.status_is_bad):
            self.status, self.status_is_bad = text, bad
            self.status_changed.emit()


def _time_of(run: Run) -> str:
    return f"Ran in {run.result.meta['wall_time_s']:.2f} s"
