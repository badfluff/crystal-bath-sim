"""The three simple setpoints: constant, step and ramp."""

from __future__ import annotations

from dataclasses import dataclass

from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_setpoint
from bathsim.core.setpoint import Piece, Setpoint


def _temperature(default: float, doc: str):
    return param(default, unit="°C", min=0, max=100, doc=doc)


@dataclass(frozen=True)
class ConstantParams(ParamsBase):
    T_C: float = _temperature(50, "Target temperature")


@register_setpoint("constant", description="One target for the whole run")
class Constant(Setpoint):
    Params = ConstantParams

    def pieces(self):
        return [Piece(0.0, self.p.T_C)]


@dataclass(frozen=True)
class StepParams(ParamsBase):
    from_C: float = _temperature(20, "Target before the step")
    to_C: float = _temperature(50, "Target from the step on")
    at_s: float = param(60, unit="s", min=0, max=1e7, doc="When the target changes")


@register_setpoint("step", description="Jump from one target to another")
class Step(Setpoint):
    Params = StepParams

    def pieces(self):
        return [Piece(0.0, self.p.from_C), Piece(self.p.at_s, self.p.to_C)]


@dataclass(frozen=True)
class RampParams(ParamsBase):
    from_C: float = _temperature(50, "Target before the ramp")
    to_C: float = _temperature(30, "Target after the ramp")
    rate_C_per_h: float = param(
        0.5,
        unit="°C/h",
        min=0.01,
        max=1000,
        doc="Speed of the ramp, always positive; from_C and to_C give the direction",
        log=True,
    )
    start_s: float = param(0, unit="s", min=0, max=1e7, doc="When the ramp starts")

    @property
    def duration_s(self) -> float:
        """How long the ramp takes."""
        return abs(self.to_C - self.from_C) / self.rate_C_per_h * 3600.0


@register_setpoint("ramp", description="Hold, then move at a steady rate, then hold again")
class Ramp(Setpoint):
    Params = RampParams

    def pieces(self):
        p = self.p
        rate = p.rate_C_per_h if p.to_C > p.from_C else -p.rate_C_per_h
        return [
            Piece(0.0, p.from_C),
            Piece(p.start_s, p.from_C, rate),
            Piece(p.start_s + p.duration_s, p.to_C),
        ]

    @property
    def end_s(self):
        return self.p.start_s + self.p.duration_s
