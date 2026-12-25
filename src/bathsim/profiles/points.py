"""Curves given as points: typed into a scenario, or read from a CSV column."""

from __future__ import annotations

import csv
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bathsim.core.issues import Issue
from bathsim.data.logs import load_log

_LISTS, _FILE = {"t_h", "T_C"}, {"file", "column"}
#: Column names our own logs use -> attribute of ``MeasuredRun``.
_LOG_COLUMNS = {"temperature": "T_C", "target": "target_C"}


@dataclass(frozen=True)
class Curve:
    """Times in seconds (never decreasing) and temperatures in °C."""

    t_s: tuple[float, ...]
    T_C: tuple[float, ...]


def read_curve(
    spec: Mapping[str, Any], base_dir: Path | None, T_min: float, T_max: float
) -> tuple[Curve | None, list[Issue]]:
    """The curve described by ``t_h`` and ``T_C``, or by ``file`` and ``column``."""
    issues = [Issue("error", k, "unknown setting") for k in spec if k not in _LISTS | _FILE]
    if set(spec) & _FILE and set(spec) & _LISTS:
        issues.append(Issue("error", "file", "give either a file or t_h and T_C, not both"))
    elif "column" in spec and "file" not in spec:
        issues.append(Issue("error", "file", "required when column is given"))
    if issues:
        return None, issues
    if "file" in spec:
        where = "file"
        try:
            t, T = _read_csv(spec["file"], spec.get("column", "T_C"), base_dir)
        except (OSError, ValueError, TypeError) as exc:
            return None, [Issue("error", "file", str(exc))]
    else:
        where = "T_C"
        lists = {}
        for name in ("t_h", "T_C"):
            values = spec.get(name)
            if values is None:
                issues.append(Issue("error", name, "required"))
            elif not isinstance(values, list | tuple) or not all(map(_is_number, values)):
                issues.append(Issue("error", name, "must be a list of numbers"))
            elif not values:
                issues.append(Issue("error", name, "needs at least one value"))
            else:
                lists[name] = [float(v) for v in values]
        if issues:
            return None, issues
        if len(lists["t_h"]) != len(lists["T_C"]):
            message = f"has {len(lists['T_C'])} values, but t_h has {len(lists['t_h'])}"
            return None, [Issue("error", "T_C", message)]
        t, T = [h * 3600.0 for h in lists["t_h"]], lists["T_C"]
    if t[0] < 0 or any(b < a for a, b in zip(t, t[1:], strict=False)):
        path = "file" if where == "file" else "t_h"
        issues.append(Issue("error", path, "times must be >= 0 and never go back"))
    if min(T) < T_min or max(T) > T_max:
        message = f"temperatures must be from {T_min:g} to {T_max:g} °C"
        issues.append(Issue("error", where, message))
    return (None, issues) if issues else (Curve(tuple(t), tuple(T)), [])


def _is_number(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


def _read_csv(file: str, column: str, base_dir: Path | None) -> tuple[list[float], list[float]]:
    """Time in seconds and one column, skipping rows where the column is empty."""
    path = (base_dir or Path.cwd()) / file
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        names = list(reader.fieldnames or [])
        if column not in names:
            raise ValueError(f"{path.name} has no column {column!r}. It has: {', '.join(names)}")
        if "timestamp" not in names:
            time_col = next((c for c in ("t_h", "t_s", "t") if c in names), None)
            if time_col is None:
                raise ValueError(f"{path.name} needs a time column: t_h, t_s, t or timestamp")
            scale = 3600.0 if time_col == "t_h" else 1.0
            pairs = []
            for i, row in enumerate(reader, start=2):
                try:
                    if (row[column] or "").strip():
                        pairs.append((float(row[time_col]) * scale, float(row[column])))
                except (TypeError, ValueError):
                    raise ValueError(f"{path.name}, line {i}: not a number") from None
        else:
            run = load_log(path)
            values = (
                getattr(run, _LOG_COLUMNS[column])
                if column in _LOG_COLUMNS
                else run.extras.get(column)
            )
            if values is None:
                raise ValueError(f"{path.name}: column {column!r} is not a temperature")
            pairs = list(zip(run.t_s.tolist(), values.tolist(), strict=True))
    pairs = [(t, v) for t, v in pairs if math.isfinite(t) and math.isfinite(v)]
    if not pairs:
        raise ValueError(f"{path.name}: column {column!r} has no values")
    return [t for t, _ in pairs], [v for _, v in pairs]
