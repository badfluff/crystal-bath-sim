"""Comparing runs: how their settings differ, and which scores to show. No Qt in here."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from bathsim import api
from bathsim.gui.widgets import number_text

#: Lower is better for all of these.
STEP_SCORES = (("overshoot_C", "Overshoot"), ("settling_h", "Settled after"))
RATE_SCORE = "rate_error_rms_C_per_h"


def differences(result: api.SimResult, now: api.SimResult | None, most: int = 2) -> str:
    """What sets a run's settings apart from another's, such as ``Ki 0.00002``."""
    if now is None:
        return ""
    old = {s.path: s.value for s in api.describe(result.scenario)}
    new = {s.path: s.value for s in api.describe(now.scenario)}
    parts = [
        f"{_short(path)} {_text(value)}"
        for path, value in old.items()
        if value != new.get(path) or path not in new
    ]
    if not parts and result.meta["controller_source"] != now.meta["controller_source"]:
        parts = [f"another version of {result.scenario.controller.file}"]
    if not parts:
        # Something the other run has and this one doesn't, or nothing at all.
        return "same settings" if old == new else "other settings"
    more = f" and {len(parts) - most} more" if len(parts) > most else ""
    return ", ".join(parts[:most]) + more


def _short(path: str) -> str:
    segment = re.match(r"setpoint\.segments\[(\d+)\]\.(\w+)", path)
    if segment:
        name = {"to_C": "to", "rate_C_per_h": "rate", "duration_h": "hours"}.get(segment[2], "")
        return f"segment {int(segment[1]) + 1} {name}".strip()
    section, name = path.split(".", 1)
    if name in ("name", "kind"):
        return {"setpoint": "target", "actuator": "heater"}.get(section, section)
    return name.removeprefix("params.").removeprefix("states.")


def _text(value: object) -> str:
    if isinstance(value, list | tuple):
        return "…"
    if isinstance(value, str):
        return value or "default"
    return number_text(value) or "not set"


@dataclass(frozen=True)
class Column:
    """One column of the runs table. ``phase`` None means the sum over all phases."""

    title: str
    unit: str
    metric: str
    phase: int | None

    def value(self, scores: api.Metrics) -> float:
        if self.phase is not None:
            return scores.get(self.phase, self.metric)
        values = [scores.get(i, self.metric) for i in range(len(scores.scores))]
        known = [v for v in values if not math.isnan(v)]
        return sum(known) if known else math.nan


def columns_for(scores: api.Metrics) -> list[Column]:
    """The scores that matter most for a run with these phases."""
    kinds = [s.phase.kind for s in scores.scores]
    out = []
    for i, kind in enumerate(kinds):
        where = f", seg. {i + 1}"
        if kind == "step":
            only = kinds.count("step") == 1
            for name, title in STEP_SCORES:
                unit = api.METRICS[name].unit
                out.append(Column(title + ("" if only else where), unit, name, i))
        elif kind == "ramp":
            title = "Rate error" + ("" if kinds.count("ramp") == 1 else where)
            out.append(Column(title, api.METRICS[RATE_SCORE].unit, RATE_SCORE, i))
    if "ramp" in kinds:
        out.append(Column("Reversals", "", "reversals", None))
    return out


def comparable(a: api.Metrics, b: api.Metrics) -> bool:
    """Whether two runs have the same kinds of phases in the same order."""
    return [s.phase.kind for s in a.scores] == [s.phase.kind for s in b.scores]


def best(values: list[float]) -> set[int]:
    """The positions of the lowest value, if the values differ at all."""
    known = [v for v in values if not math.isnan(v)]
    if len(known) < 2 or min(known) == max(known):
        return set()
    return {i for i, v in enumerate(values) if v == min(known)}


def worst(values: list[float]) -> set[int]:
    """The positions of the highest value, if the values differ at all."""
    known = [v for v in values if not math.isnan(v)]
    if len(known) < 2 or min(known) == max(known):
        return set()
    return {i for i, v in enumerate(values) if v == max(known)}
