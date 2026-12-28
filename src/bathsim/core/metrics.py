"""Scores for a run: how closely and how smoothly the bath followed its target.

Each stretch of the target (a :class:`Phase`) is scored by itself, because overshoot means
nothing on a ramp and a cooling rate means nothing in a hold. Every score is computed twice:

* ``"true"``: the model's exact probe temperature. Use this to compare controllers.
* ``"measured"``: the sensor's readings. Use this to compare with a log from the real bath.

:func:`score_phase` works on plain arrays, so it can score a hardware log too. Definitions and
limits are explained in ``docs/metrics.md``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from bathsim.core.params import ParamsBase, param
from bathsim.core.setpoint import Phase

if TYPE_CHECKING:
    from bathsim.core.closedloop import SimResult

Signal = Literal["true", "measured"]

#: Fewest samples a sliding window may hold.
_MIN_SAMPLES = 5
#: Times closer than this (seconds) count as equal.
_TOL = 1e-6


@dataclass(frozen=True)
class MetricOptions(ParamsBase):
    """Windows and thresholds used by the metrics."""

    rate_window_min: float = param(
        3, unit="min", min=1, max=600, doc="Window for the main cooling-rate error", log=True
    )
    sensor_rate_window_min: float = param(
        10,
        unit="min",
        min=1,
        max=600,
        doc="The same for sensor readings, which are rounded",
        log=True,
    )
    long_window_min: float = param(
        60, unit="min", min=1, max=1440, doc="Window for the overall cooling-rate error", log=True
    )
    ramp_start_h: float = param(
        1, unit="h", min=0, max=48, doc="Start of a ramp left out of the 'after start' score"
    )
    reversal_C: float = param(
        0.05, unit="°C", min=0.001, max=5, doc="Smallest move the wrong way that counts", log=True
    )
    settle_band_C: float = param(
        0.25, unit="°C", min=0.01, max=10, doc="Settled means staying this close to the target"
    )
    smooth_s: float = param(
        60, unit="s", min=0, max=3600, doc="Readings are averaged this long to count reversals"
    )


@dataclass(frozen=True)
class MetricInfo:
    """What a metric is called and how to show it. Labels may name an option in braces."""

    label: str
    unit: str
    digits: int = 3


#: Every metric, in display order. Values that don't apply are NaN. A bath that never settles
#: has a settling time of infinity.
METRICS: dict[str, MetricInfo] = {
    "rate_error_rms_C_per_h": MetricInfo("Rate error over {rate_window_min:g} min, RMS", "°C/h"),
    "rate_error_worst_C_per_h": MetricInfo(
        "Rate error over {rate_window_min:g} min, worst", "°C/h"
    ),
    "rate_error_worst_after_start_C_per_h": MetricInfo(
        "  worst after the first {ramp_start_h:g} h", "°C/h"
    ),
    "rate_error_long_rms_C_per_h": MetricInfo(
        "Rate error over {long_window_min:g} min, RMS", "°C/h"
    ),
    "reversals": MetricInfo("Reversals", "", 0),
    "largest_reversal_C": MetricInfo("Largest move the wrong way", "°C"),
    "overshoot_C": MetricInfo("Overshoot", "°C"),
    "settling_h": MetricInfo("Settling time", "h", 2),
    "steady_error_C": MetricInfo("Steady error (last quarter)", "°C"),
    "ripple_rms_C": MetricInfo("Ripple, RMS", "°C"),
    "ripple_pp_C": MetricInfo("Ripple, peak to peak", "°C"),
    "mean_error_C": MetricInfo("Mean error (+ is too warm)", "°C"),
    "rms_error_C": MetricInfo("RMS error", "°C"),
    "duty_mean": MetricInfo("Mean duty", "%", 1),
    "duty_at_zero": MetricInfo("Time at 0% duty", "%", 1),
    "duty_at_full": MetricInfo("Time at 100% duty", "%", 1),
}


# ------------------------------------------------------------------------------------------
# Building blocks
# ------------------------------------------------------------------------------------------


def sliding_slope(t: np.ndarray, y: np.ndarray, window_s: float) -> tuple[np.ndarray, np.ndarray]:
    """Least-squares slope of ``y`` per hour in every full window, and each window's start time.

    A window starts at each sample and reaches ``window_s`` ahead. Windows that don't fit, or
    hold fewer than five samples, are left out. Samples need not be evenly spaced.
    """
    if len(t) < _MIN_SAMPLES:
        return np.empty(0), np.empty(0)
    start = np.arange(len(t))
    stop = np.searchsorted(t, t + window_s + _TOL, side="right")
    n = stop - start
    ok = (t + window_s <= t[-1] + _TOL) & (n >= _MIN_SAMPLES)
    start, stop, n = start[ok], stop[ok], n[ok]
    # Running sums make the cost independent of the window. Centering keeps them accurate.
    th = (t - t.mean()) / 3600.0
    yc = y - y.mean()

    def total(v: np.ndarray) -> np.ndarray:
        c = np.concatenate([[0.0], np.cumsum(v)])
        return c[stop] - c[start]

    st, sy = total(th), total(yc)
    slope = (total(th * yc) - st * sy / n) / (total(th * th) - st * st / n)
    return slope, t[start]


def cooling_rate(
    t: np.ndarray, T: np.ndarray, window_min: float = 3.0, *, to_the_ends: bool = False
) -> tuple[np.ndarray, np.ndarray]:
    """How fast ``T`` changes, as a curve: times in seconds and slopes in °C/h.

    Each slope is a straight-line fit over ``window_min``, as in the rate-error scores, and
    belongs to the middle of its window. So the curve starts and ends half a window inside.

    With ``to_the_ends``, the slope of a parabola through the first and last window fills
    those two gaps. A line would be wrong there: only in the middle of a window does a bend
    not change its slope. Leave it off for sensor readings, whose rounding a parabola follows.
    """
    slope, start = sliding_slope(t, T, 60 * window_min)
    middle = start + 30 * window_min
    if not to_the_ends or len(slope) == 0:
        return middle, slope
    first = t <= start[0] + 60 * window_min + _TOL
    last = t >= t[-1] - 60 * window_min - _TOL
    before, after = t[t < middle[0] - _TOL], t[t > middle[-1] + _TOL]
    return (
        np.concatenate([before, middle, after]),
        np.concatenate(
            [_bent_slope(t[first], T[first], before), slope, _bent_slope(t[last], T[last], after)]
        ),
    )


def _bent_slope(t: np.ndarray, T: np.ndarray, when: np.ndarray) -> np.ndarray:
    """Slope per hour, at the times ``when``, of the parabola that fits ``T`` best."""
    middle = t.mean()
    bend, slope, _ = np.polyfit((t - middle) / 3600, T, 2)
    return slope + 2 * bend * (when - middle) / 3600


def count_reversals(y: np.ndarray, threshold: float) -> int:
    """How often ``y``, which should be falling, climbs more than ``threshold``.

    It must fall by more than ``threshold`` again before another climb counts.
    """
    count, climbing = 0, False
    extreme = math.inf  # lowest value while falling, highest while climbing
    for v in y.tolist():
        if climbing:
            if v > extreme:
                extreme = v
            elif extreme - v > threshold:
                climbing, extreme = False, v
        elif v < extreme:
            extreme = v
        elif v - extreme > threshold:
            count, climbing, extreme = count + 1, True, v
    return count


def moving_average(t: np.ndarray, y: np.ndarray, window_s: float) -> np.ndarray:
    """Mean of ``y`` over the last ``window_s`` seconds, from the first full window on."""
    if window_s <= 0 or len(t) == 0 or t[-1] - t[0] < window_s:
        return y
    c = np.concatenate([[0.0], np.cumsum(y - y[0])])
    stop = np.arange(1, len(t) + 1)
    start = np.searchsorted(t, t - window_s + _TOL)
    return (y[0] + (c[stop] - c[start]) / (stop - start))[t - t[0] >= window_s - _TOL]


# ------------------------------------------------------------------------------------------
# Scoring
# ------------------------------------------------------------------------------------------


def score_phase(
    phase: Phase,
    t: np.ndarray,
    T: np.ndarray,
    target: np.ndarray,
    *,
    options: MetricOptions | None = None,
    readings: bool = False,
) -> dict[str, float]:
    """Temperature metrics of one phase.

    Args:
        phase: Which stretch of time to score, and what the target does in it.
        t: Times in seconds, increasing. Samples outside the phase are ignored.
        T: Temperatures at those times.
        target: Target temperatures at those times.
        options: Windows and thresholds.
        readings: Whether ``T`` comes from a sensor. Its rounding calls for a longer window
            for the rate error, and for averaging before reversals are counted.
    """
    o = (options or MetricOptions()).checked()
    # A jump at the end belongs to the next phase, so the last instant is left out.
    keep = (t >= phase.t_start_s - _TOL) & (t < phase.t_end_s - _TOL)
    t, T, e = t[keep], T[keep], (T - target)[keep]
    if len(t) == 0:
        return {}
    out = {"rms_error_C": _rms(e)}
    if phase.kind != "step":  # in a step, the heat-up would swamp it
        out["mean_error_C"] = float(e.mean())
    if phase.kind == "ramp":
        window = o.sensor_rate_window_min if readings else o.rate_window_min
        slope, start = sliding_slope(t, e, 60 * window)
        late = slope[start >= phase.t_start_s + 3600 * o.ramp_start_h - _TOL]
        falling = T if phase.T_end_C < phase.T_start_C else -T
        smoothed = moving_average(t, falling, o.smooth_s) if readings else falling
        out |= {
            "rate_error_rms_C_per_h": _rms(slope),
            "rate_error_worst_C_per_h": _worst(slope),
            "rate_error_worst_after_start_C_per_h": _worst(late),
            "rate_error_long_rms_C_per_h": _rms(sliding_slope(t, e, 60 * o.long_window_min)[0]),
            "reversals": count_reversals(smoothed, o.reversal_C),
            "largest_reversal_C": float(np.max(smoothed - np.minimum.accumulate(smoothed))),
        }
    else:
        last_quarter = t >= phase.t_end_s - 0.25 * phase.duration_s
        out["steady_error_C"] = float(e[last_quarter].mean()) if last_quarter.any() else math.nan
    if phase.kind == "step":
        outside = np.flatnonzero(np.abs(e) > o.settle_band_C)
        if len(outside) == 0:
            settled = 0.0
        elif outside[-1] == len(t) - 1:
            settled = math.inf
        else:
            settled = (t[outside[-1] + 1] - phase.t_start_s) / 3600
        past_target = e if e[0] <= 0 else -e
        out |= {"overshoot_C": max(float(past_target.max()), 0.0), "settling_h": float(settled)}
    elif len(t) >= _MIN_SAMPLES:
        x = t - t.mean()
        ripple = e - e.mean() - x * (x @ e) / (x @ x)
        out |= {"ripple_rms_C": _rms(ripple), "ripple_pp_C": float(np.ptp(ripple))}
    return out


def _rms(x: np.ndarray) -> float:
    return math.sqrt(float(np.mean(x * x))) if len(x) else math.nan


def _worst(x: np.ndarray) -> float:
    return float(np.max(np.abs(x))) if len(x) else math.nan


def _score_duty(phase: Phase, t: np.ndarray, duty: np.ndarray, t_end: float) -> dict[str, float]:
    """Duty in percent, weighted by how much of the phase each decision covers."""
    lo = np.clip(t, phase.t_start_s, phase.t_end_s)
    hi = np.clip(np.append(t[1:], t_end), phase.t_start_s, phase.t_end_s)
    w = hi - lo
    if w.sum() <= 0:
        return {}
    w = 100 * w / w.sum()
    return {
        "duty_mean": float(w @ duty),
        "duty_at_zero": float(w[duty <= 0].sum()),
        "duty_at_full": float(w[duty >= 1].sum()),
    }


@dataclass(frozen=True)
class PhaseScore:
    """One phase with its scores, by metric name (see :data:`METRICS`)."""

    phase: Phase
    true: dict[str, float]
    measured: dict[str, float]

    def names(self) -> list[str]:
        """Metrics that apply to this phase, in display order."""
        return [m for m in METRICS if m in self.true or m in self.measured]


@dataclass(frozen=True)
class Metrics:
    """Scores of one run, phase by phase. ``str()`` gives a readable table."""

    scores: tuple[PhaseScore, ...]
    options: MetricOptions

    def get(self, phase: int, name: str, signal: Signal = "true") -> float:
        """One value. Phases count from 0. NaN if the metric doesn't apply to that phase."""
        if name not in METRICS:
            raise KeyError(f"no metric {name!r}; have {list(METRICS)}")
        return getattr(self.scores[phase], signal).get(name, math.nan)

    def __str__(self) -> str:
        columns = {"true": lambda s: s.true, "measured": lambda s: s.measured}
        cells = [(k, [f(s) for s in self.scores]) for k, f in columns.items()]
        return _table(self.scores, cells, self.options, "true", note=True)

    def to_csv(self, path: str | Path) -> Path:
        """One row per value: phase, kind, start_h, end_h, signal, metric, value."""
        path = Path(path)
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["phase", "kind", "start_h", "end_h", "signal", "metric", "value"])
            for i, s in enumerate(self.scores):
                p = s.phase
                where = [i, p.kind, f"{p.t_start_s / 3600:.6g}", f"{p.t_end_s / 3600:.6g}"]
                for signal, values in (("true", s.true), ("measured", s.measured)):
                    for name in s.names():
                        if name in values:
                            w.writerow([*where, signal, name, f"{values[name]:.10g}"])
        return path


@dataclass(frozen=True)
class Comparison:
    """Scores of several runs side by side. ``str()`` gives a readable table."""

    runs: dict[str, Metrics]
    signal: Signal = "true"

    def get(self, phase: int, name: str) -> dict[str, float]:
        """One metric of one phase, for every run."""
        return {label: m.get(phase, name, self.signal) for label, m in self.runs.items()}

    def __str__(self) -> str:
        first = next(iter(self.runs.values()))
        columns = [
            (label, [getattr(s, self.signal) for s in m.scores]) for label, m in self.runs.items()
        ]
        return _table(first.scores, columns, first.options, self.signal)


def compute_metrics(result: SimResult, options: MetricOptions | None = None) -> Metrics:
    """Score every phase of a closed-loop run."""
    o = (options or MetricOptions()).checked()
    t, t_read = result.t, result.readings["t_sample"]
    true = (t, result["T_probe"], result["setpoint"])
    measured = (t_read, result.readings["T_C"], result.target.values(t_read))
    scores = []
    for phase in result.phases:
        duty = _score_duty(phase, result.decisions["t"], result.decisions["duty"], t[-1])
        scores.append(
            PhaseScore(
                phase,
                score_phase(phase, *true, options=o) | duty,
                score_phase(phase, *measured, options=o, readings=True),
            )
        )
    return Metrics(tuple(scores), o)


def compare(
    results: Mapping[str, SimResult],
    options: MetricOptions | None = None,
    signal: Signal = "true",
) -> Comparison:
    """Score several runs side by side. They must have the same kinds of phases in order."""
    if not results:
        raise ValueError("give at least one result to compare")
    runs = {label: compute_metrics(r, options) for label, r in results.items()}
    kinds = {label: [s.phase.kind for s in m.scores] for label, m in runs.items()}
    if len({tuple(k) for k in kinds.values()}) > 1:
        raise ValueError(f"these runs have different phases, so they can't be compared: {kinds}")
    return Comparison(runs, signal)


# ------------------------------------------------------------------------------------------
# Text tables
# ------------------------------------------------------------------------------------------


def format_score(name: str, value: float | None) -> str:
    """A score as text, with the digits that make sense for it."""
    if value is None or math.isnan(value):
        return "-"
    if math.isinf(value):
        return "not settled"
    text = f"{value:.{METRICS[name].digits}f}"
    return text.removeprefix("-") if float(text) == 0 else text


def score_label(name: str, options: MetricOptions, signal: Signal = "true") -> str:
    """A metric's name, with the window it was scored over."""
    values = options.to_dict()
    if signal == "measured":
        values["rate_window_min"] = options.sensor_rate_window_min
    return METRICS[name].label.format(**values)


def _table(
    scores: Sequence[PhaseScore],
    columns: list[tuple[str, list[dict[str, Any]]]],
    options: MetricOptions,
    signal: Signal,
    note: bool = False,
) -> str:
    """A block per phase, with a row per metric and the given columns.

    ``note`` adds which window the measured scores use, when the labels name the other one.
    """
    width = max(14, *(len(label) + 2 for label, _ in columns))
    lines = []
    for i, score in enumerate(scores):
        head = f"[{i}] {score.phase}"
        lines += ["", head] if lines else [head]
        lines.append(" " * 42 + "".join(f"{label:>{width}}" for label, _ in columns))
        for name in METRICS:
            values = [column[i].get(name) for _, column in columns]
            if all(v is None for v in values):
                continue
            info = METRICS[name]
            cells = "".join(f"{format_score(name, v):>{width}}" for v in values)
            label = score_label(name, options, signal)
            lines.append(f"  {label:<34}{info.unit:<6}{cells}")
    short, long = options.rate_window_min, options.sensor_rate_window_min
    if note and short != long and any(s.phase.kind == "ramp" for s in scores):
        lines += ["", f"Measured rate errors use {long:g} min instead of {short:g}."]
    return "\n".join(lines)


__all__ = [
    "METRICS",
    "Comparison",
    "MetricInfo",
    "MetricOptions",
    "Metrics",
    "PhaseScore",
    "compare",
    "compute_metrics",
    "count_reversals",
    "moving_average",
    "score_label",
    "score_phase",
    "sliding_slope",
]
