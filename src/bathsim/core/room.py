"""Room temperature over time.

The plant takes its surroundings as values that hold until the next change. A room profile is a
smooth curve, so :meth:`Room.signal` turns it into steps of :data:`STEP_S` seconds.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, ClassVar, Self

import numpy as np

from bathsim.core.issues import Issue, errors
from bathsim.core.model import Env
from bathsim.core.params import ParamsBase
from bathsim.core.signals import PiecewiseConstant

#: Length of one room-temperature step.
STEP_S = 60.0


class Room(ABC):
    """A room temperature over time. Rooms are stateless."""

    #: Parameter dataclass.
    Params: ClassVar[type[ParamsBase]]

    def __init__(self, params: ParamsBase | None = None, **overrides: Any) -> None:
        base = params if params is not None else self.Params()
        self.p = base.replace(**overrides) if overrides else base.checked()

    @classmethod
    def from_spec(
        cls, spec: Mapping[str, Any], base_dir: Path | None = None
    ) -> tuple[Self | None, list[Issue]]:
        """Build from a ``[room]`` table, reporting every problem instead of raising."""
        p, issues = cls.Params().with_changes(spec)
        return (None if errors(issues) else cls(p)), issues

    @abstractmethod
    def value(self, t: float) -> float:
        """Room temperature in °C at time ``t`` in seconds."""

    @property
    def start_C(self) -> float:
        """Room temperature the run starts in: exactly the first step of :meth:`signal`."""
        return self.value(STEP_S / 2)

    def signal(self, t_end: float) -> PiecewiseConstant:
        """The room as the run loop needs it: steps that take the value at their middle."""
        return _signal(self, t_end)

    def _identity(self) -> tuple:
        """Everything the temperature depends on. Rooms where this is equal are equal."""
        return type(self), self.p

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Room) and self._identity() == other._identity()

    def __hash__(self) -> int:
        return hash(self._identity())


@lru_cache(maxsize=8)
def _signal(room: Room, t_end: float) -> PiecewiseConstant:
    """Kept, because most changes to a scenario leave its room alone."""
    starts = np.arange(0.0, t_end, STEP_S)
    return PiecewiseConstant(starts, [Env(room.value(t + STEP_S / 2)) for t in starts.tolist()])
