"""The C++ engine, seen from Python.

:func:`loop` does the same job as ``_python_loop`` in :mod:`bathsim.core.closedloop`. It hands a
:class:`~bathsim.core.closedloop.RunSetup` to the compiled package ``bathsim_engine`` (the ``cpp/``
folder) and gives back a :class:`~bathsim.core.closedloop.LoopOutput`.

:func:`why_not` says whether a run can use it. The package is optional: without it, everything runs
in Python.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import numpy as np

from bathsim.actuators.heater import Averaged, SlowPWM
from bathsim.controllers.compiled import library_of
from bathsim.core.controller import ControlContext, Controller
from bathsim.core.model import Env
from bathsim.core.sensor import Reading
from bathsim.models.empirical import EmpiricalFOPDT, EmpiricalSOPDT
from bathsim.models.theoretical import Theoretical3Node, Theoretical4Node
from bathsim.models.theoretical_1node import Theoretical1Node
from bathsim.sensors.ds18b20 import DS18B20
from bathsim.sensors.ideal import Ideal
from bathsim.solvers.fixed_step import RK4, Euler

#: The ``bathsim_engine.VERSION`` this file was written for.
VERSION = 3

#: Python class -> name in C++. A subclass doesn't count, since it may behave differently.
MODELS = {
    EmpiricalFOPDT: "empirical_fopdt",
    EmpiricalSOPDT: "empirical_sopdt",
    Theoretical1Node: "theoretical_1node",
    Theoretical3Node: "theoretical_3node",
    Theoretical4Node: "theoretical_4node",
}
SOLVERS = {Euler: "euler", RK4: "rk4"}
SENSORS = (DS18B20, Ideal)
ACTUATORS = (Averaged, SlowPWM)

_REBUILD = "uv sync --extra cpp"


def problem() -> str | None:
    """Why the C++ engine can't be used at all, or None if it can."""
    try:
        import bathsim_engine
    except ModuleNotFoundError:
        return f"the C++ engine isn't installed ({_REBUILD})"
    except ImportError as exc:
        return f"the C++ engine doesn't load: {exc}"
    if bathsim_engine.VERSION != VERSION:
        return f"the installed C++ engine is another version ({_REBUILD})"
    return None


def why_not(model: Any, solver: Any, sensor: Any, actuator: Any, env: Any = None) -> str | None:
    """Why a run with these blocks can't use the C++ engine, or None if it can."""
    reason = problem()
    if reason is not None:
        return reason
    for kind, block, known in (
        ("model", model, MODELS),
        ("solver", solver, SOLVERS),
        ("sensor", sensor, SENSORS),
        ("actuator", actuator, ACTUATORS),
    ):
        if type(block) not in known:
            return f"the {kind} {type(block).__name__} exists only in Python"
    if env is not None and any(e.signals for e in (env.before, *env.values)):
        return "only the Python engine passes extra measured signals to the controller"
    return None


def loop(run: Any, check: Callable[[float], None]) -> Any:
    """Do one run in C++. ``check`` is called now and then with the simulated time."""
    import bathsim_engine

    from bathsim.core.closedloop import LoopOutput

    names = ["t", "setpoint", "measured", "duty", "duty_raw"]
    compiled = library_of(run.controller)
    if compiled is not None:
        library, params = compiled
        raw = bathsim_engine.run_compiled(_input(run), library, params, check)
        names += library.telemetry_names
        telemetry = {}
    else:
        adapter = _Adapter(run.controller, run.target.value)
        name = type(run.controller).__name__
        raw = bathsim_engine.run_python(_input(run), adapter.decide, name, check)
        telemetry = adapter.telemetry()
    decisions = dict(zip(names, _columns(raw["decisions"]), strict=True)) | telemetry
    power_t, power_W = _columns(raw["power"])
    u_applied, T_room = _columns(raw["applied"])
    return LoopOutput(
        states=raw["states"],
        outputs=dict(zip(run.model.output_names, _columns(raw["outputs"]), strict=True)),
        u_applied_W=u_applied,
        T_room=T_room,
        decisions=decisions,
        readings=dict(zip(("t_sample", "t_ready", "T_C"), _columns(raw["readings"]), strict=True)),
        power_t=power_t,
        power_W=power_W,
    )


def model(name: str, params: Any) -> Any:
    """The C++ model, for questions that need no run: derivatives, steady states and so on."""
    import bathsim_engine

    return bathsim_engine.Model(name, _model_params(params))


def open_loop(
    *,
    model: Any,
    params: Any,
    solver: Any,
    env: Any,
    x0: np.ndarray,
    u_before_W: float,
    power: Any,
    record_times: np.ndarray,
) -> dict[str, np.ndarray]:
    """A run with known heater power: tables ``states``, ``outputs`` and ``applied``.

    ``applied`` has the delayed heater power and the room temperature. ``power`` and ``env`` are
    :class:`~bathsim.core.signals.PiecewiseConstant`. Power before t = 0 is ``u_before_W``.
    """
    import bathsim_engine

    x = bathsim_engine.OpenLoopInput()
    _set_plant(x, model, params, solver, env, x0, u_before_W)
    later = [(t, w) for t, w in zip(power.times.tolist(), power.values, strict=True) if t > 0]
    changes = [(0.0, power.value_at(0.0)), *later]
    x.set_power(times=[t for t, _ in changes], watts=[float(w) for _, w in changes])
    x.set_record_times(record_times.tolist())
    return bathsim_engine.run_open_loop(x)


def _set_plant(
    x: Any, model: Any, params: Any, solver: Any, env: Any, x0: np.ndarray, u_before_W: float
) -> None:
    """The part of the input that every kind of run needs."""
    x.set_model(
        name=MODELS[type(model)],
        params=_model_params(params),
        x0=x0.tolist(),
        u_before_W=u_before_W,
    )
    x.set_solver(name=SOLVERS[type(solver)], max_step_s=solver.options.max_step_s)
    x.set_env(
        before=_env(env.before),
        times=env.times.tolist(),
        values=[_env(e) for e in env.values],
    )


def _columns(table: np.ndarray) -> list[np.ndarray]:
    """Each column as its own array, which keeps later calculations fast."""
    return [table[:, j].copy() for j in range(table.shape[1])]


def _input(run: Any) -> Any:
    import bathsim_engine

    x = bathsim_engine.RunInput()
    _set_plant(x, run.model, run.params, run.solver, run.env, run.x0, run.u_before_W)
    s = run.sensor.p
    noise_std = getattr(s, "noise_std_C", 0.0)
    x.set_sensor(
        sample_period_s=s.sample_period_s,
        latency_s=run.sensor.latency_s,
        resolution_C=getattr(s, "resolution_C", 0.0),
        noise_std_C=noise_std,
        noise=_noise(run) if noise_std > 0 else np.empty(0),
    )
    heater = run.actuator.p
    x.set_heater(
        switching=isinstance(run.actuator, SlowPWM),
        P_rated_W=heater.P_rated_W,
        period_s=heater.period_s,
        duty_before=run.duty_before,
    )
    x.set_target(pieces=[(p.t_start_s, p.T_start_C, p.rate_C_per_h) for p in run.target.pieces])
    x.set_timing(
        decide_every_reading=run.decide_on == "reading",
        t_end_s=run.t_end,
        record_dt_s=run.record_dt,
        n_records=len(run.rec_times),
    )
    return x


def _model_params(p: Any) -> dict[str, float]:
    """The parameters as numbers. The one option among them becomes 0 or 1."""
    values = p.to_dict()
    if "radiation" in values:
        values["explicit_radiation"] = float(values.pop("radiation") == "explicit")
    return values


def _env(e: Env) -> tuple[float, bool]:
    return float(e.T_room), bool(e.stirrer_on)


def _noise(run: Any) -> np.ndarray:
    """The numbers ``Sensor.measure`` would draw one at a time, all at once."""
    n = math.floor(run.t_end / run.sensor.p.sample_period_s) + 2
    return np.random.default_rng(run.seed).standard_normal(n)


class _Adapter:
    """Lets the C++ loop call a Python controller, and keeps its telemetry."""

    def __init__(self, controller: Controller, setpoint_at: Callable[[float], float]) -> None:
        self.controller = controller
        self.setpoint_at = setpoint_at
        self.rows: list[dict[str, float]] = []

    def decide(self, t, dt, setpoint, measured, readings, setpoint_rate) -> float:
        ctx = ControlContext(
            t=t,
            dt=dt,
            setpoint=setpoint,
            measured=measured,
            readings=tuple(Reading(*r) for r in readings),
            setpoint_at=self.setpoint_at,
            setpoint_rate=setpoint_rate,
        )
        duty = float(self.controller.update(ctx))
        self.rows.append(self.controller.telemetry())
        return duty

    def telemetry(self) -> dict[str, np.ndarray]:
        names = self.rows[0] if self.rows else {}
        return {n: np.array([row[n] for row in self.rows]) for n in names}
