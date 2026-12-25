"""Closed-loop simulation: the controller reads the sensor and drives the heater.

The loop jumps from event to event. When several fall at the same time, they run in this order:

1. **Sample**: the sensor looks at the probe temperature.
2. **Ready**: a finished conversion reaches the controller's inbox.
3. **Decide**: the controller picks a duty, and the actuator turns it into heater power until
   the next decision.
4. **Record**: the state is stored for the result.

Between events, the plant advances through the same ``DelayLine`` and ``Stepper`` as the
open-loop runner. Time is split at every change in delayed heater power or environment, so
solvers never step across a jump.

The first decision happens when the first reading is ready, and PWM periods are counted from
there. Until then the heater keeps the power it had before the run (0 W from rest).

Two engines can do the loop: the one in this file, which is the reference, and the much faster C++
one (:mod:`bathsim.cpp_engine`). Everything before the loop (:class:`RunSetup`) and after it
(building the :class:`SimResult`) is shared.
"""

from __future__ import annotations

import csv
import math
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np

from bathsim.core.actuator import Actuator
from bathsim.core.controller import ControlContext, Controller
from bathsim.core.metrics import MetricOptions, Metrics, compute_metrics
from bathsim.core.model import ContinuousModel, Env, InitialConditions, Model, resolve_initial
from bathsim.core.openloop import _as_signal, _resolve_model, _resolve_params, _resolve_solver
from bathsim.core.params import ParamsBase
from bathsim.core.paramsets import ParamSet
from bathsim.core.registry import ACTUATORS, CONTROLLERS, SENSORS
from bathsim.core.sensor import Reading, Sensor
from bathsim.core.setpoint import Phase, Piece, PieceTable, Setpoint
from bathsim.core.signals import DelayLine, PiecewiseConstant
from bathsim.core.solver import Solver, Stepper

#: Times closer than this (seconds) count as the same instant.
_TOL = 1e-9

#: How many events pass between checks of ``cancel`` and ``progress``.
_CHECK_EVERY = 200
#: Shortest time between two ``progress`` calls, in seconds of real time.
_PROGRESS_S = 0.05

DecideOn = Literal["period", "reading"]
Engine = Literal["auto", "cpp", "python"]
#: Allowed values of ``engine``.
ENGINES: tuple[Engine, ...] = ("auto", "cpp", "python")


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
            controller's telemetry. Values that don't exist yet are NaN.
        decisions: One entry per controller call: ``t``, ``setpoint``, ``measured``, ``duty``,
            ``duty_raw`` and telemetry.
        readings: One entry per finished reading: ``t_sample``, ``t_ready``, ``T_C``.
        meta: Which blocks and settings produced the run.
        target: The target as straight pieces.
        phases: The stretches of the run that :meth:`metrics` scores.
        scenario: The :class:`~bathsim.core.scenario.Scenario`, if ``simulate`` made this result.
    """

    t: np.ndarray
    signals: dict[str, np.ndarray]
    decisions: dict[str, np.ndarray]
    readings: dict[str, np.ndarray]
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


@dataclass(frozen=True)
class RunSetup:
    """Everything an engine needs for one run, already checked."""

    model: Model
    params: ParamsBase
    solver: Solver
    sensor: Sensor
    actuator: Actuator
    controller: Controller
    target: PieceTable
    env: PiecewiseConstant
    x0: np.ndarray
    u_before_W: float
    duty_before: float
    decide_on: DecideOn
    t_end: float
    record_dt: float
    rec_times: np.ndarray
    seed: int


@dataclass
class LoopOutput:
    """What an engine returns: arrays with one entry per record, decision, reading or change."""

    states: np.ndarray
    outputs: dict[str, np.ndarray]
    u_applied_W: np.ndarray
    T_room: np.ndarray
    decisions: dict[str, np.ndarray]
    readings: dict[str, np.ndarray]
    power_t: np.ndarray
    power_W: np.ndarray


class _Plant:
    """Model, solver, delay line and environment, advanced together."""

    def __init__(self, run: RunSetup):
        self.model, self.p, self.env = run.model, run.params, run.env
        self.stepper = Stepper(run.model, run.params, run.solver)
        self.x = run.x0
        self.delay = DelayLine(run.model.input_delay_s(run.params), run.u_before_W)
        self.t = 0.0

    def advance_to(self, t: float) -> None:
        if t - self.t <= _TOL:
            return
        cuts = {self.t, t}
        cuts.update(self.delay.breakpoints(self.t, t).tolist())
        cuts.update(self.env.breakpoints(self.t, t).tolist())
        edges = sorted(cuts)
        for a, b in zip(edges, edges[1:], strict=False):
            u, e = self.delay.value_on(a, b), self.env.value_on(a, b)
            self.x = self.stepper.advance(self.x, u, e, a, b)
        self.t = t
        self.delay.prune(t)

    def env_now(self) -> Env:
        return self.env.value_at(self.t + _TOL)

    def outputs(self) -> dict[str, float]:
        return self.model.outputs(self.x, self.env_now(), self.p)


def _build(value: Any, registry, default: str):
    """An instance from an instance, a registry name, or None for the default."""
    if value is None:
        value = default
    return registry.get(value)() if isinstance(value, str) else value


def _load_builtins() -> None:
    import bathsim.actuators  # noqa: F401
    import bathsim.controllers  # noqa: F401
    import bathsim.sensors  # noqa: F401


def run_closed_loop(
    model: Model | str,
    controller: Controller | str,
    setpoint: Setpoint | float,
    init: InitialConditions,
    t_end: float,
    *,
    params: ParamSet | ParamsBase | None = None,
    solver: Solver | str | None = None,
    sensor: Sensor | str | None = None,
    actuator: Actuator | str | None = None,
    env: Env | PiecewiseConstant | None = None,
    decide_on: DecideOn = "period",
    record_dt: float = 1.0,
    seed: int = 0,
    engine: Engine = "auto",
    progress: Callable[[float], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> SimResult:
    """Simulate a controller driving the bath for ``t_end`` seconds.

    Args:
        model: Model instance or registry name.
        controller: Controller instance or registry name. It is reset first.
        setpoint: Target over time, or a number for a constant target.
        init: Initial conditions. With ``steady``, the controller starts from the holding duty.
        t_end: Simulation length in seconds.
        params: Parameter set or Params instance for the model. Default: its default set.
        solver: Solver instance or registry name (default ``"rk4"``).
        sensor: Sensor instance or registry name (default ``"ds18b20"``). It is reset first.
        actuator: Actuator instance or registry name (default ``"averaged"``).
        env: Environment, constant or piecewise. Default: ``Env(T_room=init.T_room)``.
        decide_on: ``"period"`` picks one duty per PWM period. ``"reading"`` picks a new one at
            every reading, even partway through a period, as the firmware behind the 2025
            and 2026 logs did.
        record_dt: Recording interval in seconds (``t_end`` is always recorded too).
        seed: Seed for the sensor's noise.
        engine: ``"cpp"``, ``"python"``, or ``"auto"`` for C++ if it is installed and has every
            block of this run. The results are the same up to rounding errors.
        progress: Called now and then with the finished fraction, from 0 to 1.
        cancel: Asked now and then whether to stop. If it returns True, the run raises
            :class:`SimulationCancelled`.
    """
    if t_end <= 0 or record_dt <= 0:
        raise ValueError("t_end and record_dt must be positive")
    if decide_on not in ("period", "reading"):
        raise ValueError(f"decide_on must be 'period' or 'reading', got {decide_on!r}")
    if engine not in ENGINES:
        raise ValueError(f"engine must be one of {', '.join(ENGINES)}, got {engine!r}")
    _load_builtins()
    model_name = model if isinstance(model, str) else None
    m = _resolve_model(model)
    p, pset_label = _resolve_params(m, model_name, params)
    ctl: Controller = _build(controller, CONTROLLERS, "")
    sen: Sensor = _build(sensor, SENSORS, "ds18b20")
    act: Actuator = _build(actuator, ACTUATORS, "averaged")
    target = setpoint.table if isinstance(setpoint, Setpoint) else _constant(setpoint)
    phases = (setpoint if isinstance(setpoint, Setpoint) else target).phases(t_end)
    env_sig = _as_signal(env if env is not None else Env(T_room=init.T_room), "env")
    for e in [env_sig.before, *env_sig.values]:
        missing = [n for n in m.env_inputs if not e.has(n)]
        if missing:
            raise ValueError(f"env is missing {missing}, needed by {type(m).__name__}")

    x0, u_before = resolve_initial(m, p, init)
    duty_before = min(max(u_before / act.p.P_rated_W, 0.0), 1.0)
    ctl.reset(duty_before)
    sen.reset(seed)

    first_decision = sen.ready_time(0)
    if t_end <= first_decision:
        raise ValueError(f"t_end must be later than the first reading, at {first_decision:g} s")
    n_rec = math.floor(t_end / record_dt + 1e-9) + 1
    rec_times = np.minimum(np.arange(n_rec) * record_dt, t_end)
    if t_end - rec_times[-1] > _TOL:
        rec_times = np.append(rec_times, t_end)

    run = RunSetup(
        model=m,
        params=p,
        solver=_resolve_solver(solver),
        sensor=sen,
        actuator=act,
        controller=ctl,
        target=target,
        env=env_sig,
        x0=x0,
        u_before_W=u_before,
        duty_before=duty_before,
        decide_on=decide_on,
        t_end=t_end,
        record_dt=record_dt,
        rec_times=rec_times,
        seed=seed,
    )
    loop, why_python = _choose_engine(engine, run)
    wall0 = time.perf_counter()
    out = loop(run, _checker(t_end, progress, cancel))
    if progress is not None:
        progress(1.0)
    wall = time.perf_counter() - wall0
    result = _build_result(run, out, phases)
    result.meta = {
        "engine": "cpp" if why_python is None else "python",
        "why_python": why_python,
        "controller_language": _controller_language(ctl, why_python is None),
        "model": model_name or type(m).__name__,
        "param_set": pset_label,
        "params": p.to_dict(),
        "solver": run.solver.describe() if isinstance(m, ContinuousModel) else None,
        "controller": type(ctl).__name__,
        "controller_params": ctl.p.to_dict(),
        "sensor": type(sen).__name__,
        "sensor_params": sen.p.to_dict(),
        "actuator": type(act).__name__,
        "actuator_params": act.p.to_dict(),
        "decide_on": decide_on,
        "init": init,
        "seed": seed,
        "wall_time_s": wall,
    }
    return result


Loop = Callable[[RunSetup, Callable[[float], None]], LoopOutput]


def _choose_engine(engine: Engine, run: RunSetup) -> tuple[Loop, str | None]:
    """The loop to use, and if it is the Python one, why."""
    if engine == "python":
        return _python_loop, "chosen"
    from bathsim import cpp_engine

    reason = cpp_engine.why_not(run.model, run.solver, run.sensor, run.actuator, run.env)
    if reason is None:
        return cpp_engine.loop, None
    if engine == "cpp":
        raise ValueError(f"can't use the C++ engine: {reason}")
    return _python_loop, reason


def _controller_language(controller: Controller, cpp_engine: bool) -> str:
    """``"cpp"`` or ``"python"``: what made the decisions. Built-in ones follow the engine."""
    from bathsim.controllers.compiled import CompiledController, library_of

    if cpp_engine:
        return "python" if library_of(controller) is None else "cpp"
    return "cpp" if isinstance(controller, CompiledController) else "python"


def _checker(
    t_end: float, progress: Callable[[float], None] | None, cancel: Callable[[], bool] | None
) -> Callable[[float], None]:
    """A function that engines call now and then with the simulated time."""
    due = 0.0

    def check(t: float) -> None:
        nonlocal due
        if cancel is not None and cancel():
            raise SimulationCancelled(f"cancelled at t = {t:g} s of {t_end:g} s")
        if progress is not None and time.perf_counter() >= due:
            progress(t / t_end)
            due = time.perf_counter() + _PROGRESS_S

    return check


def _python_loop(run: RunSetup, check: Callable[[float], None]) -> LoopOutput:
    """The reference engine."""
    m, ctl, sen, act, target = run.model, run.controller, run.sensor, run.actuator, run.target
    decide_on, t_end, rec_times = run.decide_on, run.t_end, run.rec_times.tolist()
    plant = _Plant(run)
    origin = sen.ready_time(0)  # first decision; PWM periods are counted from here

    converting: deque[Reading] = deque()  # sampled, not ready yet
    inbox: list[Reading] = []  # ready, not yet seen by a decision
    newest: Reading | None = None
    readings: list[Reading] = []
    decisions: list[dict[str, float]] = []
    power: list[tuple[float, float]] = [(0.0, run.u_before_W)]  # commanded watts over time
    rec_X = np.empty((len(rec_times), m.n_states()))
    rec_out: list[dict[str, float]] = []
    rec_u_applied = np.empty(len(rec_times))
    rec_T_room = np.empty(len(rec_times))

    def decide(k: int, t: float) -> None:
        assert newest is not None  # the first decision is never before the first reading
        if decide_on == "period":
            dt, t_next = act.period_s, origin + (k + 1) * act.period_s
        else:
            dt = t - decisions[-1]["t"] if decisions else 0.0
            t_next = sen.ready_time(k + 1)
        ctx = ControlContext(
            t=t,
            dt=dt,
            setpoint=target.value(t),
            measured=newest.T_C,
            readings=tuple(inbox),
            setpoint_at=target.value,
            setpoint_rate=target.rate(t),
            signals=plant.env_now().signals,
        )
        inbox.clear()
        raw = float(ctl.update(ctx))
        if not math.isfinite(raw):
            raise ValueError(f"{type(ctl).__name__} returned {raw} at t = {t:g} s")
        duty = min(max(raw, 0.0), 1.0)
        for t_change, watts in act.power(duty, t, t_next, origin):
            plant.delay.push(t_change, watts)
            power.append((t_change, watts))
        decisions.append(
            {
                "t": t,
                "setpoint": ctx.setpoint,
                "measured": ctx.measured,
                "duty": duty,
                "duty_raw": raw,
                **ctl.telemetry(),
            }
        )

    k_sample = k_decide = k_rec = 0
    t_decide = origin
    n_events = 0
    while k_rec < len(rec_times):
        if n_events % _CHECK_EVERY == 0:
            check(plant.t)
        n_events += 1
        t_sample = sen.sample_time(k_sample)
        t_ready = converting[0].t_ready if converting else math.inf
        t_rec = rec_times[k_rec]
        t = min(t_sample, t_ready, t_decide, t_rec)
        plant.advance_to(t)
        now = t + _TOL
        if t_sample <= now:
            converting.append(sen.read(k_sample, plant.outputs()["T_probe"]))
            k_sample += 1
        while converting and converting[0].t_ready <= now:
            newest = converting.popleft()
            inbox.append(newest)
            readings.append(newest)
        if t_decide <= now and t_decide < t_end - _TOL:
            decide(k_decide, t_decide)
            k_decide += 1
        if t_decide <= now:
            t_decide = (
                origin + k_decide * act.period_s
                if decide_on == "period"
                else sen.ready_time(k_decide)
            )
            if t_decide <= now:  # reached t_end: no more decisions
                t_decide = math.inf
        if t_rec <= now:
            rec_X[k_rec] = plant.x
            rec_out.append(plant.outputs())
            rec_u_applied[k_rec] = plant.delay.value_at(now)
            rec_T_room[k_rec] = plant.env_now().T_room
            k_rec += 1
    names = ("t_sample", "t_ready", "T_C")
    return LoopOutput(
        states=rec_X,
        outputs={name: np.array([o[name] for o in rec_out]) for name in rec_out[0]},
        u_applied_W=rec_u_applied,
        T_room=rec_T_room,
        decisions={n: np.array([d[n] for d in decisions]) for n in (decisions or [{}])[0]},
        readings={n: np.array([getattr(r, n) for r in readings]) for n in names},
        power_t=np.array([q[0] for q in power]),
        power_W=np.array([q[1] for q in power]),
    )


def _build_result(run: RunSetup, out: LoopOutput, phases: tuple[Phase, ...]) -> SimResult:
    """The result from what an engine recorded. ``meta`` is still empty."""
    t = run.rec_times
    signals = dict(out.outputs)
    for j, name in enumerate(run.model.state_names):
        signals.setdefault(name, out.states[:, j].copy())
    signals["setpoint"] = run.target.values(t)
    signals["measured"] = _held(t, out.readings["t_ready"], out.readings["T_C"])
    for name, values in out.decisions.items():
        if name not in ("t", "setpoint", "measured"):
            before = run.duty_before if name in ("duty", "duty_raw") else math.nan
            signals[name] = _held(t, out.decisions["t"], values, before)
    signals["u_cmd_W"] = _held(t, out.power_t, out.power_W)
    signals["u_applied_W"] = out.u_applied_W
    signals["T_room"] = out.T_room
    return SimResult(t, signals, out.decisions, out.readings, run.target, phases)


def _constant(value: Any) -> PieceTable:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"setpoint must be a Setpoint or a number, got {value!r}")
    return PieceTable([Piece(0.0, float(value))])


def _held(t: np.ndarray, times: np.ndarray, values: np.ndarray, before: float = math.nan):
    """``values`` held from ``times``, sampled at ``t``. ``before`` applies until the first."""
    idx = np.searchsorted(times, t + _TOL, side="right") - 1
    return np.concatenate([[before], values])[idx + 1]


__all__ = [
    "ENGINES",
    "DecideOn",
    "Engine",
    "LoopOutput",
    "RunSetup",
    "SimResult",
    "SimulationCancelled",
    "run_closed_loop",
]
