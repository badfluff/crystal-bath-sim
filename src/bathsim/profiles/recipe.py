"""``recipe``: a whole run written as segments, and ``points``: any curve as a list.

    [setpoint]
    kind = "recipe"

    [[setpoint.segments]]
    kind = "step"           # jump to a temperature and stay there
    to_C = 55
    duration_h = 3

    [[setpoint.segments]]
    kind = "ramp"           # move at a steady rate
    to_C = 35
    rate_C_per_h = 0.5

    [[setpoint.segments]]
    kind = "hold"           # stay at the current target
    duration_h = 6

Segments follow the clock: the next one starts on time, even if the bath is late.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from bathsim.core.issues import Issue, ValidationError, errors
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_setpoint
from bathsim.core.setpoint import Piece, Setpoint, pieces_through
from bathsim.profiles.points import Curve, read_curve

_MIN_C, _MAX_C = 0.0, 100.0


def _duration(doc: str):
    return param(1, unit="h", min=0.01, max=2000, doc=doc, log=True)


@dataclass(frozen=True)
class StepSegment(ParamsBase):
    """Jump to a temperature and stay there."""

    to_C: float = param(50, unit="°C", min=_MIN_C, max=_MAX_C, doc="New target")
    duration_h: float = _duration("Length, including the time the bath needs to get there")


@dataclass(frozen=True)
class HoldSegment(ParamsBase):
    """Stay at the current target."""

    duration_h: float = _duration("Length of the hold")


@dataclass(frozen=True)
class RampSegment(ParamsBase):
    """Move to a temperature at a steady rate."""

    to_C: float = param(30, unit="°C", min=_MIN_C, max=_MAX_C, doc="Target at the end")
    rate_C_per_h: float = param(
        0.5,
        unit="°C/h",
        min=0.01,
        max=1000,
        doc="Speed, always positive; the start and to_C give the direction",
        log=True,
    )


Segment = StepSegment | HoldSegment | RampSegment

#: Name in a scenario file -> segment class.
SEGMENTS: dict[str, type[Segment]] = {
    "step": StepSegment,
    "hold": HoldSegment,
    "ramp": RampSegment,
}


@register_setpoint("recipe", description="Steps, holds and ramps, one after another")
class Recipe(Setpoint):
    """A list of segments. The first must be a step, which gives the starting temperature."""

    Params = ParamsBase

    def __init__(self, segments: Sequence[Segment]) -> None:
        super().__init__()
        self.segments = tuple(segments)
        issues = _order_issues([type(s) for s in self.segments])
        for i, s in enumerate(self.segments):
            issues += s.validate_at(f"segments[{i}]")
        if errors(issues):
            raise ValidationError(errors(issues), "recipe")
        self._pieces, self._end_s = self._lay_out()

    @classmethod
    def from_spec(cls, spec, base_dir=None):
        issues = [Issue("error", k, "unknown setting") for k in spec if k != "segments"]
        tables = spec.get("segments")
        if not isinstance(tables, list | tuple) or not all(isinstance(s, Mapping) for s in tables):
            message = "a recipe needs a list of segments, each starting with [[setpoint.segments]]"
            return None, [*issues, Issue("error", "segments", message)]
        segments: list[Segment] = []
        classes = []
        for i, table in enumerate(tables):
            where = f"segments[{i}]"
            values = dict(table)
            kind = values.pop("kind", None)
            seg_cls = SEGMENTS.get(kind) if isinstance(kind, str) else None
            classes.append(seg_cls)
            if seg_cls is None:
                have = ", ".join(SEGMENTS)
                message = "required" if kind is None else f"no segment named {kind!r}"
                issues.append(Issue("error", f"{where}.kind", f"{message}. Available: {have}"))
                continue
            for name in seg_cls.field_names():
                if name not in values:
                    issues.append(Issue("error", f"{where}.{name}", "required"))
            segment, found = seg_cls().with_changes(values, where)
            issues += found
            segments.append(segment)
        issues += _order_issues(classes)
        return (None if errors(issues) else cls(segments)), issues

    def _lay_out(self) -> tuple[tuple[Piece, ...], float]:
        t = T = 0.0
        pieces = []
        for s in self.segments:
            rate = 0.0
            if isinstance(s, RampSegment):
                hours = abs(s.to_C - T) / s.rate_C_per_h
                rate = s.rate_C_per_h if s.to_C > T else -s.rate_C_per_h
            else:
                hours = s.duration_h
                T = s.to_C if isinstance(s, StepSegment) else T
            pieces.append(Piece(t, T, rate if hours > 0 else 0.0))
            T = s.to_C if isinstance(s, RampSegment) else T
            t += hours * 3600.0
        return (*pieces, Piece(t, T)), t

    def pieces(self):
        """One piece per segment, then one that holds the final target."""
        return self._pieces

    @property
    def end_s(self):
        return self._end_s


def _order_issues(classes: Sequence[type | None]) -> list[Issue]:
    if not classes:
        return [Issue("error", "segments", "needs at least one segment")]
    if classes[0] not in (StepSegment, None):
        message = "the first segment must be a step, to give the starting temperature"
        return [Issue("error", "segments[0].kind", message)]
    return []


@register_setpoint("points", description="Points joined by straight lines, typed in or from a CSV")
class Points(Setpoint):
    Params = ParamsBase

    def __init__(self, curve: Curve) -> None:
        super().__init__()
        self.curve = curve

    @classmethod
    def from_spec(cls, spec, base_dir=None):
        curve, issues = read_curve(spec, base_dir, _MIN_C, _MAX_C)
        return (None if curve is None or errors(issues) else cls(curve)), issues

    def pieces(self):
        return pieces_through(self.curve.t_s, self.curve.T_C)

    def phases(self, t_end):
        """Like any setpoint, but a curve made of many short slopes is scored as one ramp."""
        return self.table.phases(t_end, join_slopes=True)

    @property
    def end_s(self):
        return self.curve.t_s[-1]
