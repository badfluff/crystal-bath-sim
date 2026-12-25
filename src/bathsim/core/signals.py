"""Piecewise-constant signals and the input delay line.

Inputs to the plant (heater watts, environment) change at discrete instants and are constant
in between. The run loop splits time at every change so solvers never integrate across a
jump. To avoid floating-point trouble exactly at a breakpoint, values for a segment are
looked up at the segment's midpoint (:meth:`PiecewiseConstant.value_on`).
"""

from __future__ import annotations

import bisect
from collections.abc import Sequence
from typing import Any

import numpy as np

_MISSING = object()


class PiecewiseConstant:
    """A signal that holds ``values[i]`` on ``[times[i], times[i+1])``.

    Before ``times[0]`` it holds ``before`` (default: ``values[0]``). After the last time it
    holds the last value. Values can be any objects (floats, :class:`~bathsim.core.model.Env`).
    """

    def __init__(self, times: Sequence[float], values: Sequence[Any], before: Any = _MISSING):
        t = np.asarray(times, dtype=np.float64)
        if t.ndim != 1 or len(t) == 0:
            raise ValueError("times must be a non-empty 1-D sequence")
        if len(values) != len(t):
            raise ValueError(f"{len(t)} times but {len(values)} values")
        if np.any(np.diff(t) <= 0):
            raise ValueError("times must be strictly increasing")
        if not np.all(np.isfinite(t)):
            raise ValueError("times must be finite")
        self.times = t
        self._tlist = t.tolist()
        self.values = list(values)
        self.before = self.values[0] if before is _MISSING else before

    @classmethod
    def constant(cls, value: Any) -> PiecewiseConstant:
        """A signal that never changes."""
        return cls([0.0], [value], before=value)

    def value_at(self, t: float) -> Any:
        """Value in force at time ``t`` (right-continuous: a change at t applies at t)."""
        i = bisect.bisect_right(self._tlist, t) - 1
        return self.before if i < 0 else self.values[i]

    def value_on(self, t0: float, t1: float) -> Any:
        """Value on the segment (t0, t1), which must not contain a breakpoint."""
        return self.value_at(0.5 * (t0 + t1)) if t1 > t0 else self.value_at(t0)

    def breakpoints(self, t0: float, t1: float) -> np.ndarray:
        """Change times strictly inside (t0, t1)."""
        first = bisect.bisect_right(self._tlist, t0)
        return self.times[first : max(first, bisect.bisect_left(self._tlist, t1))]

    def shifted(self, delay: float, before: Any = _MISSING) -> PiecewiseConstant:
        """The same signal delayed by ``delay`` seconds."""
        b = self.before if before is _MISSING else before
        return PiecewiseConstant(self.times + delay, self.values, before=b)

    def __repr__(self) -> str:
        return f"PiecewiseConstant({len(self.times)} pieces, {self.times[0]}..{self.times[-1]})"


class DelayLine:
    """FIFO that delays a piecewise-constant command by ``delay_s`` seconds.

    The run loop ``push``-es each new command with its time; the model receives
    ``value_on(t0, t1)``, the command that was in force ``delay_s`` earlier. Before any
    command is old enough, it returns ``u_before_W`` (from the initial conditions).

    Push times must not decrease. Pushing again at the same time replaces the last command.
    """

    def __init__(self, delay_s: float, u_before_W: float = 0.0) -> None:
        if delay_s < 0:
            raise ValueError("delay must be >= 0")
        self.delay_s = float(delay_s)
        self.u_before_W = float(u_before_W)
        self._t: list[float] = []
        self._u: list[float] = []

    def push(self, t: float, u: float) -> None:
        if self._t and t < self._t[-1]:
            raise ValueError(f"push time {t} is earlier than the last push {self._t[-1]}")
        if self._t and t == self._t[-1]:
            self._u[-1] = float(u)
        else:
            self._t.append(float(t))
            self._u.append(float(u))

    def value_at(self, t: float) -> float:
        i = bisect.bisect_right(self._t, t - self.delay_s) - 1
        return self.u_before_W if i < 0 else self._u[i]

    def value_on(self, t0: float, t1: float) -> float:
        """Delayed value on (t0, t1), which must not contain a delayed breakpoint."""
        return self.value_at(0.5 * (t0 + t1)) if t1 > t0 else self.value_at(t0)

    def breakpoints(self, t0: float, t1: float) -> np.ndarray:
        """Times strictly inside (t0, t1) where the delayed output changes."""
        out = np.asarray(self._t, dtype=np.float64) + self.delay_s
        return out[(out > t0) & (out < t1)]

    def prune(self, t_now: float) -> None:
        """Forget commands that can no longer affect outputs at or after ``t_now``."""
        tq = t_now - self.delay_s
        keep_from = max(0, bisect.bisect_right(self._t, tq) - 1)
        if keep_from:
            del self._t[:keep_from]
            del self._u[:keep_from]

    def __len__(self) -> int:
        return len(self._t)
