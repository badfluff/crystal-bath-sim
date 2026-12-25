"""Controllers: C++ classes in compiled libraries, seen from Python.

During a run the engine calls the library directly, without Python in between. The class here
describes a controller and its parameters. It can also make single decisions, for tests and for
replaying logs.

How to write a controller is explained in docs/cpp-controllers.md.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar

from bathsim import engine
from bathsim.core.params import ParamsBase


@dataclass(frozen=True)
class Reading:
    """One finished sensor reading.

    Attributes:
        t_sample: When the probe temperature was taken, in seconds.
        t_ready: When the controller could first see it, in seconds.
        T_C: Reported temperature.
    """

    t_sample: float
    t_ready: float
    T_C: float


@dataclass(frozen=True)
class ControlContext:
    """Everything a controller may look at for one decision: ``Context`` in ``controller.hpp``.

    Attributes:
        t: Time now, in seconds.
        dt: Seconds since the previous decision (0 if there was none).
        setpoint: Target temperature now.
        measured: Newest finished sensor reading.
        readings: Every reading that arrived since the previous decision, oldest first.
            Empty if none arrived. Default: one reading of ``measured`` taken now.
        setpoint_at: Target at any time, so a controller can look ahead along a ramp. By
            default it returns the current setpoint for every time.
        setpoint_rate: Slope of the target now, in °C per hour (negative while cooling, 0 in a
            hold). At a corner, it is the slope that follows.
    """

    t: float
    dt: float
    setpoint: float
    measured: float
    readings: tuple[Reading, ...] | None = None
    setpoint_at: Callable[[float], float] | None = None
    setpoint_rate: float = 0.0

    def __post_init__(self) -> None:
        if self.readings is None:
            reading = Reading(self.t, self.t, self.measured)
            object.__setattr__(self, "readings", (reading,))
        if self.setpoint_at is None:
            now = self.setpoint
            object.__setattr__(self, "setpoint_at", lambda _t: now)


class Controller(engine.Block):
    """A controller with its parameters. :func:`controller_class` makes a subclass for each."""

    library: ClassVar[Any]

    def __init__(self, params: ParamsBase | None = None, **overrides: Any) -> None:
        super().__init__(params, **overrides)
        self.reset()

    def reset(self, initial_duty: float = 0.0) -> None:
        """Forget everything and start again, from a duty that already holds the bath steady."""
        values = list(engine.numbers(self.p).values())
        self._cpp = engine.CompiledController(self.library, values)
        self._cpp.reset(initial_duty)

    def update(self, ctx: ControlContext) -> float:
        """The duty for the coming period, before it is limited to 0..1."""
        return self._cpp.update(
            t=ctx.t,
            dt=ctx.dt,
            setpoint=ctx.setpoint,
            measured=ctx.measured,
            readings=[(r.t_sample, r.t_ready, r.T_C) for r in ctx.readings],
            setpoint_rate=ctx.setpoint_rate,
            setpoint_at=ctx.setpoint_at,
        )

    def telemetry(self) -> dict[str, float]:
        """Internal values worth plotting, as of the last update."""
        return dict(zip(self.library.telemetry_names, self._cpp.telemetry(), strict=True))


def controller_class(library: Any) -> type[Controller]:
    """The Python class for a loaded :data:`~bathsim.engine.ControllerLibrary`."""
    title = engine.title(library.name)
    body = {
        "name": library.name,
        "library": library,
        "Params": engine.params_class(title, library.params),
        "__doc__": library.doc,
    }
    return type(title, (Controller,), body)


__all__ = ["ControlContext", "Controller", "Reading", "controller_class"]
