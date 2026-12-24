"""Sensor interface: what the controller is told about the probe temperature, and when.

A sensor takes a sample every ``sample_period_s`` seconds. Each sample describes the probe at
the moment it was *started*, but only reaches the controller ``latency_s`` later, when the
conversion is finished. The run loop asks for the times, reads the model's ``T_probe`` at the
sample time, and passes it to :meth:`Sensor.measure`.

The probe's thermal lag is part of the plant model, not the sensor.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar

import numpy as np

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


class Sensor(ABC):
    """Turns the true probe temperature into readings.

    A sensor may use random noise, so each run needs its own object, or a :meth:`reset`.
    """

    #: Parameter dataclass. Must have a ``sample_period_s`` field.
    Params: ClassVar[type[ParamsBase]]

    def __init__(self, params: ParamsBase | None = None, *, seed: int = 0, **overrides: Any):
        base = params if params is not None else self.Params()
        self.p = base.replace(**overrides) if overrides else base.checked()
        self.reset(seed)

    def reset(self, seed: int = 0) -> None:
        """Start a new run. The same seed gives the same noise."""
        self._rng = np.random.default_rng(seed)

    @property
    def latency_s(self) -> float:
        """Time from taking a sample to having the reading."""
        return 0.0

    def sample_time(self, k: int) -> float:
        """When sample ``k`` (0, 1, 2, ...) is taken."""
        return k * self.p.sample_period_s

    def ready_time(self, k: int) -> float:
        """When the reading from sample ``k`` is available."""
        return self.sample_time(k) + self.latency_s

    @abstractmethod
    def measure(self, T_probe_C: float) -> float:
        """Reported temperature for a true probe temperature."""

    def read(self, k: int, T_probe_C: float) -> Reading:
        """Reading for sample ``k``, given the probe temperature at :meth:`sample_time`."""
        return Reading(self.sample_time(k), self.ready_time(k), self.measure(T_probe_C))
