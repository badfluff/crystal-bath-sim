"""What the plots draw for one run, worked out before it reaches the window. No Qt in here."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from bathsim import api

#: The heat-up ends when the bath stays this close to its target.
NEAR_C = 0.25
#: Windows for the cooling rate, in minutes: the ones of the main score. A log needs the longer
#: one, because the sensor's rounding disturbs short ones.
RATE_WINDOW_MIN = api.MetricOptions().rate_window_min
LOG_RATE_WINDOW_MIN = api.MetricOptions().sensor_rate_window_min
#: Averaging window of the heater duty, in minutes. A short run gets a shorter one.
DUTY_WINDOW_MIN = 10.0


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
    #: Windows of the duty and cooling-rate curves, in minutes.
    duty_window_min: float
    rate_window_min: float


def trace_of(result: api.SimResult) -> Trace:
    """The curves of a simulated run."""
    t = result.t
    error = result["T_probe"] - result["setpoint"]
    near = close_to_target(t, error, result.phases)
    when, rate = api.cooling_rate(t, result["T_probe"], RATE_WINDOW_MIN, to_the_ends=True)
    # A short run gets a shorter window, or the duty's quick changes would be averaged away.
    window = min(DUTY_WINDOW_MIN, t[-1] / 60 / 100)
    duty = 100 * averaged(t, result["duty"], 60 * window)
    h = t / 3600
    return Trace(
        end_h=float(h[-1]),
        lines={
            "temperature": Line(h, result["T_probe"], near),
            "error": Line(h, error, near),
            "rate": Line(when / 3600, rate, at_times(t, near, when)),
            "duty": Line(h, duty, near),
        },
        targets={
            "temperature": Line(h, result["setpoint"], near),
            "rate": _target_rate(result),
        },
        phases=result.phases,
        duty_window_min=window,
        rate_window_min=RATE_WINDOW_MIN,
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
    window = min(DUTY_WINDOW_MIN, t[-1] / 60 / 100)
    if duty is not None:
        lines["duty"] = _always(h, 100 * averaged(t, duty, 60 * window))
    # Evenly spaced, because the slope is a fit over a fixed time. A model that replays the log
    # gets the log's window, so that the two can be compared.
    even = np.arange(0.0, t[-1], 1.0)
    mid, rate = api.cooling_rate(even, np.interp(even, t, T), LOG_RATE_WINDOW_MIN)
    lines["rate"] = _always(mid / 3600, rate)
    return Trace(float(h[-1]), lines, targets, (), window, LOG_RATE_WINDOW_MIN)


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


def averaged(t: np.ndarray, y: np.ndarray, window_s: float) -> np.ndarray:
    """Mean over the window around each time. The ends use the part of the window they have."""
    known = np.isfinite(y)
    total = np.concatenate([[0.0], np.cumsum(np.where(known, y, 0.0))])
    count = np.concatenate([[0], np.cumsum(known)])
    start = np.searchsorted(t, t - window_s / 2, side="left")
    stop = np.searchsorted(t, t + window_s / 2, side="right")
    n = count[stop] - count[start]
    return np.where(n > 0, (total[stop] - total[start]) / np.maximum(n, 1), np.nan)


def _always(t_h: np.ndarray, y: np.ndarray) -> Line:
    return Line(t_h, y, np.ones(len(t_h), bool))


def _target_rate(result: api.SimResult) -> Line:
    """The slope of the target as a staircase. Jumps have no slope and are left out."""
    end = result.t[-1]
    corners = [p for p in result.target.pieces if p.t_start_s < end]
    starts = [p.t_start_s for p in corners]
    t = np.repeat([*starts, end], 2)[1:-1]
    return _always(t / 3600, np.repeat([p.rate_C_per_h for p in corners], 2).astype(float))
