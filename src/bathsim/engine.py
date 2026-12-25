"""The C++ engine, seen from Python. No other module talks to ``bathsim_engine``.

Importing this module asks the engine what it has, and puts its models, solvers, sensors and
actuators in the registries. Their parameters, limits and descriptions all come from the C++ code,
so a new block shows up here by itself.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Any, ClassVar

import numpy as np

from bathsim.core.issues import Issue
from bathsim.core.model import Env
from bathsim.core.params import ParamsBase, option, param
from bathsim.core.registry import ACTUATORS, MODELS, SENSORS, SOLVERS, Registry
from bathsim.core.setpoint import PieceTable
from bathsim.core.signals import PiecewiseConstant

#: The ``bathsim_engine.VERSION`` this file was written for.
VERSION = 7

try:
    import bathsim_engine as _cpp
except ImportError as exc:
    raise ImportError(f"the C++ engine is missing or doesn't load ({exc}). Run: uv sync") from exc
if _cpp.VERSION != VERSION:
    raise ImportError("the installed C++ engine doesn't match this code. Run: uv sync")

#: Folder with ``bathsim/controller.hpp``, for compiling controllers.
INCLUDE_DIR = _cpp.INCLUDE_DIR
#: Folder with the compiled built-in controllers.
CONTROLLER_DIR = _cpp.CONTROLLER_DIR
#: Folder with their ``.cpp`` files.
CONTROLLER_SOURCE_DIR = _cpp.CONTROLLER_SOURCE_DIR
#: How the file name of a compiled controller ends.
LIBRARY_SUFFIX = _cpp.LIBRARY_SUFFIX
#: An opened controller library, and a controller made from one.
ControllerLibrary = _cpp.ControllerLibrary
CompiledController = _cpp.CompiledController


# ------------------------------------------------------------------------------------------
# Blocks
# ------------------------------------------------------------------------------------------


class Block:
    """One of the engine's parts with its parameters, checked.

    There is a subclass for every block the engine has, for example
    ``MODELS.get("theoretical_4node")``.
    """

    name: ClassVar[str]
    Params: ClassVar[type[ParamsBase]]

    def __init__(self, params: ParamsBase | None = None, **overrides: Any) -> None:
        base = params if params is not None else self.Params()
        self.p = base.replace(**overrides) if overrides else base.checked()

    def describe(self) -> str:
        """For example ``"rk4(max_step_s=1.0)"``."""
        return f"{self.name}({', '.join(f'{k}={v}' for k, v in self.p.to_dict().items())})"


class Solver(Block):
    """How the model is advanced in time."""


class Actuator(Block):
    """The heater: turns a duty into watts over time."""


class Sensor(Block):
    """The temperature sensor."""

    @property
    def first_reading_s(self) -> float:
        """When the first reading is ready. The controller decides for the first time then."""
        return _cpp.first_reading_s(self.name, numbers(self.p))


class Model(Block):
    """A model of the bath, and what can be asked about it without a run.

    States are lists in the order of ``state_names``.
    """

    state_names: ClassVar[tuple[str, ...]]
    output_names: ClassVar[tuple[str, ...]]

    @cached_property
    def _model(self) -> Any:
        return _cpp.Model(self.name, numbers(self.p))

    @property
    def input_delay_s(self) -> float:
        """Dead time between the heater and the model."""
        return self._model.input_delay_s

    def rest(self, T_room: float) -> np.ndarray:
        """The state after a long time with the heater off."""
        return np.array(self._model.rest(T_room))

    def steady_state(self, T_probe: float, T_room: float) -> tuple[np.ndarray, float]:
        """The state that stays at ``T_probe``, and the heater watts that hold it."""
        x, u_W = self._model.steady_state(T_probe, T_room)
        return np.array(x), u_W

    def hold_power(self, T_probe: float, T_room: float) -> float:
        """Heater watts that hold ``T_probe``, with the stirrer on."""
        return self.steady_state(T_probe, T_room)[1]

    def derivatives(self, x: Sequence[float], u_W: float, env: Env) -> np.ndarray:
        """How fast each state changes, per second."""
        return np.array(self._model.derivatives(list(x), u_W, env.T_room, env.stirrer_on))

    def outputs(self, x: Sequence[float], T_room: float) -> dict[str, float]:
        """The recorded values for a state."""
        return dict(zip(self.output_names, self._model.outputs(list(x), T_room), strict=True))

    def linearize(self, x: Sequence[float], T_room: float) -> tuple[np.ndarray, ...]:
        """``(A, B, C, D)`` for small changes around a state.

        ``dx/dt = A·x + B·v`` and ``T_probe = C·x + D·v``, with ``v`` the heater power and the
        room temperature. Dead time is not included.
        """
        return self._model.linearize(list(x), T_room)


def params_class(title: str, specs: Sequence[Mapping[str, Any]], **body: Any) -> type[ParamsBase]:
    """A ``Params`` class from a list of parameters as the engine describes them."""
    fields = []
    for spec in specs:
        spec = dict(spec)
        name = spec.pop("name")
        if "choices" in spec:
            default = spec["choices"][0]
            fields.append((name, str, option(default, **spec)))
            continue
        default = spec.pop("default")
        if not spec["min"] <= default <= spec["max"]:
            raise ValueError(f"the default of {name} is outside its own range")
        fields.append((name, float, param(default, **spec)))
    return dataclasses.make_dataclass(
        f"{title}Params", fields, bases=(ParamsBase,), frozen=True, namespace=body
    )


def title(name: str) -> str:
    """``"slow_pwm"`` as a class name: ``"SlowPwm"``."""
    return "".join(part.capitalize() for part in name.split("_"))


def numbers(p: ParamsBase) -> dict[str, float]:
    """The parameters as numbers. A choice becomes its position in the list of choices."""
    return {
        i.name: float(i.meta.choices.index(i.value) if i.kind == "option" else i.value)
        for i in p.describe()
    }


def _register(registry: Registry, base: type[Block], blocks: Sequence[Mapping[str, Any]]) -> None:
    for block in blocks:
        info = dict(block)
        name, text, specs = info.pop("name"), info.pop("description"), info.pop("params")
        body: dict[str, Any] = {"name": name, "__doc__": text}
        rules: dict[str, Any] = {}
        if base is Model:
            for names in ("state_names", "output_names"):
                body[names] = tuple(info.pop(names))
        if base is Sensor:
            rules["extra_validate"] = _sensor_rules(name)
        body["Params"] = params_class(title(name), specs, **rules)
        registry.register(name, type(title(name), (base,), body), description=text, **info)


def _sensor_rules(name: str) -> Callable[[ParamsBase], list[Issue]]:
    def extra_validate(p: ParamsBase) -> list[Issue]:
        return [Issue("error", *problem) for problem in _cpp.check_sensor(name, numbers(p))]

    return extra_validate


_catalog = _cpp.catalog()
_register(MODELS, Model, _catalog["models"])
_register(SOLVERS, Solver, _catalog["solvers"])
_register(SENSORS, Sensor, _catalog["sensors"])
_register(ACTUATORS, Actuator, _catalog["heaters"])


# ------------------------------------------------------------------------------------------
# Runs
# ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PlantSetup:
    """What every kind of run needs."""

    model: Model
    solver: Solver
    env: PiecewiseConstant
    x0: np.ndarray
    u_before_W: float
    record_times: np.ndarray


@dataclass
class PlantRecord:
    """States and outputs, with one entry per recording time."""

    states: dict[str, np.ndarray]
    outputs: dict[str, np.ndarray]
    u_applied_W: np.ndarray
    T_room: np.ndarray


@dataclass
class LoopRecord(PlantRecord):
    """Adds arrays with one entry per decision, reading, and change of heater power."""

    decisions: dict[str, np.ndarray]
    readings: dict[str, np.ndarray]
    power_t: np.ndarray
    power_W: np.ndarray


def open_loop(setup: PlantSetup, power: PiecewiseConstant) -> PlantRecord:
    """A run with known heater power."""
    x = _cpp.OpenLoopInput()
    _set_plant(x, setup)
    later = [(t, w) for t, w in zip(power.times.tolist(), power.values, strict=True) if t > 0]
    changes = [(0.0, power.value_at(0.0)), *later]
    x.set_power(times=[t for t, _ in changes], watts=[float(w) for _, w in changes])
    return PlantRecord(**_plant_record(setup.model, _cpp.run_open_loop(x)))


def closed_loop(
    setup: PlantSetup,
    *,
    sensor: Sensor,
    actuator: Actuator,
    library: Any,
    params: ParamsBase,
    target: PieceTable,
    duty_before: float,
    decide_on: str,
    t_end: float,
    seed: int,
    check: Callable[[float], None],
) -> LoopRecord:
    """A run with a controller from ``library``.

    ``check`` is called now and then with the simulated time. It stops the run by raising.
    """
    x = _cpp.RunInput()
    _set_plant(x, setup)
    noisy = getattr(sensor.p, "noise_std_C", 0.0) > 0
    n_samples = math.floor(t_end / sensor.p.sample_period_s) + 2
    noise = np.random.default_rng(seed).standard_normal(n_samples if noisy else 0)
    x.set_sensor(name=sensor.name, params=numbers(sensor.p), noise=noise)
    x.set_heater(name=actuator.name, params=numbers(actuator.p), duty_before=duty_before)
    x.set_target(pieces=[(p.t_start_s, p.T_start_C, p.rate_C_per_h) for p in target.pieces])
    x.set_timing(decide_every_reading=decide_on == "reading", t_end_s=t_end)
    raw = _cpp.run_closed_loop(x, library, list(numbers(params).values()), check)
    power_t, power_W = _columns(raw["power"])
    names = ["t", "setpoint", "measured", "duty", "duty_raw", *library.telemetry_names]
    return LoopRecord(
        **_plant_record(setup.model, raw),
        decisions=dict(zip(names, _columns(raw["decisions"]), strict=True)),
        readings=dict(zip(("t_sample", "t_ready", "T_C"), _columns(raw["readings"]), strict=True)),
        power_t=power_t,
        power_W=power_W,
    )


def _set_plant(x: Any, s: PlantSetup) -> None:
    x.set_model(
        name=s.model.name, params=numbers(s.model.p), x0=s.x0.tolist(), u_before_W=s.u_before_W
    )
    x.set_solver(name=s.solver.name, params=numbers(s.solver.p))
    x.set_env(
        before=_env(s.env.before),
        times=s.env.times.tolist(),
        values=[_env(e) for e in s.env.values],
    )
    x.set_record_times(s.record_times.tolist())


def _env(e: Env) -> tuple[float, bool]:
    return float(e.T_room), bool(e.stirrer_on)


def _plant_record(model: Model, raw: Mapping[str, np.ndarray]) -> dict[str, Any]:
    u_applied, T_room = _columns(raw["applied"])
    return {
        "states": dict(zip(model.state_names, _columns(raw["states"]), strict=True)),
        "outputs": dict(zip(model.output_names, _columns(raw["outputs"]), strict=True)),
        "u_applied_W": u_applied,
        "T_room": T_room,
    }


def _columns(table: np.ndarray) -> list[np.ndarray]:
    """Each column as its own array, which keeps later calculations fast."""
    return [table[:, j].copy() for j in range(table.shape[1])]


__all__ = [
    "Actuator",
    "Block",
    "Model",
    "Sensor",
    "Solver",
    "closed_loop",
    "open_loop",
]
