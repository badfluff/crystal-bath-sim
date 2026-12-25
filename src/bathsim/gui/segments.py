"""Editing a recipe's list of segments. No Qt in here.

A recipe has to begin with a step, which gives the starting temperature. The functions that
change the order return None when the result would begin with something else.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from bathsim.gui.ranges import is_number

Segments = list[dict[str, Any]]

KINDS = ("step", "ramp", "hold")
#: Which values each kind of segment has.
FIELDS = {
    "step": ("to_C", "duration_h"),
    "ramp": ("to_C", "rate_C_per_h"),
    "hold": ("duration_h",),
}
DEFAULT_RATE = 0.5
DEFAULT_HOURS = 4.0


@dataclass(frozen=True)
class SegmentRow:
    """What the table shows for one segment. None means it can't be worked out."""

    kind: str
    to_C: float | None
    rate_C_per_h: float | None
    hours: float | None


def rows_of(segments: Any) -> list[SegmentRow]:
    """Every segment with its values worked out, such as how long a ramp takes."""
    out: list[SegmentRow] = []
    T: float | None = None
    for s in as_segments(segments):
        kind = str(s.get("kind", ""))
        to, rate, hours = s.get("to_C"), s.get("rate_C_per_h"), s.get("duration_h")
        if kind == "hold":
            to, rate = T, None
        elif kind == "step":
            rate = None
        elif kind == "ramp":
            known = is_number(T) and is_number(to) and is_number(rate) and rate > 0
            hours = abs(to - T) / rate if known else None
        out.append(SegmentRow(kind, to, rate, hours))
        T = to if is_number(to) else None
    return out


def as_segments(value: Any) -> Segments:
    """The list from a scenario, or an empty one if it is something else."""
    if not isinstance(value, Sequence) or not all(isinstance(s, Mapping) for s in value):
        return []
    return [dict(s) for s in value]


def with_kind(segments: Segments, i: int, kind: str) -> Segments:
    """Segment ``i`` as another kind, with the temperature and length it had where possible."""
    row = rows_of(segments)[i]
    start = rows_of(segments)[i - 1].to_C if i else None
    to = row.to_C if row.to_C is not None else 50.0
    if kind == "ramp" and to == start:
        to = max(to - 5, 0.0)  # a ramp to where it already is would take no time
    values = {
        "to_C": to,
        "rate_C_per_h": DEFAULT_RATE,
        "duration_h": round(row.hours, 4) if row.hours else DEFAULT_HOURS,
    }
    new = {"kind": kind} | {name: values[name] for name in FIELDS[kind]}
    return [*segments[:i], new, *segments[i + 1 :]]


def added(segments: Segments, i: int) -> Segments:
    """With a new segment at position ``i``: a hold, or a step if it is the first."""
    if i == 0:
        first = rows_of(segments)[0].to_C if segments else None
        to = 50.0 if first is None else first
        new = {"kind": "step", "to_C": to, "duration_h": DEFAULT_HOURS}
    else:
        new = {"kind": "hold", "duration_h": DEFAULT_HOURS}
    return [*segments[:i], new, *segments[i:]]


def removed(segments: Segments, i: int) -> Segments | None:
    return _if_valid([*segments[:i], *segments[i + 1 :]])


def moved(segments: Segments, i: int, to: int) -> Segments | None:
    if not 0 <= to < len(segments):
        return None
    rest = [*segments[:i], *segments[i + 1 :]]
    return _if_valid([*rest[:to], segments[i], *rest[to:]])


def _if_valid(segments: Segments) -> Segments | None:
    return segments if segments and segments[0].get("kind") == "step" else None
