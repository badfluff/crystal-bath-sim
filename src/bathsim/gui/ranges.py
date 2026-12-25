"""Which values a slider covers: its lowest, its highest and its step.

A parameter's own limits are often far too wide for a slider. Ki may be anything from 0 to 0.01,
but useful values are near 0.00002. So a slider starts with a range that fits its value, and the
user can set another one, which is remembered.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from PySide6.QtCore import QSettings

from bathsim import api

#: An automatic range has about this many steps.
STEPS = 40
#: More positions than this can't be told apart with a mouse.
MOST_STEPS = 10_000


@dataclass(frozen=True)
class SliderRange:
    """Evenly spaced values between two ends. Both ends can always be reached."""

    lo: float
    hi: float
    step: float
    #: The values are this plus whole steps.
    base: float = 0.0

    @property
    def last(self) -> int:
        """The highest position. Position 0 is ``lo``."""
        return max(self._below_hi() - self._above_lo() + 2, 1)

    def value(self, position: int) -> float:
        if position <= 0:
            return self.lo
        if position >= self.last:
            return self.hi
        return tidy(self.base + (self._above_lo() + position - 1) * self.step)

    def position(self, value: float) -> int:
        """The position nearest to a value."""
        guess = round((value - self.base) / self.step) - self._above_lo() + 1
        near = (min(max(p, 0), self.last) for p in (0, guess - 1, guess, guess + 1, self.last))
        return min(near, key=lambda p: abs(self.value(p) - value))

    def including(self, value: float) -> SliderRange:
        if self.lo <= value <= self.hi:
            return self
        return replace(self, lo=min(self.lo, value), hi=max(self.hi, value))

    # Whole steps strictly inside the ends. The small number absorbs rounding errors.
    def _above_lo(self) -> int:
        return math.floor((self.lo - self.base) / self.step + 1e-6) + 1

    def _below_hi(self) -> int:
        return math.ceil((self.hi - self.base) / self.step - 1e-6) - 1


def tidy(x: float) -> float:
    """Without the last digits, where rounding errors live: 0.30000000000000004 becomes 0.3."""
    return float(f"{x:.12g}")


def round_step(x: float) -> float:
    """The nearest of 1, 2, 5, 10, 20, ... (or 0.5, 0.2, 0.1, ...)."""
    power = 10.0 ** math.floor(math.log10(x))
    return tidy(min((1, 2, 5, 10), key=lambda m: abs(math.log(x / (m * power)))) * power)


def automatic(value: float | None, lowest: float, highest: float) -> SliderRange:
    """From the lowest allowed value to ten times the present one, or as far as allowed."""
    if value is not None and 0 < 10 * value < highest and 10 * value > lowest:
        highest = tidy(10 * value)
    return SliderRange(lowest, highest, round_step((highest - lowest) / STEPS))


def checked(lo: float, hi: float, step: float, lowest: float, highest: float) -> SliderRange:
    """A range typed in by the user. Raises ``ValueError`` with the reason if it can't work."""
    if lo < lowest or hi > highest:
        raise ValueError(f"must be within {lowest:g} to {highest:g}")
    if lo >= hi:
        raise ValueError("the lowest value must be below the highest")
    if not 0 < step <= hi - lo:
        raise ValueError("the step must be above 0 and fit in the range")
    if (hi - lo) / step > MOST_STEPS:
        raise ValueError(f"that is more than {MOST_STEPS} steps")
    return SliderRange(lo, hi, step, base=lo)


class RangeStore:
    """The range of every slider. Those set by the user are kept in the preferences.

    A key names the block and the parameter, such as ``controller/firmware_pid/Ki``.
    """

    def __init__(self, prefs: QSettings) -> None:
        self._prefs = prefs
        self._now: dict[str, SliderRange] = {}

    def get(self, key: str, setting: api.Setting) -> SliderRange:
        """The range for a setting that has limits, wide enough for its present value."""
        if key not in self._now:
            self._now[key] = self._load(key, setting) or automatic(
                setting.value if is_number(setting.value) else None, setting.min, setting.max
            )
        if is_number(setting.value) and setting.min <= setting.value <= setting.max:
            self._now[key] = self._now[key].including(setting.value)
        return self._now[key]

    def set(self, key: str, new: SliderRange) -> None:
        self._now[key] = new
        self._prefs.setValue(f"ranges/{key}", f"{new.lo!r} {new.hi!r} {new.step!r}")

    def reset(self, key: str) -> None:
        """Go back to the automatic range."""
        self._now.pop(key, None)
        self._prefs.remove(f"ranges/{key}")

    def forget_automatic(self) -> None:
        """Work the automatic ranges out again, for the values of another scenario."""
        self._now.clear()

    def _load(self, key: str, setting: api.Setting) -> SliderRange | None:
        try:
            lo, hi, step = map(float, str(self._prefs.value(f"ranges/{key}", "")).split())
            return checked(lo, hi, step, setting.min, setting.max)
        except ValueError:
            return None  # none saved, or the controller file has other limits now


def is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
