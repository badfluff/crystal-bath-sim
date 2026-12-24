"""Actuator interface: turns a duty in [0, 1] into heater watts over time.

The controller picks one duty at the start of each PWM period and it holds for the whole
period (Stage 2 plan, S2-D1). An actuator answers: for this duty, what power flows between
``t0`` and ``t1``, and when does it change? The run loop pushes those changes into the model's
delay line and splits time at each one.

Periods run back to back from ``origin``. Normally ``t0`` to ``t1`` is exactly one period. Any
other interval also works, which is what replaying logs from the older firmware needs: it
could change the duty partway through a period.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from typing import Any, ClassVar

from bathsim.core.params import ParamsBase

#: Times closer than this (seconds) count as equal.
_TOL = 1e-9


class Actuator(ABC):
    """Converts duty to watts. Actuators are stateless."""

    #: Parameter dataclass. Must have ``P_rated_W`` and ``period_s`` fields.
    Params: ClassVar[type[ParamsBase]]

    def __init__(self, params: ParamsBase | None = None, **overrides: Any) -> None:
        base = params if params is not None else self.Params()
        self.p = base.replace(**overrides) if overrides else base.checked()

    @property
    def period_s(self) -> float:
        """PWM period, which is also how often the controller decides."""
        return self.p.period_s

    def power(
        self, duty: float, t0: float, t1: float, origin: float = 0.0
    ) -> list[tuple[float, float]]:
        """Heater power on ``[t0, t1)`` as ``(time, watts)`` changes.

        The first entry is always at ``t0``. Each value holds until the next entry, and the
        last one until ``t1``.

        Args:
            duty: Fraction of full power, in [0, 1]. The run loop clamps before calling.
            t0: Start of the interval, in seconds.
            t1: End of the interval.
            origin: Start time of any one PWM period.
        """
        if not 0.0 <= duty <= 1.0:  # also catches NaN
            raise ValueError(f"duty must be in [0, 1], got {duty}")
        if not t1 > t0:
            raise ValueError(f"t1 ({t1}) must be after t0 ({t0})")
        return self._power(float(duty), float(t0), float(t1), float(origin))

    @abstractmethod
    def _power(self, duty: float, t0: float, t1: float, origin: float) -> list[tuple[float, float]]:
        """Implementation of :meth:`power`, with checked arguments."""


def period_index(t: float, period: float, origin: float = 0.0) -> int:
    """Which period contains ``t``. A time a rounding error early counts as the new period."""
    return math.floor((t - origin + _TOL) / period)
