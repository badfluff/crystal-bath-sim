"""Controller interface: decide how hard to heat, using only what the real board could know.

Unlike models, controllers remember things between calls (an integral, a reading history), so
every run needs its own object or a :meth:`Controller.reset`.

A minimal controller::

    @dataclass(frozen=True)
    class PParams(ParamsBase):
        Kp: float = param(0.05, unit="1/°C", min=0, max=1, doc="Duty per degree of error")

    @register_controller("my_p", description="Proportional only")
    class MyP(Controller):
        Params = PParams

        def update(self, ctx):
            return self.p.Kp * (ctx.setpoint - ctx.measured)

The controller is called once at the start of each PWM period, and its duty holds for the
whole period (Stage 2 plan, S2-D1).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, ClassVar

from bathsim.core.params import ParamsBase
from bathsim.core.sensor import Reading


@dataclass(frozen=True)
class ControlContext:
    """Everything a controller may look at for one decision.

    The rule is that each field must also be available on the ESP32. True water and plate
    temperatures are therefore never here.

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
        signals: Other measured values by name (for example tote air temperature).
    """

    t: float
    dt: float
    setpoint: float
    measured: float
    readings: tuple[Reading, ...] | None = None
    setpoint_at: Callable[[float], float] | None = None
    setpoint_rate: float = 0.0
    signals: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if self.readings is None:
            reading = Reading(self.t, self.t, self.measured)
            object.__setattr__(self, "readings", (reading,))
        if self.setpoint_at is None:
            now = self.setpoint
            object.__setattr__(self, "setpoint_at", lambda _t: now)


class Controller(ABC):
    """Base class. Subclasses set ``Params`` and implement :meth:`update`."""

    #: Parameter dataclass.
    Params: ClassVar[type[ParamsBase]]

    def __init__(self, params: ParamsBase | None = None, **overrides: Any) -> None:
        base = params if params is not None else self.Params()
        self.p = base.replace(**overrides) if overrides else base.checked()
        self.reset()

    def reset(self, initial_duty: float = 0.0) -> None:  # noqa: B027  (optional hook)
        """Forget everything and start a new run.

        ``initial_duty`` is the duty that was already holding the bath steady, if the run
        starts that way. Controllers with an integral should start it there.
        """

    @abstractmethod
    def update(self, ctx: ControlContext) -> float:
        """Duty for the coming period. The run loop limits it to [0, 1]."""

    def telemetry(self) -> dict[str, float]:
        """Internal values worth plotting, as of the last update. Keys must not change."""
        return {}
