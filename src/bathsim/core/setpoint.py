"""Setpoint interface: the target temperature as a function of time.

Every setpoint, whatever its kind, turns into a list of straight :class:`Piece` s: start time,
start temperature and slope. The run loop only looks things up in that list, so an engine in
another language needs one lookup function rather than a class for every kind.
"""

from __future__ import annotations

import bisect
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, ClassVar, Self

from bathsim.core.issues import Issue, errors
from bathsim.core.params import ParamsBase


@dataclass(frozen=True)
class Piece:
    """A straight stretch of target. It lasts until the next piece starts."""

    t_start_s: float
    T_start_C: float
    rate_C_per_h: float = 0.0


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
    def _table(self) -> PieceTable:
        return PieceTable(self.pieces())

    def value(self, t: float) -> float:
        """Target in °C at time ``t`` in seconds."""
        return self._table.value(t)

    def rate(self, t: float) -> float:
        """Slope of the target in °C/h at time ``t``."""
        return self._table.rate(t)
