"""A model against a real log: give it the logged heater duty, and see whether it gets as warm."""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from bathsim.core.issues import ValidationError, errors
from bathsim.core.model import Env, InitialConditions
from bathsim.core.openloop import Trajectory, run_open_loop
from bathsim.core.scenario import Scenario, _resolve
from bathsim.data.logs import MeasuredRun

#: A log that starts this close to room temperature (°C) started with everything cold.
COLD_C = 1.0


@dataclass(frozen=True)
class LogComparison:
    """The model's answer to a log. Differences are model minus measured, in °C."""

    trajectory: Trajectory
    rms_C: float
    worst_C: float


def clean_log(run: MeasuredRun) -> MeasuredRun:
    """Without failed readings. A target of 0 °C, which the board logs while off, becomes NaN.

    Raises:
        ValueError: If fewer than two readings are left.
    """
    good = np.isfinite(run.T_C) & (run.T_C > 0)
    if good.sum() < 2:
        raise ValueError(f"{run.name}: has no usable temperatures")
    target = run.target_C
    if target is not None:
        target = np.where(target > 0, target, np.nan)[good]
    duty = None if run.duty is None else np.nan_to_num(run.duty)[good]
    return replace(
        run,
        t_s=run.t_s[good] - run.t_s[good][0],
        T_C=run.T_C[good],
        target_C=target,
        duty=duty,
        extras={k: v[good] for k, v in run.extras.items()},
    )


def compare_with_log(scenario: Scenario, run: MeasuredRun, T_room: float) -> LogComparison:
    """Run the scenario's model with the heater duty of a log.

    Only the scenario's model, solver and heater power are used. The log doesn't say how warm
    the parts are that weren't measured. If it starts near room temperature, all of them start
    there too. Otherwise the bath is assumed to have held that temperature for a long time.

    Raises:
        ValueError: If the log has no duty, or the model can't be used.
    """
    run = clean_log(run)
    if run.duty is None:
        raise ValueError("this log has no heater duty")
    parts, issues = _resolve(scenario)
    bad = [i for i in errors(issues) if i.path.split(".")[0] in ("model", "solver", "actuator")]
    if bad:
        raise ValidationError(bad, "scenario")
    model, start = parts["model"], float(run.T_C[0])
    if start < T_room + COLD_C:
        states = dict(zip(model.state_names, model.rest(start).tolist(), strict=True))
        init = InitialConditions.explicit(states, T_room, u_before_start_W=0.0)
    else:
        init = InitialConditions.steady(start, T_room)
    trajectory = run_open_loop(
        model,
        init,
        run.heater_input(parts["actuator"].p.P_rated_W),
        run.duration_s,
        solver=parts["solver"],
        env=Env(T_room=T_room),
    )
    off = np.interp(run.t_s, trajectory.t, trajectory["T_probe"]) - run.T_C
    # Every second counts the same, however often the log has a reading.
    seconds = np.gradient(run.t_s)
    rms = float(np.sqrt((off**2 * seconds).sum() / seconds.sum()))
    return LogComparison(trajectory, rms, float(off[np.argmax(np.abs(off))]))
