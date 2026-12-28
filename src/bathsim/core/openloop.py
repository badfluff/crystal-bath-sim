"""Open-loop simulation: drive a model with a known heater-power signal.

The C++ engine does the run (``open_loop.cpp``). This module prepares it and packs the result.
"""

from __future__ import annotations

import csv
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from bathsim import engine
from bathsim.core.model import Env, InitialConditions, resolve_initial
from bathsim.core.params import ParamsBase
from bathsim.core.paramsets import ParamSet, default_param_set
from bathsim.core.registry import MODELS, SOLVERS, Registry
from bathsim.core.signals import PiecewiseConstant

#: Times closer than this (seconds) count as the same instant.
TOL = 1e-9


@dataclass
class Trajectory:
    """Recorded result of a run. Arrays are aligned with ``t``."""

    t: np.ndarray
    states: Mapping[str, np.ndarray]
    outputs: Mapping[str, np.ndarray]
    u_cmd_W: np.ndarray
    u_applied_W: np.ndarray
    T_room: np.ndarray
    meta: dict[str, Any] = field(default_factory=dict)

    def __getitem__(self, name: str) -> np.ndarray:
        """An output, a state, or one of ``t``, ``u_cmd_W``, ``u_applied_W``, ``T_room``."""
        if name in self.outputs:
            return self.outputs[name]
        if name in self.states:
            return self.states[name]
        if name in ("t", "u_cmd_W", "u_applied_W", "T_room"):
            return getattr(self, name)
        raise KeyError(f"no signal {name!r}; have {sorted(self.signal_names())}")

    def signal_names(self) -> list[str]:
        names = ["t", "u_cmd_W", "u_applied_W", "T_room", *self.outputs]
        names += [s for s in self.states if s not in self.outputs]
        return names

    def final_state(self) -> np.ndarray:
        return np.array([v[-1] for v in self.states.values()])

    def to_csv(self, path: str | Path) -> Path:
        path = Path(path)
        names = self.signal_names()
        cols = [self[n] for n in names]
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(names)
            for row in zip(*cols, strict=True):
                w.writerow([f"{v:.10g}" for v in row])
        return path


def as_signal(value: Any, name: str) -> PiecewiseConstant:
    """A signal from a number, an :class:`Env`, ``(times, values)``, or a signal."""
    if isinstance(value, PiecewiseConstant):
        return value
    if isinstance(value, int | float | Env):
        return PiecewiseConstant.constant(value)
    if isinstance(value, tuple) and len(value) == 2:
        return PiecewiseConstant(value[0], value[1])
    raise TypeError(f"{name}: expected a number, PiecewiseConstant or (times, values)")


def build(value: Any, registry: Registry, default: str = "") -> Any:
    """A block from an instance, a registry name, or None for the default."""
    if value is None:
        value = default
    return registry.get(value)() if isinstance(value, str) else value


def build_model(
    model: engine.Model | str, params: ParamSet | ParamsBase | None
) -> tuple[engine.Model, str]:
    """The model with its parameters, and a label for where those came from.

    ``params`` replaces the parameters of a model that already has some.
    """
    cls = MODELS.get(model) if isinstance(model, str) else type(model)
    if params is None and isinstance(model, str):
        params = default_param_set(model)
    if isinstance(params, ParamSet):
        return cls(params.params), params.label
    return (model if params is None else cls(params)), "custom"


def record_times(t_end: float, record_dt: float) -> np.ndarray:
    """Every ``record_dt`` seconds from 0, and always ``t_end`` itself."""
    if t_end <= 0 or record_dt <= 0:
        raise ValueError("t_end and record_dt must be positive")
    n = int(np.floor(t_end / record_dt + TOL)) + 1
    times = np.minimum(np.arange(n) * record_dt, t_end)
    return np.append(times, t_end) if t_end - times[-1] > TOL else times


def run_open_loop(
    model: engine.Model | str,
    init: InitialConditions,
    u_W: float | PiecewiseConstant | tuple,
    t_end: float,
    *,
    params: ParamSet | ParamsBase | None = None,
    solver: engine.Solver | str | None = None,
    env: Env | PiecewiseConstant | None = None,
    record_dt: float = 1.0,
) -> Trajectory:
    """Simulate ``model`` from ``init`` with heater power ``u_W`` for ``t_end`` seconds.

    Args:
        model: Model instance or registry name.
        init: Initial conditions.
        u_W: Commanded heater power in watts: a constant, a :class:`PiecewiseConstant`, or a
            ``(times, values)`` tuple. The model's input delay is applied on top.
        t_end: Simulation length in seconds.
        params: Parameter set or Params instance. Default: the model's default set.
        solver: Solver instance or registry name (default ``"rk4"``).
        env: Environment, constant or piecewise. Default: ``Env(T_room=init.T_room)``.
        record_dt: Recording interval in seconds (``t_end`` is always recorded too).
    """
    times = record_times(t_end, record_dt)
    m, label = build_model(model, params)
    power = as_signal(u_W, "u_W")
    x0, u_before = resolve_initial(m, init)
    setup = engine.PlantSetup(
        model=m,
        solver=build(solver, SOLVERS, "rk4"),
        env=as_signal(env if env is not None else Env(T_room=init.T_room), "env"),
        x0=x0,
        u_before_W=u_before,
        record_times=times,
    )
    wall0 = time.perf_counter()
    r = engine.open_loop(setup, power)
    meta: dict[str, Any] = {
        "model": m.name,
        "param_set": label,
        "params": m.p.to_dict(),
        "solver": setup.solver.describe(),
        "init": init,
        "input_delay_s": m.input_delay_s,
        "u_before_start_W": u_before,
        "wall_time_s": time.perf_counter() - wall0,
    }
    u_cmd = np.array([power.value_at(t + TOL) for t in times.tolist()], dtype=float)
    return Trajectory(times, r.states, r.outputs, u_cmd, r.u_applied_W, r.T_room, meta)


def standard_input(heat_W: float = 180.0, heat_s: float = 1200.0, then_W: float = 0.0):
    """The Stage 1 standard test input: ``heat_W`` for ``heat_s`` seconds, then ``then_W``."""
    return PiecewiseConstant([0.0, heat_s], [heat_W, then_W])


__all__ = ["Trajectory", "run_open_loop", "standard_input"]
