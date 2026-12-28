"""``Session``: the object an interactive front end talks to.

It holds the current scenario and adds what a window needs on top of ``simulate()``: undo,
runs in the background, pinned results, and notifications. It computes nothing itself, so a
session's result is exactly what ``simulate()`` returns. See ``docs/session.md``.

Call a session's methods from one thread (the window's). Events about a background run arrive on
the background thread.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from bathsim.core.closedloop import SimResult, SimulationCancelled
from bathsim.core.issues import Issue, ValidationError
from bathsim.core.scenario import (
    Checked,
    PreparedRun,
    Scenario,
    block_key,
    check,
    path_from,
    prepare,
    save_scenario,
    validate,
)
from bathsim.core.settings import Setting, describe_scenario

_log = logging.getLogger(__name__)

#: Default of ``Session(grace_s=...)``: a background run that is newer than this (seconds) may
#: finish even if a newer scenario waits.
GRACE_S = 0.25
#: How many steps back ``undo`` can go.
MAX_UNDO = 500

EventKind = Literal[
    "scenario", "run_started", "progress", "result", "run_failed", "cancelled", "pins"
]


@dataclass(frozen=True)
class Event:
    """Something that changed in a session.

    ========== ==============================================================================
    kind       meaning
    ========== ==============================================================================
    scenario   The current scenario, or its controller file, changed.
    run_started  A run began.
    progress   ``value`` is the finished fraction, from 0 to 1.
    result     ``value`` is the new ``SimResult``.
    run_failed ``value`` is a message.
    cancelled  The run was stopped by ``cancel()``.
    pins       A result was pinned or unpinned.
    ========== ==============================================================================
    """

    kind: EventKind
    value: Any = None


@dataclass
class _Job:
    run: PreparedRun
    in_background: bool
    stopped: bool = False
    started: float = field(default=0.0)


class Session:
    """The current scenario, its results, and its history."""

    def __init__(self, scenario: Scenario, grace_s: float = GRACE_S) -> None:
        self._scenario = scenario
        self._grace_s = grace_s
        self._undo: list[Scenario] = []
        self._redo: list[Scenario] = []
        self._edit_start: Scenario | None = None
        self._listeners: list[Callable[[Event], None]] = []
        self._pins: dict[str, SimResult] = {}
        self._result: SimResult | None = None
        self._error: str | None = None
        # Shared with the background thread, and guarded by _state.
        self._state = threading.Condition()
        self._running: _Job | None = None
        self._waiting: _Job | None = None
        self._thread: threading.Thread | None = None

    # ---- the current scenario ------------------------------------------------------------

    @property
    def scenario(self) -> Scenario:
        """The current scenario. It never changes in place; edits replace it."""
        return self._scenario

    @property
    def issues(self) -> list[Issue]:
        """Every problem with the current scenario. Runs are refused while there are errors."""
        return validate(self._scenario)

    @property
    def settings(self) -> list[Setting]:
        """Every adjustable value, for building sliders and menus."""
        return describe_scenario(self._scenario)

    def set_value(self, path: str, value: Any) -> None:
        """Change one value by path, as in ``Scenario.with_value``.

        A path that can't exist raises ``ValidationError``. A bad value is accepted and shows up
        in :attr:`issues`.
        """
        self.set_scenario(self._scenario.with_value(path, value))

    def set_values(self, values: Mapping[str, Any]) -> None:
        """Change several values as one undo step."""
        scn = self._scenario
        for path, value in values.items():
            scn = scn.with_value(path, value)
        self.set_scenario(scn)

    def set_scenario(self, scenario: Scenario) -> None:
        """Replace the whole scenario, for example with one loaded from a file."""
        if scenario == self._scenario and scenario.base_dir == self._scenario.base_dir:
            return
        if self._edit_start is None:
            self._remember(self._scenario)
        self._replace(scenario)

    def open(self, scenario: Scenario) -> None:
        """Start over with another scenario, such as one from a file.

        Unlike :meth:`set_scenario`, this can't be undone: the history and the newest result
        belong to the old scenario and are forgotten. Pinned results stay, to compare with.
        """
        self.cancel()
        self.wait()
        self._undo.clear()
        self._redo.clear()
        self._edit_start = None
        self._result = self._error = None
        self._replace(scenario)

    def choose(self, section: str, name: str | None, **values: Any) -> None:
        """Swap a block, such as ``choose("sensor", "ideal")``, and drop the old one's values.

        ``values`` are the new block's own settings. ``None`` removes an optional section, as in
        ``choose("room", None)``.
        """
        if name is None:
            self.set_value(section, None)
        elif section in ("model", "controller"):
            self.set_value(section, {"name": name, "params": values} if values else {"name": name})
        else:
            self.set_value(section, {block_key(section): name, **values})

    def choose_model(self, name: str, param_set: str = "") -> None:
        """Switch to another model, with the values of ``param_set`` or its default set."""
        self.set_value("model", {"name": name, "param_set": param_set})

    def choose_controller(
        self, name: str, file: str | Path | None = None, param_set: str = ""
    ) -> None:
        """Switch to another controller, with its default values or those of ``param_set``.

        ``file`` is your own ``.cpp`` file, found like any other path in Python (relative to the
        current folder). The scenario stores it relative to its own folder.
        """
        where = "" if file is None else path_from(file, self._scenario.base_dir)
        self.set_value("controller", {"name": name, "file": where, "param_set": param_set})

    def reload_controller(self) -> None:
        """Load an edited controller file again and tell the listeners.

        Runs always use the file as it is when they start. Call this to refresh what the front
        end shows. If the file has mistakes, :attr:`issues` lists them.
        """
        if self._scenario.controller_path() is None:
            raise ValueError("the current controller doesn't come from a file")
        self._emit("scenario")

    def save(self, path: str | Path) -> Path:
        """Write the current scenario as TOML."""
        return save_scenario(self._scenario, path)

    # ---- undo ----------------------------------------------------------------------------

    def begin_edit(self) -> None:
        """Make every change until :meth:`end_edit` one undo step (a slider being dragged)."""
        if self._edit_start is None:
            self._edit_start = self._scenario

    def end_edit(self) -> None:
        """Finish the step started by :meth:`begin_edit`."""
        start, self._edit_start = self._edit_start, None
        if start is not None and start != self._scenario:
            self._remember(start)

    @property
    def can_undo(self) -> bool:
        return bool(self._undo) or self._edit_start not in (None, self._scenario)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> bool:
        """Go back one step. Returns False if there is nothing to undo."""
        self.end_edit()
        return self._travel(self._undo, self._redo)

    def redo(self) -> bool:
        """Undo the last :meth:`undo`. Returns False if there is nothing to redo."""
        self.end_edit()
        return self._travel(self._redo, self._undo)

    def _travel(self, source: list[Scenario], target: list[Scenario]) -> bool:
        if not source:
            return False
        target.append(self._scenario)
        self._replace(source.pop())
        return True

    def _remember(self, scenario: Scenario) -> None:
        self._undo.append(scenario)
        del self._undo[:-MAX_UNDO]
        self._redo.clear()

    def _replace(self, scenario: Scenario) -> None:
        self._scenario = scenario
        self._emit("scenario")

    # ---- results -------------------------------------------------------------------------

    @property
    def result(self) -> SimResult | None:
        """The newest finished result, or None."""
        return self._result

    @property
    def error(self) -> str | None:
        """Why the latest run failed, or None if it didn't."""
        return self._error

    @property
    def is_current(self) -> bool:
        """Whether :attr:`result` belongs to the current scenario and controller file."""
        r = self._result
        if r is None or r.scenario != self._scenario:
            return False
        path = self._scenario.controller_path()
        try:
            text = None if path is None else path.read_text(encoding="utf-8")
        except OSError:
            return False
        return r.meta["controller_source"] == text

    @property
    def pinned(self) -> dict[str, SimResult]:
        """Results kept for comparison, by name."""
        return dict(self._pins)

    def pin(self, name: str) -> None:
        """Keep the newest result under a name, to compare later runs with."""
        if self._result is None:
            raise ValueError("there is no result to pin yet")
        self._pins[name] = self._result
        self._emit("pins")

    def unpin(self, name: str) -> None:
        """Forget a pinned result."""
        del self._pins[name]
        self._emit("pins")

    # ---- running -------------------------------------------------------------------------

    @property
    def running(self) -> bool:
        """Whether a run is going or waiting to start."""
        with self._state:
            return self._busy()

    def run(self) -> SimResult:
        """Run the current scenario and return its result. Stops any background run first.

        Raises:
            ValidationError: If the scenario has errors.
            SimulationCancelled: If another thread called :meth:`cancel`.
        """
        job = _Job(prepare(self._scenario), in_background=False)
        self.cancel()
        self.wait()
        with self._state:
            self._running = job
        try:
            result = self._execute(job)
        finally:
            with self._state:
                self._running = None
                self._state.notify_all()
        return result

    def check(self) -> Checked:
        """:attr:`issues` and the run that :meth:`run_async` can start, with a single check."""
        return check(self._scenario)

    def run_async(self, prepared: PreparedRun | None = None) -> None:
        """Run the current scenario in the background and return at once.

        ``prepared`` saves checking the scenario again, if :meth:`check` was called just before.
        A controller file that was saved in between is not noticed.

        If a run is already going, the newest scenario waits, replacing any that waited before.
        The run in progress may finish if it takes less than ``grace_s``, and is dropped
        after that.

        Raises:
            ValidationError: If the scenario has errors. A run in progress is left alone.
        """
        if prepared is None:
            prepared = prepare(self._scenario)
        elif prepared.scenario is not self._scenario:
            raise ValueError("this run was prepared for another scenario")
        job = _Job(prepared, in_background=True)
        with self._state:
            self._waiting = job
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="bathsim", daemon=True)
                self._thread.start()

    def cancel(self) -> None:
        """Stop the current run and forget the waiting one. No result will follow."""
        with self._state:
            waiting, self._waiting = self._waiting, None
            running = self._running
            if running is not None:
                running.stopped = True
        if waiting is not None and running is None:
            self._emit("cancelled")  # otherwise the running job reports it

    def wait(self, timeout: float | None = None) -> bool:
        """Wait until nothing is running. Returns False if ``timeout`` seconds were too few."""
        if threading.current_thread() is self._thread:
            raise RuntimeError("a listener can't wait for the run that is calling it")
        with self._state:
            return self._state.wait_for(lambda: not self._busy(), timeout)

    def _busy(self) -> bool:
        return self._running is not None or self._thread is not None

    def _work(self) -> None:
        """Background thread: run waiting jobs until there are none."""
        while True:
            with self._state:
                # A listener may have asked for this run while run() is still busy.
                self._state.wait_for(lambda: self._running is None)
                job, self._waiting = self._waiting, None
                if job is None:
                    self._thread = None
                    self._state.notify_all()
                    return
                self._running = job
            try:
                self._execute(job)
            except SimulationCancelled:
                pass
            except Exception:  # already reported as run_failed
                _log.debug("background run failed", exc_info=True)
            finally:
                with self._state:
                    self._running = None

    def _execute(self, job: _Job) -> SimResult:
        job.started = time.perf_counter()
        self._error = None
        self._emit("run_started")
        try:
            result = job.run(
                progress=lambda f: self._emit("progress", f), cancel=lambda: self._give_up(job)
            )
            if job.stopped:
                raise SimulationCancelled("cancelled just as it finished")
        except SimulationCancelled:
            if job.stopped:  # otherwise a newer scenario takes over, and will report
                self._emit("cancelled")
            raise
        except Exception as exc:
            self._error = _explain(exc)
            self._emit("run_failed", self._error)
            raise
        self._result = result
        self._emit("result", result)
        return result

    def _give_up(self, job: _Job) -> bool:
        if job.stopped:
            return True
        overtaken = job.in_background and self._waiting is not None
        return overtaken and time.perf_counter() - job.started > self._grace_s

    # ---- notifications -------------------------------------------------------------------

    def on_change(self, listener: Callable[[Event], None]) -> Callable[[], None]:
        """Call ``listener(event)`` on every change. Returns a function that stops it.

        Events of a background run arrive on the background thread. A listener that raises is
        logged and otherwise ignored.
        """
        self._listeners.append(listener)

        def stop() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return stop

    def _emit(self, kind: EventKind, value: Any = None) -> None:
        for listener in list(self._listeners):
            try:
                listener(Event(kind, value))
            except Exception:
                _log.exception("a session listener failed on %r", kind)


def _explain(exc: Exception) -> str:
    return str(exc) if isinstance(exc, ValidationError) else f"{type(exc).__name__}: {exc}"


__all__ = ["GRACE_S", "Event", "Session"]
