"""Closed-loop simulation: the controller reads the sensor and drives the heater.

The C++ engine does the run. ``loop.hpp`` explains the order of events. This module prepares the
run and packs the result.
"""

from __future__ import annotations

import csv
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Literal

import numpy as np

from bathsim import engine
from bathsim.core.controller import Controller
from bathsim.core.lazy import LazyArrays
from bathsim.core.metrics import MetricOptions, Metrics, compute_metrics
from bathsim.core.model import Env, InitialConditions, resolve_initial
from bathsim.core.openloop import TOL, as_signal, build, build_model, record_times
from bathsim.core.params import ParamsBase
from bathsim.core.paramsets import ParamSet
from bathsim.core.registry import ACTUATORS, CONTROLLERS, SENSORS, SOLVERS
from bathsim.core.setpoint import Phase, Piece, PieceTable, Setpoint
from bathsim.core.signals import PiecewiseConstant

#: Shortest time between two ``progress`` calls, in seconds of real time.
_PROGRESS_S = 0.05

DecideOn = Literal["period", "reading"]


class SimulationCancelled(Exception):
    """The run was stopped because its ``cancel`` function returned True."""


@dataclass
class SimResult:
    """Result of a closed-loop run.

    Attributes:
        t: Recording times in seconds.
        signals: Arrays aligned with ``t``: model outputs and states, ``setpoint``,
            ``measured`` (newest reading), ``duty``, ``duty_raw`` (before limiting to 0..1),
            ``u_cmd_W``, ``u_applied_W`` (after the model's delay), ``T_room``, and the
            controller's telemetry. Values that don't exist yet are NaN. Each array here, in
            ``decisions`` and in ``readings`` is made when it is first used.
        decisions: One entry per controller call: ``t``, ``setpoint``, ``measured``, ``duty``,
            ``duty_raw`` and telemetry.
        readings: One entry per finished reading: ``t_sample``, ``t_ready``, ``T_C``.
        meta: Which blocks and settings produced the run.
        target: The target as straight pieces.
        phases: The stretches of the run that :meth:`metrics` scores.
        scenario: The :class:`~bathsim.core.scenario.Scenario`, if ``simulate`` made this result.
    """

    t: np.ndarray
    signals: Mapping[str, np.ndarray]
    decisions: Mapping[str, np.ndarray]
    readings: Mapping[str, np.ndarray]
    target: PieceTable
    phases: tuple[Phase, ...]
    meta: dict[str, Any] = field(default_factory=dict)
    scenario: Any = None

    def __getitem__(self, name: str) -> np.ndarray:
        if name == "t":
            return self.t
        try:
            return self.signals[name]
        except KeyError:
            raise KeyError(f"no signal {name!r}; have {sorted(self.signals)}") from None

    def metrics(self, options: MetricOptions | None = None) -> Metrics:
        """Scores for each phase of the run."""
        return compute_metrics(self, options)

    def to_csv(self, path: str | Path) -> Path:
        """Write ``t`` and every signal as columns."""
        path = Path(path)
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["t", *self.signals])
            for row in zip(self.t, *self.signals.values(), strict=True):
                w.writerow([f"{v:.10g}" for v in row])
        return path


def run_closed_loop(
    model: engine.Model | str,
    controller: Controller | str,
    setpoint: Setpoint | float,
    init: InitialConditions,
    t_end: float,
    *,
    params: ParamSet | ParamsBase | None = None,
    solver: engine.Solver | str | None = None,
    sensor: engine.Sensor | str | None = None,
    actuator: engine.Actuator | str | None = None,
    env: Env | PiecewiseConstant | None = None,
    decide_on: DecideOn = "period",
    record_dt: float = 1.0,
    seed: int = 0,
    progress: Callable[[float], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> SimResult:
    """Simulate a controller driving the bath for ``t_end`` seconds.

    Args:
        model: Model instance or registry name.
        controller: Controller instance or registry name.
        setpoint: Target over time, or a number for a constant target.
        init: Initial conditions. With ``steady``, the controller starts from the holding duty.
        t_end: Simulation length in seconds.
        params: Parameter set or Params instance for the model. Default: its default set.
        solver: Solver instance or registry name (default ``"rk4"``).
        sensor: Sensor instance or registry name (default ``"ds18b20"``).
        actuator: Actuator instance or registry name (default ``"averaged"``).
        env: Environment, constant or piecewise. Default: ``Env(T_room=init.T_room)``.
        decide_on: ``"period"`` picks one duty per PWM period. ``"reading"`` picks a new one at
            every reading, even partway through a period, as the firmware behind the 2025
            and 2026 logs did.
        record_dt: Recording interval in seconds (``t_end`` is always recorded too).
        seed: Seed for the sensor's noise.
        progress: Called now and then with the finished fraction, from 0 to 1.
        cancel: Asked now and then whether to stop. If it returns True, the run raises
            :class:`SimulationCancelled`.
    """
    times = record_times(t_end, record_dt)
    if decide_on not in ("period", "reading"):
        raise ValueError(f"decide_on must be 'period' or 'reading', got {decide_on!r}")
    m, label = build_model(model, params)
    ctl: Controller = build(controller, CONTROLLERS)
    sen: engine.Sensor = build(sensor, SENSORS, "ds18b20")
    act: engine.Actuator = build(actuator, ACTUATORS, "averaged")
    target = setpoint.table if isinstance(setpoint, Setpoint) else _constant(setpoint)
    phases = (setpoint if isinstance(setpoint, Setpoint) else target).phases(t_end)
    if t_end <= sen.first_reading_s:
        raise ValueError(
            f"t_end must be later than the first reading, at {sen.first_reading_s:g} s"
        )
    x0, u_before = resolve_initial(m, init)
    duty_before = min(max(u_before / act.p.P_rated_W, 0.0), 1.0)
    setup = engine.PlantSetup(
        model=m,
        solver=build(solver, SOLVERS, "rk4"),
        env=as_signal(env if env is not None else Env(T_room=init.T_room), "env"),
        x0=x0,
        u_before_W=u_before,
        record_times=times,
    )
    wall0 = time.perf_counter()
    record = engine.closed_loop(
        setup,
        sensor=sen,
        actuator=act,
        library=ctl.library,
        params=ctl.p,
        target=target,
        duty_before=duty_before,
        decide_on=decide_on,
        t_end=t_end,
        seed=seed,
        check=_checker(t_end, progress, cancel),
    )
    if progress is not None:
        progress(1.0)
    wall = time.perf_counter() - wall0
    signals = _signals(times, record, target, duty_before)
    meta = {
        "model": m.name,
        "param_set": label,
        "params": m.p.to_dict(),
        "solver": setup.solver.describe(),
        "controller": ctl.name,
        "controller_params": ctl.p.to_dict(),
        "sensor": sen.name,
        "sensor_params": sen.p.to_dict(),
        "actuator": act.name,
        "actuator_params": act.p.to_dict(),
        "decide_on": decide_on,
        "init": init,
        "seed": seed,
        "wall_time_s": wall,
    }
    return SimResult(times, signals, record.decisions, record.readings, target, phases, meta)


def _checker(
    t_end: float, progress: Callable[[float], None] | None, cancel: Callable[[], bool] | None
) -> Callable[[float], None]:
    """A function that the engine calls now and then with the simulated time."""
    due = 0.0

    def check(t: float) -> None:
        nonlocal due
        if cancel is not None and cancel():
            raise SimulationCancelled(f"cancelled at t = {t:g} s of {t_end:g} s")
        if progress is not None and time.perf_counter() >= due:
            progress(t / t_end)
            due = time.perf_counter() + _PROGRESS_S

    return check


def _signals(
    t: np.ndarray, r: engine.LoopRecord, target: PieceTable, duty_before: float
) -> LazyArrays:
    """Everything the engine recorded, at the recording times."""
    makers = _makers(r.outputs)
    makers |= {k: v for k, v in _makers(r.states).items() if k not in makers}
    makers["setpoint"] = lambda: target.values(t)
    makers["measured"] = lambda: _held(t, r.readings["t_ready"], r.readings["T_C"])
    for name in r.decisions:
        if name not in ("t", "setpoint", "measured"):
            before = duty_before if name in ("duty", "duty_raw") else math.nan
            makers[name] = partial(_held_decision, t, r.decisions, name, before)
    makers["u_cmd_W"] = lambda: _held(t, r.power_t, r.power_W)
    makers["u_applied_W"] = lambda: r.u_applied_W
    makers["T_room"] = lambda: r.T_room
    return LazyArrays(makers)


def _makers(arrays: Mapping[str, np.ndarray]) -> dict[str, Callable[[], np.ndarray]]:
    return {name: partial(arrays.__getitem__, name) for name in arrays}


def _held_decision(
    t: np.ndarray, decisions: Mapping[str, np.ndarray], name: str, before: float
) -> np.ndarray:
    return _held(t, decisions["t"], decisions[name], before)


def _constant(value: Any) -> PieceTable:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"setpoint must be a Setpoint or a number, got {value!r}")
    return PieceTable([Piece(0.0, float(value))])


def _held(t: np.ndarray, times: np.ndarray, values: np.ndarray, before: float = math.nan):
    """``values`` held from ``times``, sampled at ``t``. ``before`` applies until the first."""
    idx = np.searchsorted(times, t + TOL, side="right") - 1
    return np.concatenate([[before], values])[idx + 1]


__all__ = [
    "DecideOn",
    "SimResult",
    "SimulationCancelled",
    "run_closed_loop",
]
