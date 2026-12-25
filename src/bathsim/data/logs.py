"""Load logged hardware runs into one normalized type.

The CSV logs in ``data/logs/`` come from several firmware and logger versions:

* column ``heatingPower`` (browser logger) or ``heating_power`` (Python logger), or no
  power column at all (oldest logs);
* ISO timestamps with a ``Z`` suffix (UTC) or without (naive local time);
* optional extra columns (``target``, PID terms, ``control_mode``, ...).

:func:`load_log` turns any of them into a :class:`MeasuredRun` with time in seconds from the
first row. :meth:`MeasuredRun.resample` puts it on a uniform grid the way the model fits
did (temperature: linear interpolation; duty: previous-value hold).

Stage 1 keeps this minimal (enough for the golden tests). Stage 4 extends it.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

import numpy as np

from bathsim.core.signals import PiecewiseConstant

_POWER_COLUMNS = ("heating_power", "heatingPower")


@dataclass(frozen=True)
class MeasuredRun:
    """One logged run.

    Attributes:
        name: File stem, for labels.
        t_s: Seconds since the first sample.
        T_C: Measured probe temperature.
        target_C: Setpoint, if logged.
        duty: Heater duty in [0, 1], if logged.
        extras: Other numeric columns by name.
        start: Timestamp of the first sample (timezone-aware if the log had ``Z``).
        source_path: Where it was loaded from.
    """

    name: str
    t_s: np.ndarray
    T_C: np.ndarray
    target_C: np.ndarray | None = None
    duty: np.ndarray | None = None
    extras: dict[str, np.ndarray] = field(default_factory=dict)
    start: datetime | None = None
    source_path: Path | None = None

    @property
    def duration_s(self) -> float:
        return float(self.t_s[-1])

    def watts(self, P_rated_W: float = 180.0) -> np.ndarray:
        """Heater power in watts (duty × rated power)."""
        if self.duty is None:
            raise ValueError(f"run {self.name!r} has no heater power column")
        return self.duty * P_rated_W

    def heater_input(self, P_rated_W: float = 180.0) -> PiecewiseConstant:
        """Heater watts as a zero-order-hold signal for ``run_open_loop``."""
        return PiecewiseConstant(self.t_s, self.watts(P_rated_W))

    def resample(self, dt: float = 1.0) -> MeasuredRun:
        """Uniform grid ``0, dt, 2dt, ... < duration``.

        Temperature and target are linearly interpolated; duty and other columns use
        previous-value hold (what the heater actually did).
        """
        grid = np.arange(0.0, self.t_s[-1], dt)
        idx = np.searchsorted(self.t_s, grid, side="right") - 1

        def hold(a: np.ndarray | None) -> np.ndarray | None:
            return None if a is None else a[idx]

        target = None if self.target_C is None else np.interp(grid, self.t_s, self.target_C)
        return replace(
            self,
            t_s=grid,
            T_C=np.interp(grid, self.t_s, self.T_C),
            target_C=target,
            duty=hold(self.duty),
            extras={k: v[idx] for k, v in self.extras.items()},
        )


def _parse_time(s: str) -> datetime:
    return datetime.fromisoformat(s.strip())


def _to_float(s: str | None) -> float:
    s = (s or "").strip()  # None: the row was cut off
    return float(s) if s else float("nan")


def load_log(path: str | Path) -> MeasuredRun:
    """Read one CSV log (any of the known formats)."""
    path = Path(path)
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise ValueError(f"{path}: no data rows")
    cols = list(rows[0].keys())
    for needed in ("timestamp", "temperature"):
        if needed not in cols:
            raise ValueError(f"{path}: missing column {needed!r} (have {cols})")

    times = [_parse_time(r["timestamp"]) for r in rows]
    aware = {t.tzinfo is not None for t in times}
    if len(aware) > 1:
        raise ValueError(f"{path}: mixes timezone-aware and naive timestamps")
    t0 = times[0]
    t_s = np.array([(t - t0).total_seconds() for t in times])
    order = np.argsort(t_s, kind="stable")
    if np.any(np.diff(t_s) < 0):
        rows = [rows[i] for i in order]
        t_s = t_s[order]
    # drop exact duplicate timestamps (keep the last reading)
    keep = np.append(np.diff(t_s) > 0, True)
    rows = [r for r, k in zip(rows, keep, strict=True) if k]
    t_s = t_s[keep]

    def column(name: str) -> np.ndarray:
        return np.array([_to_float(r[name]) for r in rows])

    power_col = next((c for c in _POWER_COLUMNS if c in cols), None)
    skip = {"id", "session_id", "timestamp", "temperature", "target", *_POWER_COLUMNS}
    extras: dict[str, np.ndarray] = {}
    for c in cols:
        if c in skip:
            continue
        try:
            extras[c] = column(c)
        except ValueError:
            continue  # non-numeric (for example control_mode); Stage 4 will handle these
    return MeasuredRun(
        name=path.stem,
        t_s=t_s,
        T_C=column("temperature"),
        target_C=column("target") if "target" in cols else None,
        duty=column(power_col) if power_col else None,
        extras=extras,
        start=t0,
        source_path=path,
    )
