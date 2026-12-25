"""What the plots draw for one run, worked out before it reaches the window. No Qt in here."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from bathsim import api

#: The heat-up is left out of the automatic scaling until the bath is this close to its target.
NEAR_C = 0.25
#: Window for the cooling rate. The main score uses the same one.
RATE_WINDOW_MIN = 10.0


@dataclass(frozen=True)
class Line:
    """One curve: times in hours, values, and which points the automatic scaling looks at."""

    t_h: np.ndarray
    y: np.ndarray
    matters: np.ndarray


@dataclass(frozen=True)
class Trace:
    """Everything the plots show of one run."""

    end_h: float
    #: By plot: "temperature", "error", "rate" and "duty".
    lines: dict[str, Line]
    #: The target, for the plots that have one: "temperature" and "rate".
    targets: dict[str, Line]
    phases: tuple[api.Phase, ...]
    #: Averaging window of the duty curve, in minutes.
    duty_window_min: float


def trace_of(result: api.SimResult) -> Trace:
    """The curves of a simulated run."""
    t = result.t
    error = result["T_probe"] - result["setpoint"]
    near = close_to_target(t, error, result.phases)
    steady_rate = near & ~during(t, result.phases, "step")
    if not steady_rate.any():
        steady_rate = near
    mid, rate = api.cooling_rate(t, result["T_probe"], RATE_WINDOW_MIN)
    # A short run gets a shorter window, or the duty's quick changes would be averaged away.
    window = min(RATE_WINDOW_MIN, t[-1] / 60 / 100)
    duty = 100 * averaged(t, result["duty"], 60 * window)
    h = t / 3600
    return Trace(
        end_h=float(h[-1]),
        lines={
            "temperature": Line(h, result["T_probe"], np.ones(len(t), bool)),
            "error": Line(h, error, near),
            "rate": Line(mid / 3600, rate, at_times(t, steady_rate, mid)),
            "duty": Line(h, duty, near & np.isfinite(duty)),
        },
        targets={
            "temperature": _always(h, result["setpoint"]),
            "rate": _target_rate(result),
        },
        phases=result.phases,
        duty_window_min=window,
    )


def close_to_target(t: np.ndarray, error: np.ndarray, phases: tuple[api.Phase, ...]) -> np.ndarray:
    """False while the bath is still on its way after a step or at the start."""
    near = np.ones(len(t), bool)
    for i, phase in enumerate(phases):
        if i > 0 and phase.kind != "step":
            continue
        inside = np.flatnonzero((t >= phase.t_start_s) & (t < phase.t_end_s))
        arrived = np.flatnonzero(np.abs(error[inside]) <= NEAR_C)
        near[inside[: arrived[0]] if len(arrived) else inside] = False
    return near


def during(t: np.ndarray, phases: tuple[api.Phase, ...], kind: str) -> np.ndarray:
    """Which times fall in phases of a kind."""
    out = np.zeros(len(t), bool)
    for p in phases:
        if p.kind == kind:
            out |= (t >= p.t_start_s) & (t < p.t_end_s)
    return out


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
