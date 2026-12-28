"""Room temperatures: constant, a daily cycle, or a list of points."""

from __future__ import annotations

import math
from dataclasses import dataclass

from bathsim.core.issues import errors
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_room
from bathsim.core.room import Room
from bathsim.core.setpoint import PieceTable, pieces_through
from bathsim.profiles.points import Curve, read_curve

_MIN_C, _MAX_C = -20.0, 60.0


@dataclass(frozen=True)
class ConstantRoomParams(ParamsBase):
    T_C: float = param(20, unit="°C", min=_MIN_C, max=_MAX_C, doc="Room temperature")


@register_room("constant", description="The same room temperature all the time")
class ConstantRoom(Room):
    Params = ConstantRoomParams

    def value(self, t):
        return self.p.T_C


@dataclass(frozen=True)
class DayNightParams(ParamsBase):
    mean_C: float = param(20, unit="°C", min=_MIN_C, max=_MAX_C, doc="Average over a day")
    swing_C: float = param(2, unit="°C", min=0, max=30, doc="Warmest minus coldest")
    warmest_at_h: float = param(
        16, unit="h", min=0, max=24, doc="Hours after the run starts when the room is warmest"
    )


@register_room("day_night", description="A smooth daily cycle, repeating every 24 hours")
class DayNight(Room):
    Params = DayNightParams

    def value(self, t):
        p = self.p
        phase = 2 * math.pi * (t / 3600 - p.warmest_at_h) / 24
        return p.mean_C + p.swing_C / 2 * math.cos(phase)


@register_room("points", description="Points joined by straight lines, typed in or from a CSV")
class PointsRoom(Room):
    Params = ParamsBase

    def __init__(self, curve: Curve) -> None:
        super().__init__()
        self.curve = curve
        self._table = PieceTable(pieces_through(curve.t_s, curve.T_C))

    @classmethod
    def from_spec(cls, spec, base_dir=None):
        curve, issues = read_curve(spec, base_dir, _MIN_C, _MAX_C)
        return (None if curve is None or errors(issues) else cls(curve)), issues

    def _identity(self):
        return type(self), self.curve

    def value(self, t):
        return self._table.value(t)
