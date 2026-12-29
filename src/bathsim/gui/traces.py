"""What the plots draw for one run, worked out before it reaches the window. No Qt in here."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property

import numpy as np

from bathsim import api

#: The heat-up ends when the bath stays this close to its target.
NEAR_C = 0.25
#: Windows for the cooling rate, in minutes: the ones of the main score. A log needs the longer
#: one, because the sensor's rounding disturbs short ones.
RATE_WINDOW_MIN = api.MetricOptions().rate_window_min
LOG_RATE_WINDOW_MIN = api.MetricOptions().sensor_rate_window_min
#: Times closer than this (seconds) count as equal.
TINY_S = 1e-6


@dataclass(frozen=True)
class Line:
    """One curve: times in hours, values, and which points come after the heat-up."""

    t_h: np.ndarray
    y: np.ndarray
    after_heat_up: np.ndarray


@dataclass(frozen=True)
class Trace:
    """Everything the plots show of one run."""

    end_h: float
    #: By plot: "temperature", "error", "rate" and "duty".
    lines: dict[str, Line]
    #: The target, for the plots that have one: "temperature" and "rate".
    targets: dict[str, Line]
    phases: tuple[api.Phase, ...]
    #: Window of the cooling-rate curve, in minutes.
    rate_window_min: float
    #: Works out :attr:`relay`, which is large and rarely shown.
    make_relay: Callable[[], Line]
    #: What to know about that curve.
    relay_note: str = ""

    @cached_property
    def relay(self) -> Line:
        """The heater's on (100) and off (0). Empty if nothing says when it switched."""
        return self.make_relay()

    def line(self, key: str) -> Line:
        """One of :attr:`lines`, or "relay"."""
        return self.relay if key == "relay" else self.lines[key]


def trace_of(result: api.SimResult) -> Trace:
    """The curves of a simulated run."""
    t = result.t
    error = result["T_probe"] - result["setpoint"]
    near = close_to_target(t, error, result.phases)
    when, rate = api.cooling_rate(t, result["T_probe"], RATE_WINDOW_MIN, to_the_ends=True)
    # The controller's own decisions, because the recorded points may lie further apart.
    decided, duty = result.decisions["t"], result.decisions["duty"]
    heater = result.meta["actuator_params"]

    def percent(when: np.ndarray, y: np.ndarray) -> Line:
        return Line(when / 3600, 100 * y, at_times(t, near, when))

    note = ""
    if result.meta["actuator"] == "averaged":
        note = f"the simulation spreads it evenly over each {heater['period_s']:g} s"
    h = t / 3600
    return Trace(
        end_h=float(h[-1]),
        lines={
            "temperature": Line(h, result["T_probe"], near),
            "error": Line(h, error, near),
            "rate": Line(when / 3600, rate, at_times(t, near, when)),
            "duty": percent(*held(decided, duty, t[-1])),
        },
        targets={
            "temperature": Line(h, result["setpoint"], near),
            "rate": _target_rate(result),
        },
        phases=result.phases,
        rate_window_min=RATE_WINDOW_MIN,
        make_relay=lambda: percent(*switched(decided, duty, heater["period_s"], t[-1])),
        relay_note=note,
    )


def trace_of_log(log: api.MeasuredRun) -> Trace:
    """The curves of a cleaned log of the real bath. Without a target, there is no error."""
    return _measured(log.t_s, log.T_C, log.target_C, log.duty)


def trace_of_replay(run: api.Trajectory, log: api.MeasuredRun) -> Trace:
    """The curves of a model that got the log's heater duty. Its duty isn't drawn twice."""
    target = None
    if log.target_C is not None:
        target = log.target_C[np.clip(np.searchsorted(log.t_s, run.t, "right") - 1, 0, None)]
    return _measured(run.t, run["T_probe"], target, None)


def _measured(
    t: np.ndarray, T: np.ndarray, target: np.ndarray | None, duty: np.ndarray | None
) -> Trace:
    """Nothing says where the heat-up of a log ends, so all of it counts."""
    h = t / 3600
    nothing = _always(np.zeros(0), np.zeros(0))
    lines = {"temperature": _always(h, T), "error": nothing, "duty": nothing}
    targets = {}
    if target is not None and np.isfinite(target).any():
        lines["error"] = _always(h, T - target)
        targets["temperature"] = _always(h, target)
    if duty is not None:
        lines["duty"] = _always(*held(h, 100 * duty, h[-1]))
    # Evenly spaced, because the slope is a fit over a fixed time. A model that replays the log
    # gets the log's window, so that the two can be compared.
    even = np.arange(0.0, t[-1], 1.0)
    mid, rate = api.cooling_rate(even, np.interp(even, t, T), LOG_RATE_WINDOW_MIN)
    lines["rate"] = _always(mid / 3600, rate)
    return Trace(
        float(h[-1]), lines, targets, (), LOG_RATE_WINDOW_MIN, lambda: nothing, "not in a real log"
    )


def close_to_target(t: np.ndarray, error: np.ndarray, phases: tuple[api.Phase, ...]) -> np.ndarray:
    """False while the bath is still on its way after a step or at the start.

    That includes swings around the target. If they never end, only the way up to the target counts.
    """
    near = np.ones(len(t), bool)
    for i, phase in enumerate(phases):
        if i > 0 and phase.kind != "step":
            continue
        inside = np.flatnonzero((t >= phase.t_start_s) & (t < phase.t_end_s))
        close = np.abs(error[inside]) <= NEAR_C
        if not close.any():
            end = len(close)
        elif close[-1]:
            far = np.flatnonzero(~close)
            end = far[-1] + 1 if len(far) else 0
        else:
            end = np.argmax(close)
        near[inside[:end]] = False
    return near


def at_times(t: np.ndarray, flags: np.ndarray, when: np.ndarray) -> np.ndarray:
    """``flags``, which belong to ``t``, looked up at other times."""
    if len(when) == 0:
        return np.zeros(0, bool)
    return flags[np.clip(np.searchsorted(t, when), 0, len(t) - 1)]


def held(t: np.ndarray, y: np.ndarray, end: float) -> tuple[np.ndarray, np.ndarray]:
    """The corners of a signal that keeps each value until the next, and the last to ``end``."""
    return np.append(np.repeat(t, 2)[1:], end), np.repeat(y, 2)


def switched(
    t: np.ndarray, duty: np.ndarray, period_s: float, end: float
) -> tuple[np.ndarray, np.ndarray]:
    """The corners of a relay's on (1) and off (0): on for the first ``duty`` of every period.

    ``duty`` holds from each time in ``t``, which may be partway through a period. The first
    period starts at ``t[0]``. This is what the engine's ``slow_pwm`` heater does.
    """
    grid = t[0] + period_s * np.arange(np.ceil((end - t[0]) / period_s - TINY_S))
    start = np.union1d(t, grid)
    start = start[np.diff(start, prepend=-np.inf) > TINY_S]
    d = duty[np.searchsorted(t, start + TINY_S, "right") - 1]
    period = np.floor((start - t[0] + TINY_S) / period_s)
    stop = np.append(start[1:], end)
    off = np.clip(t[0] + (period + d) * period_s, start, stop)
    # Without these two, a relay that stays off or on would still get a spike in every period.
    on = off > start + TINY_S
    ends_on = off > stop - TINY_S
    y = np.column_stack([on, on, on & ends_on, on & ends_on])
    return np.column_stack([start, off, off, stop]).ravel(), y.ravel().astype(float)


def _always(t_h: np.ndarray, y: np.ndarray) -> Line:
    return Line(t_h, y, np.ones(len(t_h), bool))


def _target_rate(result: api.SimResult) -> Line:
    """The slope of the target as a staircase. Jumps have no slope and are left out."""
    end = result.t[-1]
    corners = [p for p in result.target.pieces if p.t_start_s < end]
    starts = [p.t_start_s for p in corners]
    t = np.repeat([*starts, end], 2)[1:-1]
    return _always(t / 3600, np.repeat([p.rate_C_per_h for p in corners], 2).astype(float))
