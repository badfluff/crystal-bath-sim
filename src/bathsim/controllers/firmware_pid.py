"""``firmware_pid``: the PID that runs on the ESP32, copied from ``PIDController.hpp``.

The code follows the C++ closely, on purpose, so the two can be compared side by side.

    duty = P + I + D
    P = Kp · error
    D = −Kd · slope       slope of the measured temperature, from a straight-line fit
    I = sum of Ki · error · dt, but only while |error| is within ``integral_band_C``

* **D acts on the measurement, not the error,** so a setpoint change doesn't kick it. Rising and
  falling temperatures have separate gains, because the bath heats quickly but can only cool
  by itself.
* **The band** stops the integral from growing during a long heat-up (windup).
* **At the limits** (duty 0 or 1), the integral may only move back toward the usable range.

One deliberate difference: the simulator normally calls it once per PWM period, where the
firmware behind the 2025 and 2026 logs calls it at every reading. Every reading still goes
into the slope fit.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from bathsim.core.controller import Controller
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_controller

_FW = "firmware copy in project files (main.cpp), 2026-12"

#: ``kDerivBufferMax`` in the firmware: most readings kept for the slope fit.
DERIV_BUFFER_MAX = 256


@dataclass(frozen=True)
class FirmwarePIDParams(ParamsBase):
    Kp: float = param(0.05, unit="1/°C", min=0, max=1, doc="Duty per degree of error", source=_FW)
    Ki: float = param(0.0003, unit="1/(°C·s)", min=0, max=0.01, doc="Integral gain", source=_FW)
    Kd_rising: float = param(
        15, unit="s/°C", min=0, max=500, doc="Brake while the temperature rises", source=_FW
    )
    Kd_falling: float = param(
        5, unit="s/°C", min=0, max=500, doc="Push while the temperature falls", source=_FW
    )
    deriv_window_s: float = param(
        30, unit="s", min=1, max=200, doc="History used for the slope fit", source=_FW
    )
    integral_band_C: float = param(
        3, unit="°C", min=0, max=100, doc="The integral only learns within this error", source=_FW
    )


@register_controller(
    "firmware_pid",
    description="The PID from the ESP32 firmware: slope-based D, banded integral, anti-windup",
)
class FirmwarePID(Controller):
    Params = FirmwarePIDParams

    def reset(self, initial_duty=0.0):
        self._integral = _clamp(initial_duty)
        self._last_output = self._integral
        self._p_term = 0.0
        self._d_term = 0.0
        self._slope = 0.0
        self._samples: deque[tuple[float, float]] = deque(maxlen=DERIV_BUFFER_MAX)

    def update(self, ctx):
        if ctx.dt <= 0:  # the firmware skips the very first sample too
            return self._last_output
        p = self.p
        error = ctx.setpoint - ctx.measured

        # Derivative on measurement
        if ctx.readings:
            for r in ctx.readings:
                self._push_sample(r.t_sample, r.T_C)
        else:
            self._push_sample(ctx.t, ctx.measured)
        self._slope = self._window_slope()
        kd = p.Kd_rising if self._slope >= 0 else p.Kd_falling
        self._p_term = p.Kp * error
        self._d_term = -kd * self._slope

        # Integral: only near the setpoint, and never further into saturation
        within_band = abs(error) <= p.integral_band_C
        candidate = self._integral + p.Ki * error * ctx.dt if within_band else self._integral
        output = self._p_term + self._d_term + candidate
        if output >= 1.0:
            if within_band and error < 0:
                self._integral = candidate
        elif output <= 0.0:
            if within_band and error > 0:
                self._integral = candidate
        else:
            self._integral = candidate

        self._integral = _clamp(self._integral)
        self._last_output = _clamp(output)
        return self._last_output

    def telemetry(self):
        return {
            "p_term": self._p_term,
            "i_term": self._integral,
            "d_term": self._d_term,
            "slope_C_per_s": self._slope,
        }

    def _push_sample(self, t: float, y: float) -> None:
        s = self._samples
        s.append((t, y))
        while len(s) > 2 and t - s[0][0] > self.p.deriv_window_s:
            s.popleft()

    def _window_slope(self) -> float:
        """Least-squares slope of the stored readings, in °C/s."""
        s = self._samples
        n = len(s)
        if n < 2:
            return 0.0
        t0 = s[0][0]
        sum_t = sum_y = sum_tt = sum_ty = 0.0
        for ti, y in s:
            t = ti - t0
            sum_t += t
            sum_y += y
            sum_tt += t * t
            sum_ty += t * y
        denom = n * sum_tt - sum_t * sum_t
        if abs(denom) < 1e-9:
            return 0.0
        return (n * sum_ty - sum_t * sum_y) / denom


def _clamp(x: float) -> float:
    return min(max(float(x), 0.0), 1.0)
