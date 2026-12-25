"""Setpoint interface: the target temperature as a function of time.

Every setpoint, whatever its kind, turns into a list of straight :class:`Piece` s: start time,
start temperature and slope. The run loop only looks things up in that list, so an engine in
another language needs one lookup function rather than a class for every kind.
"""

from __future__ import annotations

import bisect
import math
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, ClassVar, Literal, Self

import numpy as np

from bathsim.core.issues import Issue, errors
from bathsim.core.params import ParamsBase

#: Differences smaller than this (seconds or °C) are rounding errors.
_TOL = 1e-6


@dataclass(frozen=True)
class Piece:
    """A straight stretch of target. It lasts until the next piece starts."""

    t_start_s: float
    T_start_C: float
    rate_C_per_h: float = 0.0


@dataclass(frozen=True)
class Phase:
    """A stretch of a run that is scored by itself (see :mod:`bathsim.core.metrics`).

    ``kind`` says what the target does: ``"step"`` jumps at the start and then stays,
    ``"hold"`` stays where it was, and ``"ramp"`` moves.
    """

    kind: Literal["step", "hold", "ramp"]
    t_start_s: float
    t_end_s: float
    T_start_C: float
    T_end_C: float

    @property
    def duration_s(self) -> float:
        return self.t_end_s - self.t_start_s

    @property
    def rate_C_per_h(self) -> float:
        """Average slope of the target."""
        return (self.T_end_C - self.T_start_C) / self.duration_s * 3600.0

    def __str__(self) -> str:
        what = {
            "step": f"step to {self.T_end_C:g} °C",
            "hold": f"hold at {self.T_end_C:.4g} °C",
            "ramp": f"ramp from {self.T_start_C:.4g} to {self.T_end_C:.4g} °C "
            f"at {self.rate_C_per_h:.3g} °C/h",
        }[self.kind]
        return f"{what}, {self.t_start_s / 3600:.4g} to {self.t_end_s / 3600:.4g} h"


class PieceTable:
    """Straight pieces in time order, looked up by time.

    A piece applies from its start time on. If several start together, the last one wins.
    Before the first piece, its start temperature holds.
    """

    def __init__(self, pieces: Sequence[Piece]) -> None:
        if not pieces:
            raise ValueError("a target needs at least one piece")
        self.pieces = tuple(pieces)
        self._starts = [p.t_start_s for p in self.pieces]
        if any(b < a for a, b in zip(self._starts, self._starts[1:], strict=False)):
            raise ValueError("pieces must be in time order")

    def value(self, t: float) -> float:
        """Target in °C at time ``t`` in seconds."""
        p = self.pieces[max(bisect.bisect_right(self._starts, t) - 1, 0)]
        return p.T_start_C + p.rate_C_per_h * max(t - p.t_start_s, 0.0) / 3600.0

    def values(self, t: np.ndarray) -> np.ndarray:
        """:meth:`value` for many times at once."""
        i = np.maximum(np.searchsorted(self._starts, t, side="right") - 1, 0)
        start, T, rate = np.array(
            [(p.t_start_s, p.T_start_C, p.rate_C_per_h) for p in self.pieces]
        ).T
        return T[i] + rate[i] * np.maximum(t - start[i], 0.0) / 3600.0

    def phases(self, t_end: float, join_slopes: bool = False) -> tuple[Phase, ...]:
        """The run up to ``t_end`` as phases, one per piece.

        The first phase is a step, since the bath usually starts somewhere else. With
        ``join_slopes``, neighbouring pieces that all rise or all fall become one ramp.
        """
        out: list[Phase] = []
        ends = [*self._starts[1:], math.inf]
        for p, end in zip(self.pieces, ends, strict=True):
            end = min(end, t_end)
            if end - p.t_start_s <= _TOL:
                continue
            T1 = p.T_start_C + p.rate_C_per_h * (end - p.t_start_s) / 3600.0
            jumps = not out or abs(p.T_start_C - out[-1].T_end_C) > _TOL
            kind = "ramp" if p.rate_C_per_h else "step" if jumps else "hold"
            new = Phase(kind, p.t_start_s, end, p.T_start_C, T1)
            joins = join_slopes and not jumps and kind == out[-1].kind == "ramp"
            if joins and new.rate_C_per_h * out[-1].rate_C_per_h > 0:
                old = out.pop()
                new = Phase("ramp", old.t_start_s, end, old.T_start_C, T1)
            out.append(new)
        return tuple(out)

    def rate(self, t: float) -> float:
        """Slope of the target in °C/h at time ``t``. At a corner, the slope that follows it."""
        i = bisect.bisect_right(self._starts, t) - 1
        return self.pieces[i].rate_C_per_h if i >= 0 else 0.0


def pieces_through(t_s: Sequence[float], T_C: Sequence[float]) -> tuple[Piece, ...]:
    """Pieces joining points by straight lines, holding the first and last values outside them.

    Times must not decrease. Two points at the same time make a jump.
    """
    pieces = [Piece(0.0, T_C[0])] if t_s[0] > 0 else []
    for t0, t1, a, b in zip(t_s, t_s[1:], T_C, T_C[1:], strict=False):
        if t1 > t0:
            pieces.append(Piece(t0, a, (b - a) / (t1 - t0) * 3600.0))
    return (*pieces, Piece(t_s[-1], T_C[-1]))


class Setpoint(ABC):
    """A target temperature over time. Setpoints are stateless."""

    #: Parameter dataclass.
    Params: ClassVar[type[ParamsBase]]

    def __init__(self, params: ParamsBase | None = None, **overrides: Any) -> None:
        base = params if params is not None else self.Params()
        self.p = base.replace(**overrides) if overrides else base.checked()

    @classmethod
    def from_spec(
        cls, spec: Mapping[str, Any], base_dir: Path | None = None
    ) -> tuple[Self | None, list[Issue]]:
        """Build from a ``[setpoint]`` table, reporting every problem instead of raising.

        File names in the table are relative to ``base_dir``.
        """
        p, issues = cls.Params().with_changes(spec)
        return (None if errors(issues) else cls(p)), issues

    @abstractmethod
    def pieces(self) -> Sequence[Piece]:
        """The target as straight pieces in time order."""

    @property
    def end_s(self) -> float | None:
        """When the target is finished, in seconds, or None if it has no natural end."""
        return None

    @cached_property
    def table(self) -> PieceTable:
        """The pieces, ready for looking up."""
        return PieceTable(self.pieces())

    def phases(self, t_end: float) -> tuple[Phase, ...]:
        """The stretches of a run of ``t_end`` seconds that are scored separately."""
        return self.table.phases(t_end)

    def value(self, t: float) -> float:
        """Target in °C at time ``t`` in seconds."""
        return self.table.value(t)

    def rate(self, t: float) -> float:
        """Slope of the target in °C/h at time ``t``."""
        return self.table.rate(t)
