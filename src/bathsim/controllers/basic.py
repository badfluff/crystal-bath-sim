"""The simplest controllers: a fixed duty, and on/off."""

from __future__ import annotations

from dataclasses import dataclass

from bathsim.core.controller import Controller
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_controller


@dataclass(frozen=True)
class ConstantDutyParams(ParamsBase):
    duty: float = param(0.2, unit="", min=0, max=1, doc="Duty to hold, whatever the temperature")


@register_controller(
    "constant_duty", description="Ignores the temperature and holds one duty (open loop)"
)
class ConstantDuty(Controller):
    Params = ConstantDutyParams

    def update(self, ctx):
        return self.p.duty


@dataclass(frozen=True)
class BangBangParams(ParamsBase):
    hysteresis_C: float = param(
        0.5,
        unit="°C",
        min=0,
        max=10,
        doc="Full width of the band around the setpoint where the heater keeps its state "
        "(0 = plain on/off)",
    )


@register_controller(
    "bang_bang", description="Fully on below the setpoint, fully off above it, with hysteresis"
)
class BangBang(Controller):
    Params = BangBangParams

    def reset(self, initial_duty=0.0):
        self._on = initial_duty >= 0.5

    def update(self, ctx):
        half = self.p.hysteresis_C / 2
        if ctx.measured < ctx.setpoint - half:
            self._on = True
        elif ctx.measured >= ctx.setpoint + half:
            self._on = False
        return 1.0 if self._on else 0.0
