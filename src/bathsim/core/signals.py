"""Piecewise-constant signals.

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
