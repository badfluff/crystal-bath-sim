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
from bathsim.core.model import Env, InitialConditions, Model, resolve_initial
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


class _Plant:
    """Model, solver, delay line and environment, advanced together."""

    def __init__(self, model: Model, p: ParamsBase, solver: Solver, init, env: PiecewiseConstant):
        self.model, self.p, self.env = model, p, env
        self.stepper = Stepper(model, p, solver)
        self.x, self.u_before = resolve_initial(model, p, init)
        self.delay = DelayLine(model.input_delay_s(p), self.u_before)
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
        progress: Called now and then with the finished fraction, from 0 to 1.
        cancel: Asked now and then whether to stop. If it returns True, the run raises
            :class:`SimulationCancelled`.
    """
    if t_end <= 0 or record_dt <= 0:
        raise ValueError("t_end and record_dt must be positive")
    if decide_on not in ("period", "reading"):
        raise ValueError(f"decide_on must be 'period' or 'reading', got {decide_on!r}")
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

    plant = _Plant(m, p, _resolve_solver(solver), init, env_sig)
    duty_before = min(max(plant.u_before / act.p.P_rated_W, 0.0), 1.0)
    ctl.reset(duty_before)
    sen.reset(seed)

    origin = sen.ready_time(0)  # first decision; PWM periods are counted from here
    if t_end <= origin:
        raise ValueError(f"t_end must be later than the first reading, at {origin:g} s")
    n_rec = math.floor(t_end / record_dt + 1e-9) + 1
    rec_times = [min(k * record_dt, t_end) for k in range(n_rec)]
    if t_end - rec_times[-1] > _TOL:
        rec_times.append(t_end)

    converting: deque[Reading] = deque()  # sampled, not ready yet
    inbox: list[Reading] = []  # ready, not yet seen by a decision
    newest: Reading | None = None
    readings: list[Reading] = []
    decisions: list[dict[str, float]] = []
    power: list[tuple[float, float]] = [(0.0, plant.u_before)]  # commanded watts over time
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

    wall0 = time.perf_counter()
    k_sample = k_decide = k_rec = 0
    t_decide = origin
    n_events = 0
    progress_due = wall0
    while k_rec < len(rec_times):
        if n_events % _CHECK_EVERY == 0:
            if cancel is not None and cancel():
                raise SimulationCancelled(f"cancelled at t = {plant.t:g} s of {t_end:g} s")
            if progress is not None and time.perf_counter() >= progress_due:
                progress(plant.t / t_end)
                progress_due = time.perf_counter() + _PROGRESS_S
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
    if progress is not None:
        progress(1.0)
    wall = time.perf_counter() - wall0

    t_out = np.array(rec_times)
    dec = {name: np.array([d[name] for d in decisions]) for name in (decisions or [{}])[0]}
    rdg = {
        name: np.array([getattr(r, name) for r in readings])
        for name in ("t_sample", "t_ready", "T_C")
    }
    signals = {name: np.array([o[name] for o in rec_out]) for name in rec_out[0]}
    for j, name in enumerate(m.state_names):
        signals.setdefault(name, rec_X[:, j].copy())
    signals["setpoint"] = np.array([target.value(t) for t in rec_times])
    signals["measured"] = _held(t_out, rdg["t_ready"], rdg["T_C"])
    for name, values in dec.items():
        if name not in ("t", "setpoint", "measured"):
            before = duty_before if name in ("duty", "duty_raw") else math.nan
            signals[name] = _held(t_out, dec["t"], values, before)
    signals["u_cmd_W"] = _held(
        t_out, np.array([q[0] for q in power]), np.array([q[1] for q in power])
    )
    signals["u_applied_W"] = rec_u_applied
    signals["T_room"] = rec_T_room
    meta: dict[str, Any] = {
        "model": model_name or type(m).__name__,
        "param_set": pset_label,
        "params": p.to_dict(),
        "solver": plant.stepper.solver.describe() if plant.stepper.solver else None,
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
    return SimResult(t_out, signals, dec, rdg, target, phases, meta)


def _constant(value: Any) -> PieceTable:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"setpoint must be a Setpoint or a number, got {value!r}")
    return PieceTable([Piece(0.0, float(value))])


def _held(t: np.ndarray, times: np.ndarray, values: np.ndarray, before: float = math.nan):
    """``values`` held from ``times``, sampled at ``t``. ``before`` applies until the first."""
    idx = np.searchsorted(times, t + _TOL, side="right") - 1
    return np.concatenate([[before], values])[idx + 1]


__all__ = ["DecideOn", "SimResult", "SimulationCancelled", "run_closed_loop"]
