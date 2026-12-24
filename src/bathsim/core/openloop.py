"""Open-loop simulation: drive a model with a known heater-power signal.

This is the Stage 1 run loop. Stage 2's closed-loop ``simulate()`` reuses the same pieces
(``Stepper``, ``DelayLine``, segment splitting); here the input is known in advance.

Algorithm:

1. Resolve the initial state and the pre-start heater power.
2. Build segment boundaries from every input change, every *delayed* input change, every
   environment change and every record time.
3. Advance the stepper across each segment with the delayed input and environment held
   constant, recording states and outputs at record times.
"""

from __future__ import annotations

import csv
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from bathsim.core.model import Env, InitialConditions, Model, resolve_initial
from bathsim.core.params import ParamsBase
from bathsim.core.paramsets import ParamSet, default_param_set
from bathsim.core.registry import MODELS, SOLVERS
from bathsim.core.signals import DelayLine, PiecewiseConstant
from bathsim.core.solver import Solver, Stepper

#: Boundaries closer than this (seconds) are merged.
_MERGE_TOL = 1e-9


@dataclass
class Trajectory:
    """Recorded result of a run. Arrays are aligned with ``t``."""

    t: np.ndarray
    states: dict[str, np.ndarray]
    outputs: dict[str, np.ndarray]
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


def _as_signal(value: Any, name: str) -> PiecewiseConstant:
    if isinstance(value, PiecewiseConstant):
        return value
    if isinstance(value, int | float | Env):
        return PiecewiseConstant.constant(value)
    if isinstance(value, tuple) and len(value) == 2:
        return PiecewiseConstant(value[0], value[1])
    raise TypeError(f"{name}: expected a number, PiecewiseConstant or (times, values)")


def _load_builtins() -> None:
    # Importing the packages registers the built-in models and solvers.
    import bathsim.models  # noqa: F401
    import bathsim.solvers  # noqa: F401


def _resolve_model(model: Model | str) -> Model:
    _load_builtins()
    return MODELS.get(model)() if isinstance(model, str) else model


def _resolve_params(model: Model, model_name: str | None, params: Any) -> tuple[ParamsBase, str]:
    if isinstance(params, ParamSet):
        return params.params.checked(), params.label
    if isinstance(params, ParamsBase):
        return params.checked(), "custom"
    if params is None:
        if model_name is None:
            return model.Params().checked(), "defaults"
        ps = default_param_set(model_name)
        return ps.params, ps.label
    raise TypeError("params must be a ParamSet, a Params instance or None")


def _resolve_solver(solver: Solver | str | None) -> Solver:
    _load_builtins()
    if solver is None:
        return SOLVERS.get("rk4")()
    if isinstance(solver, str):
        return SOLVERS.get(solver)()
    return solver


def _boundaries(t_end: float, record_dt: float, *extra: np.ndarray) -> tuple[np.ndarray, set]:
    n_rec = int(np.floor(t_end / record_dt * (1 + 1e-12)))
    rec = np.arange(n_rec + 1) * record_dt
    if t_end - rec[-1] > _MERGE_TOL:
        rec = np.append(rec, t_end)
    allb = np.concatenate([rec, *extra]) if extra else rec
    allb = np.unique(allb[(allb >= 0) & (allb <= t_end)])
    # merge near-duplicates (keep the first of each cluster)
    keep = np.concatenate([[True], np.diff(allb) > _MERGE_TOL])
    allb = allb[keep]
    rec_idx = set(np.searchsorted(allb, rec - _MERGE_TOL).tolist())
    return allb, rec_idx


def run_open_loop(
    model: Model | str,
    init: InitialConditions,
    u_W: float | PiecewiseConstant | tuple,
    t_end: float,
    *,
    params: ParamSet | ParamsBase | None = None,
    solver: Solver | str | None = None,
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
        solver: Solver instance or registry name (default ``"rk4"``). Ignored for discrete
            models.
        env: Environment, constant or piecewise. Default: ``Env(T_room=init.T_room)``.
        record_dt: Recording interval in seconds (``t_end`` is always recorded too).
    """
    if t_end <= 0 or record_dt <= 0:
        raise ValueError("t_end and record_dt must be positive")
    model_name = model if isinstance(model, str) else None
    m = _resolve_model(model)
    p, pset_label = _resolve_params(m, model_name, params)
    s = _resolve_solver(solver)
    stepper = Stepper(m, p, s)

    u_sig = _as_signal(u_W, "u_W")
    env_sig = _as_signal(env if env is not None else Env(T_room=init.T_room), "env")
    for e in [env_sig.before, *env_sig.values]:
        missing = [n for n in m.env_inputs if not e.has(n)]
        if missing:
            raise ValueError(f"env is missing {missing}, needed by {type(m).__name__}")

    x, u_before = resolve_initial(m, p, init)
    delay = DelayLine(m.input_delay_s(p), u_before)
    # Commands before t=0 are represented by u_before; the signal starts at t=0.
    delay.push(0.0, u_sig.value_at(0.0))
    for t_c in u_sig.breakpoints(0.0, t_end):
        delay.push(float(t_c), u_sig.value_at(float(t_c)))

    bounds, rec_idx = _boundaries(
        t_end,
        record_dt,
        u_sig.breakpoints(0.0, t_end),
        delay.breakpoints(0.0, t_end),
        env_sig.breakpoints(0.0, t_end),
    )
    n_rec = len(rec_idx)
    t_rec = np.empty(n_rec)
    X = np.empty((n_rec, m.n_states()))
    outs: dict[str, np.ndarray] = {}
    u_cmd = np.empty(n_rec)
    u_app = np.empty(n_rec)
    T_room = np.empty(n_rec)

    def record(k: int, t: float, x: np.ndarray, seg: tuple[float, float]) -> None:
        e = env_sig.value_on(*seg)
        t_rec[k] = t
        X[k] = x
        u_cmd[k] = u_sig.value_on(*seg)
        u_app[k] = delay.value_on(*seg)
        T_room[k] = e.T_room
        for key, val in m.outputs(x, e, p).items():
            if key not in outs:
                outs[key] = np.empty(n_rec)
            outs[key][k] = val

    wall0 = time.perf_counter()
    k = 0
    n_b = len(bounds)
    for i in range(n_b):
        t_a = float(bounds[i])
        nxt = (t_a, float(bounds[i + 1])) if i + 1 < n_b else (t_a, t_a)
        if i in rec_idx:
            # Inputs recorded at t are those in force on the segment that starts at t
            # (for the final point, the segment that ends there).
            seg = nxt if i + 1 < n_b else (float(bounds[i - 1]), t_a)
            record(k, t_a, x, seg)
            k += 1
        if i + 1 < n_b:
            t0, t1 = nxt
            x = stepper.advance(x, delay.value_on(t0, t1), env_sig.value_on(t0, t1), t0, t1)
    wall = time.perf_counter() - wall0

    meta: dict[str, Any] = {
        "model": model_name or type(m).__name__,
        "param_set": pset_label,
        "params": p.to_dict(),
        "solver": stepper.solver.describe() if stepper.solver else None,
        "init": init,
        "input_delay_s": delay.delay_s,
        "u_before_start_W": u_before,
        "n_segments": n_b - 1,
        "wall_time_s": wall,
    }
    states = {name: X[:, j].copy() for j, name in enumerate(m.state_names)}
    return Trajectory(t_rec, states, outs, u_cmd, u_app, T_room, meta)


def standard_input(heat_W: float = 180.0, heat_s: float = 1200.0, then_W: float = 0.0):
    """The Stage 1 standard test input: ``heat_W`` for ``heat_s`` seconds, then ``then_W``."""
    return PiecewiseConstant([0.0, heat_s], [heat_W, then_W])


__all__ = ["Trajectory", "run_open_loop", "standard_input"]
