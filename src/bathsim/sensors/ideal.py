"""``ideal``: a perfect sensor, for separating control problems from sensor problems."""

from __future__ import annotations

from dataclasses import dataclass

from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_sensor
from bathsim.core.sensor import Sensor


@dataclass(frozen=True)
class IdealParams(ParamsBase):
    sample_period_s: float = param(
        0.82, unit="s", min=0.05, max=60, doc="Time between readings", source="same as ds18b20"
    )


@register_sensor("ideal", description="Exact probe temperature, with no rounding, noise or delay")
class Ideal(Sensor):
    Params = IdealParams

    def measure(self, T_probe_C: float) -> float:
        return float(T_probe_C)
