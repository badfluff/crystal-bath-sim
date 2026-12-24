"""``ds18b20``: the digital probe on the real bath."""

from __future__ import annotations

import math
from dataclasses import dataclass

from bathsim.core.issues import Issue
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_sensor
from bathsim.core.sensor import Sensor


@dataclass(frozen=True)
class DS18B20Params(ParamsBase):
    sample_period_s: float = param(
        0.82,
        unit="s",
        min=0.05,
        max=60,
        doc="Time between readings",
        source="median spacing in sessions 2, 4, 5 and 15",
    )
    conversion_s: float = param(
        0.75,
        unit="s",
        min=0,
        max=5,
        doc="Conversion time: how old a reading is when it arrives (0 turns this off)",
        source="12-bit conversion time used by the firmware",
    )
    resolution_C: float = param(
        0.0625,
        unit="°C",
        min=0,
        max=0.5,
        doc="Smallest step in the reading (0 = no rounding)",
        source="DS18B20 at 12 bits",
    )
    noise_std_C: float = param(
        0.0, unit="°C", min=0, max=1, doc="Random noise added before rounding (standard deviation)"
    )

    def extra_validate(self) -> list[Issue]:
        if self.conversion_s > self.sample_period_s:
            return [
                Issue(
                    "error",
                    "conversion_s",
                    f"must not exceed sample_period_s ({self.sample_period_s:g} s): "
                    "a new conversion can't start before the last one ends",
                )
            ]
        return []


@register_sensor(
    "ds18b20",
    description="The real probe: a reading every 0.82 s, 0.75 s old, in 0.0625 °C steps",
)
class DS18B20(Sensor):
    Params = DS18B20Params

    @property
    def latency_s(self) -> float:
        return self.p.conversion_s

    def measure(self, T_probe_C: float) -> float:
        T = float(T_probe_C)
        if self.p.noise_std_C > 0:
            T += self.p.noise_std_C * float(self._rng.standard_normal())
        step = self.p.resolution_C
        return math.floor(T / step + 0.5) * step if step > 0 else T
