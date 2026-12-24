"""Feed a logged run to a controller and see what it would have commanded.

This checks a controller by itself: the temperatures come from the log, so its output has no
effect on them. If the controller is a faithful copy of the one that made the log, its duty
matches the logged duty.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from bathsim.core.controller import ControlContext, Controller
from bathsim.core.sensor import Reading
from bathsim.data.logs import MeasuredRun

#: The firmware limits the time step it hands the PID to this range (``DT_MIN_S``, ``DT_MAX_S``).
DT_MIN_S, DT_MAX_S = 0.05, 5.0


@dataclass(frozen=True)
class ControllerReplay:
    """What a controller commanded at each logged reading."""

    t: np.ndarray
    duty: np.ndarray
    telemetry: dict[str, np.ndarray]


def replay_controller(controller: Controller, run: MeasuredRun) -> ControllerReplay:
    """Run ``controller`` on the logged temperatures and targets, once per logged reading.

    Deciding at every reading is what the firmware behind the existing logs did.
    """
    if run.target_C is None:
        raise ValueError(f"run {run.name!r} has no target column")
    controller.reset()
    duty = np.empty(len(run.t_s))
    rows: list[dict[str, float]] = []
    t_prev: float | None = None
    for i, (t, T, target) in enumerate(
        zip(run.t_s.tolist(), run.T_C.tolist(), run.target_C.tolist(), strict=True)
    ):
        dt = 0.0 if t_prev is None else min(max(t - t_prev, DT_MIN_S), DT_MAX_S)
        ctx = ControlContext(t=t, dt=dt, setpoint=target, measured=T, readings=(Reading(t, t, T),))
        duty[i] = min(max(controller.update(ctx), 0.0), 1.0)
        rows.append(controller.telemetry())
        t_prev = t
    names = rows[0] if rows else {}
    return ControllerReplay(run.t_s, duty, {n: np.array([r[n] for r in rows]) for n in names})
