"""The hot plate behind its solid-state relay, simulated two ways.

* ``averaged`` spreads the power evenly: 30 % duty is a steady 54 W.
* ``slow_pwm`` switches like the real relay: 180 W for the first 30 % of the period, then 0 W.

Both deliver the same energy in every full period. They differ only in when it arrives.
"""

from __future__ import annotations

from dataclasses import dataclass

from bathsim.core.actuator import _TOL, Actuator, period_index
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_actuator


@dataclass(frozen=True)
class HeaterParams(ParamsBase):
    P_rated_W: float = param(
        180, unit="W", min=1, max=2000, doc="Heater power when fully on", source="SH-2 rating"
    )
    period_s: float = param(
        2.0,
        unit="s",
        min=0.1,
        max=600,
        doc="PWM period; the controller picks one duty per period",
        log=True,
        source="HEATER_PWM_PERIOD_MS in the firmware",
    )


@register_actuator(
    "averaged", description="Steady power of duty × rated watts for the whole period (default)"
)
class Averaged(Actuator):
    Params = HeaterParams

    def _power(self, duty, t0, t1, origin):
        return [(t0, duty * self.p.P_rated_W)]


@register_actuator(
    "slow_pwm", description="Real relay switching: fully on for duty × period, then off"
)
class SlowPWM(Actuator):
    Params = HeaterParams

    def _power(self, duty, t0, t1, origin):
        P, period = self.p.P_rated_W, self.p.period_s
        on_s = duty * period
        out: list[tuple[float, float]] = []

        def change(t: float, watts: float) -> None:
            if t >= t1 - _TOL:
                return
            if t <= t0 + _TOL:
                out[:] = [(t0, watts)]  # already in force when the interval starts
            elif out[-1][1] != watts:
                out.append((t, watts))

        for k in range(period_index(t0, period, origin), period_index(t1, period, origin) + 1):
            start = origin + k * period
            change(start, P if on_s > 0 else 0.0)
            if on_s < period:
                change(start + on_s, 0.0)
        return out
