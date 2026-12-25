"""A :class:`Scenario` describes one closed-loop run completely, and saves as TOML.

    scn = load_scenario("configs/scenarios/heat_to_50.toml")
    result = simulate(scn.with_value("controller.params.Kp", 0.04))

File layout (only ``controller`` and ``setpoint`` have no defaults)::

    [model]
    name = "empirical_sopdt"
    param_set = "session5_2026-12-21"   # optional; default: the model's default set
    [model.params]                      # optional changes on top of the set
    theta_s = 12

    [controller]
    name = "firmware_pid"
    param_set = ""                      # optional
    file = ""                           # your own .py file, relative to this TOML file
    [controller.params]
    Kp = 0.05

    [setpoint]                          # kind, then that profile's own numbers
    kind = "ramp"
    from_C = 50
    to_C = 46
    rate_C_per_h = 0.5

    [room]                              # optional: a room temperature that changes
    kind = "day_night"                  # then initial.T_room must be left out
    mean_C = 20.6

    [actuator]                          # name, then its numbers (same for sensor and solver)
    name = "averaged"
    period_s = 2.0

    [initial]
    mode = "steady"
    T_room = 20.6
    T_probe = 50

    [sim]
    t_end_s = 36000                     # optional if the setpoint has an end

Scenarios are never changed in place. :meth:`Scenario.with_value` returns a changed copy.
"""

from __future__ import annotations

import copy
import dataclasses
import math
import os
import re
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tomli_w

from bathsim.core.closedloop import ENGINES, SimResult, run_closed_loop
from bathsim.core.issues import Issue, ValidationError, errors, prefixed
from bathsim.core.model import InitialConditions, resolve_initial
from bathsim.core.params import ParamsBase
from bathsim.core.paramsets import default_param_set, list_param_sets, load_param_set
from bathsim.core.registry import (
    ACTUATORS,
    CONTROLLERS,
    MODELS,
    ROOMS,
    SENSORS,
    SETPOINTS,
    SOLVERS,
    Registry,
    UnknownNameError,
)

#: Sections made of a name and the block's own numbers: section -> (key for the name, default).
_BLOCKS = {
    "setpoint": ("kind", None),
    "room": ("kind", None),
    "sensor": ("name", "ds18b20"),
    "actuator": ("name", "averaged"),
    "solver": ("name", "rk4"),
}
#: Blocks that may be left out completely.
_OPTIONAL = {"room"}
#: Profiles build themselves from their table, because some hold lists or read files.
_PROFILES: dict[str, Registry] = {"setpoint": SETPOINTS, "room": ROOMS}
_REGISTRIES: dict[str, Registry] = {
    "sensor": SENSORS,
    "actuator": ACTUATORS,
    "solver": SOLVERS,
}


@dataclass(frozen=True)
class ModelSpec:
    """Which model, which parameter set, and any changes on top of it."""

    name: str = "empirical_sopdt"
    param_set: str = ""
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ControllerSpec:
    """Which controller, optionally from your own file, with its parameters."""

    name: str
    param_set: str = ""
    file: str = ""
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BlockSpec:
    """A setpoint, room, sensor, actuator or solver: its name and any changed parameters."""

    name: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class InitialSpec:
    """Initial conditions; see :class:`~bathsim.core.model.InitialConditions`.

    ``T_room`` is the room temperature for the whole run (default 20 °C), unless the scenario
    has a ``[room]`` section. That section then gives it, and ``T_room`` must be left out.
    """

    mode: str = "rest"
    T_room: float | None = None
    T_probe: float | None = None
    states: dict[str, float] | None = None
    u_before_start_W: float | None = None


@dataclass(frozen=True)
class SimSpec:
    """Run length, recording, decision timing, random seed and engine.

    Without ``t_end_s``, the run lasts until the setpoint's own end.
    """

    t_end_s: float | None = None
    record_dt_s: float = 1.0
    decide_on: str = "period"
    seed: int = 0
    engine: str = "auto"


@dataclass(frozen=True)
class Scenario:
    """Everything needed to repeat one closed-loop run."""

    controller: ControllerSpec
    setpoint: BlockSpec
    sim: SimSpec = field(default_factory=SimSpec)
    room: BlockSpec | None = None
    model: ModelSpec = field(default_factory=ModelSpec)
    sensor: BlockSpec = field(default_factory=lambda: BlockSpec("ds18b20"))
    actuator: BlockSpec = field(default_factory=lambda: BlockSpec("averaged"))
    solver: BlockSpec = field(default_factory=lambda: BlockSpec("rk4"))
    initial: InitialSpec = field(default_factory=InitialSpec)
    #: Folder that the scenario's file names are relative to. Set by :func:`load_scenario`.
    base_dir: Path | None = field(default=None, compare=False)

    def to_dict(self) -> dict[str, Any]:
        """Nested plain dict with the same layout as the TOML file."""
        out: dict[str, Any] = {}
        for section in ("model", "controller", *_BLOCKS, "initial", "sim"):
            spec = getattr(self, section)
            if spec is None:
                continue
            if section in _BLOCKS:
                out[section] = {_BLOCKS[section][0]: spec.name, **spec.params}
            else:
                out[section] = {
                    f.name: v
                    for f in dataclasses.fields(spec)
                    if (v := getattr(spec, f.name)) not in (None, "", {})
                }
        return copy.deepcopy(out)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], base_dir: Path | None = None) -> Scenario:
        """Build from the layout of :meth:`to_dict`. Checks the layout, not the values."""
        data = copy.deepcopy(dict(data))
        issues: list[Issue] = []
        specs: dict[str, Any] = {}
        plain = {
            "model": ModelSpec,
            "controller": ControllerSpec,
            "initial": InitialSpec,
            "sim": SimSpec,
        }
        for section in data:
            if section not in plain and section not in _BLOCKS:
                issues.append(Issue("error", section, "unknown section"))
            elif not isinstance(data[section], Mapping):
                issues.append(Issue("error", section, f"must be a table, like [{section}]"))
        if issues:
            raise ValidationError(issues, "scenario")
        for section, (key, default) in _BLOCKS.items():
            if section in _OPTIONAL and section not in data:
                continue
            table = dict(data.get(section, {}))
            name = table.pop(key, default)
            if name is None:
                issues.append(Issue("error", f"{section}.{key}", "required"))
            else:
                specs[section] = BlockSpec(name, table)
        for section, spec_cls in plain.items():
            table = data.get(section, {})
            fields = {f.name: f for f in dataclasses.fields(spec_cls)}
            for k in table:
                if k not in fields:
                    hint = (
                        f"; put parameters under [{section}.params]" if "params" in fields else ""
                    )
                    issues.append(Issue("error", f"{section}.{k}", f"unknown setting{hint}"))
            for k in ("params", "states"):
                if table.get(k) is not None and not isinstance(table[k], Mapping):
                    issues.append(Issue("error", f"{section}.{k}", "must be a table"))
            for k, f in fields.items():
                no_default = (
                    f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
                )
                if no_default and k not in table:
                    issues.append(Issue("error", f"{section}.{k}", "required"))
            if not issues:
                specs[section] = spec_cls(**table)
        if issues:
            raise ValidationError(issues, "scenario")
        return cls(**specs, base_dir=base_dir)

    def with_value(self, path: str, value: Any) -> Scenario:
        """A copy with one value changed.

        ``path`` is dotted, following the TOML layout: ``"controller.params.Kp"``,
        ``"actuator.period_s"``, ``"setpoint.segments[1].rate_C_per_h"`` (counting from 0),
        ``"sim.t_end_s"``. ``None`` removes a value, so that its default applies again. A bare
        section name, such as ``"setpoint"``, replaces (or removes) the whole section.
        """
        data = self.to_dict()
        _set_path(data, path, copy.deepcopy(value))
        return Scenario.from_dict(data, self.base_dir)

    def controller_path(self) -> Path | None:
        """Full path of ``controller.file``, or None if it isn't set."""
        if not self.controller.file:
            return None
        return (self.base_dir or Path.cwd()) / self.controller.file


def _set_path(data: dict[str, Any], path: str, value: Any) -> None:
    """Set (or with None, remove) the value at a path like ``setpoint.segments[1].to_C``."""

    def fail(message: str):
        raise ValidationError([Issue("error", path, message)], "scenario")

    keys: list[str | int] = []
    for part in path.split("."):
        match = re.fullmatch(r"([^\[\]]+)((?:\[\d+\])*)", part)
        if match is None:
            fail("expected a path like section.setting or section.list[0].setting")
        keys += [match[1], *(int(n) for n in re.findall(r"\d+", match[2]))]
    if len(keys) == 1 and value is not None and not isinstance(value, Mapping):
        fail("expected section.setting")
    here: Any = data
    name = ""
    for i, key in enumerate(keys):
        if isinstance(key, int):
            if not isinstance(here, list):
                fail(f"{name} is not a list")
            if key >= len(here):
                fail(f"{name} has {len(here)} entries, counting from 0")
        elif not isinstance(here, dict):
            fail(f"{name} is not a table")
        name += f"[{key}]" if isinstance(key, int) else f"{'.' if name else ''}{key}"
        if i < len(keys) - 1:
            here = here[key] if isinstance(key, int) else here.setdefault(key, {})
        elif value is not None:
            here[key] = value
        elif isinstance(key, int):
            del here[key]
        else:
            here.pop(key, None)


# ------------------------------------------------------------------------------------------
# Files
# ------------------------------------------------------------------------------------------


def load_scenario(path: str | Path) -> Scenario:
    """Read a scenario TOML file. Use :func:`validate` to check its values."""
    path = Path(path)
    with path.open("rb") as fh:
        try:
            data = tomllib.load(fh)
        except tomllib.TOMLDecodeError as exc:
            raise ValidationError(
                [Issue("error", "", f"not valid TOML: {exc}")], str(path)
            ) from None
    try:
        return Scenario.from_dict(data, path.resolve().parent)
    except ValidationError as exc:
        raise ValidationError(exc.issues, str(path)) from None


def path_from(file: str | Path, folder: Path | None) -> str:
    """``file`` as a scenario in ``folder`` (default: the current one) should write it."""
    source = Path(file).resolve()
    try:
        return Path(os.path.relpath(source, (folder or Path.cwd()).resolve())).as_posix()
    except ValueError:  # another drive on Windows
        return str(source)


def block_key(section: str) -> str:
    """The setting that names a section's block: ``"kind"`` or ``"name"``."""
    if section not in _BLOCKS:
        raise ValidationError([Issue("error", section, "not a section with a block")], "scenario")
    return _BLOCKS[section][0]


def save_scenario(scenario: Scenario, path: str | Path) -> Path:
    """Write a scenario as TOML. File names in it are adjusted to stay valid from there."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = scenario.to_dict()
    for section in ("controller", "setpoint", "room"):
        file = data.get(section, {}).get("file")
        if not isinstance(file, str) or Path(file).is_absolute():
            continue
        source = (scenario.base_dir or Path.cwd()) / file
        data[section]["file"] = path_from(source, path.parent)
    with path.open("wb") as fh:
        tomli_w.dump(data, fh)
    return path


# ------------------------------------------------------------------------------------------
# Validation and running
# ------------------------------------------------------------------------------------------


def validate(scenario: Scenario) -> list[Issue]:
    """Every problem in the scenario, found without running it. Empty means it's good to go."""
    return _resolve(scenario)[1]


def simulate(
    scenario: Scenario,
    *,
    progress: Callable[[float], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> SimResult:
    """Run a scenario. The same scenario always gives the same numbers.

    Args:
        scenario: What to run.
        progress: Called now and then with the finished fraction, from 0 to 1.
        cancel: Asked now and then whether to stop, for example ``threading.Event().is_set``.

    Raises:
        ValidationError: Listing every problem, if :func:`validate` finds errors.
        SimulationCancelled: If ``cancel`` returned True.
    """
    return prepare(scenario)(progress=progress, cancel=cancel)


@dataclass(frozen=True)
class PreparedRun:
    """A checked scenario with its files loaded, ready to run. Call it to simulate."""

    scenario: Scenario
    arguments: dict[str, Any]
    #: Text of the scenario's own controller file, or None if it has none.
    controller_source: str | None = None

    def __call__(
        self,
        progress: Callable[[float], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> SimResult:
        result = run_closed_loop(**self.arguments, progress=progress, cancel=cancel)
        result.meta["model"] = self.scenario.model.name
        result.meta["controller_source"] = self.controller_source
        result.scenario = self.scenario
        return result


def prepare(scenario: Scenario) -> PreparedRun:
    """Do everything :func:`simulate` does before the simulation itself.

    Files are read here, so the run can then go to another thread.

    Raises:
        ValidationError: Listing every problem, if :func:`validate` finds errors.
    """
    from bathsim.controllers.loader import loaded_source

    kwargs, issues = _resolve(scenario)
    if errors(issues):
        raise ValidationError(errors(issues), "scenario")
    path = scenario.controller_path()
    return PreparedRun(scenario, kwargs, None if path is None else loaded_source(path))


def _resolve(scn: Scenario) -> tuple[dict[str, Any], list[Issue]]:
    """Arguments for ``run_closed_loop``, plus every issue found while building them."""
    _load_builtins()
    issues: list[Issue] = []
    kwargs: dict[str, Any] = {}

    model_cls = _lookup(MODELS, scn.model.name, "model.name", issues)
    if model_cls is not None:
        kwargs["model"] = model_cls()
        kwargs["params"] = _params(scn.model, model_cls.Params, "model", issues)

    controller_cls = _controller_class(scn, issues)
    if controller_cls is not None:
        p = _params(scn.controller, controller_cls.Params, "controller", issues)
        kwargs["controller"] = controller_cls(p) if p is not None else None

    for section, registry in _REGISTRIES.items():
        spec: BlockSpec = getattr(scn, section)
        cls = _lookup(registry, spec.name, f"{section}.{_BLOCKS[section][0]}", issues)
        if cls is None:
            continue
        params_cls = cls.Options if section == "solver" else cls.Params
        p = _apply(params_cls(), spec.params, section, issues)
        kwargs[section] = cls(p) if p is not None else None

    profiles: dict[str, Any] = {}
    for section, registry in _PROFILES.items():
        spec = getattr(scn, section)
        cls = None if spec is None else _lookup(registry, spec.name, f"{section}.kind", issues)
        if cls is not None:
            profiles[section], found = cls.from_spec(spec.params, scn.base_dir)
            issues.extend(prefixed(found, section))
    setpoint, room = profiles.get("setpoint"), profiles.get("room")
    kwargs["setpoint"] = setpoint

    t_end = scn.sim.t_end_s
    if t_end is None and setpoint is not None:
        t_end = setpoint.end_s
        if t_end is None:
            message = f"required, because a {scn.setpoint.name!r} setpoint has no end of its own"
            issues.append(Issue("error", "sim.t_end_s", message))
    _check_sim(scn.sim, t_end, kwargs.get("sensor"), issues)
    kwargs.update(
        t_end=t_end,
        record_dt=scn.sim.record_dt_s,
        decide_on=scn.sim.decide_on,
        seed=scn.sim.seed,
        engine=scn.sim.engine,
    )
    if room is not None and not errors(issues):
        kwargs["env"] = room.signal(t_end)
    init = _initial(scn, room, issues)
    kwargs["init"] = init
    if init is not None and kwargs.get("params") is not None:
        try:
            resolve_initial(kwargs["model"], kwargs["params"], init)
        except ValueError as exc:
            issues.append(Issue("error", "initial", str(exc)))
    if scn.sim.engine == "cpp" and not errors(issues):
        from bathsim import cpp_engine

        blocks = (kwargs[k] for k in ("model", "solver", "sensor", "actuator"))
        reason = cpp_engine.why_not(*blocks)
        if reason is not None:
            message = f'{reason}. Use "auto" or "python" to run it anyway'
            issues.append(Issue("error", "sim.engine", message))
    return kwargs, issues


def _load_builtins() -> None:
    import bathsim.actuators  # noqa: F401
    import bathsim.controllers  # noqa: F401
    import bathsim.models  # noqa: F401
    import bathsim.profiles  # noqa: F401
    import bathsim.sensors  # noqa: F401
    import bathsim.solvers  # noqa: F401


def _lookup(registry: Registry, name: Any, path: str, issues: list[Issue]):
    try:
        return registry.get(name)
    except (UnknownNameError, TypeError) as exc:
        issues.append(Issue("error", path, str(exc)))
        return None


def _controller_class(scn: Scenario, issues: list[Issue]):
    from bathsim.controllers.loader import ControllerFileError, load_controller_file

    path = scn.controller_path()
    if path is None:
        return _lookup(CONTROLLERS, scn.controller.name, "controller.name", issues)
    try:
        found = load_controller_file(path)
    except ControllerFileError as exc:
        issues.append(Issue("error", "controller.file", str(exc)))
        return None
    if scn.controller.name not in found:
        have = ", ".join(sorted(found))
        issues.append(
            Issue("error", "controller.name", f"{path.name} has no such controller. It has: {have}")
        )
        return None
    return found[scn.controller.name]


def _params(
    spec: ModelSpec | ControllerSpec, params_cls: type[ParamsBase], kind: str, issues: list[Issue]
) -> ParamsBase | None:
    """The parameter set (or the defaults) with the scenario's changes applied."""
    base = _base_params(spec, params_cls, kind, issues)
    return None if base is None else _apply(base, spec.params, f"{kind}.params", issues)


def _base_params(
    spec: ModelSpec | ControllerSpec, params_cls: type[ParamsBase], kind: str, issues: list[Issue]
) -> ParamsBase | None:
    """The parameter set (or the defaults), before the scenario's changes."""
    if spec.param_set:
        paths = {p.stem.split("__", 1)[1]: p for p in reversed(list_param_sets(spec.name))}
        if spec.param_set not in paths:
            have = ", ".join(sorted(paths)) or "(none)"
            message = f"no set {spec.param_set!r} for {spec.name}. Available: {have}"
            issues.append(Issue("error", f"{kind}.param_set", message))
            return None
        try:
            return load_param_set(paths[spec.param_set], params_cls).params
        except ValidationError as exc:
            issues.extend(prefixed(exc.issues, f"{kind}.param_set"))
            return None
    if kind == "model":
        return default_param_set(spec.name).params
    return params_cls()


def _apply(
    base: ParamsBase, changes: Mapping[str, Any], path: str, issues: list[Issue]
) -> ParamsBase | None:
    """``base`` with ``changes``, or None after recording every problem with them."""
    good, found = base.with_changes(changes, path)
    issues.extend(found)
    return None if errors(found) else good


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _check_sim(sim: SimSpec, t_end: Any, sensor: Any, issues: list[Issue]) -> None:
    for name, value in (("t_end_s", t_end), ("record_dt_s", sim.record_dt_s)):
        if name == "t_end_s" and value is None:
            continue  # already reported, or the setpoint that would give it is broken
        if not _is_number(value) or value <= 0:
            issues.append(Issue("error", f"sim.{name}", f"must be a number > 0, got {value!r}"))
        elif name == "t_end_s" and sensor is not None and value <= sensor.ready_time(0):
            message = f"must be later than the first reading, at {sensor.ready_time(0):g} s"
            issues.append(Issue("error", "sim.t_end_s", message))
    if sim.decide_on not in ("period", "reading"):
        message = f"must be 'period' or 'reading', got {sim.decide_on!r}"
        issues.append(Issue("error", "sim.decide_on", message))
    if sim.engine not in ENGINES:
        message = f"must be one of {', '.join(map(repr, ENGINES))}, got {sim.engine!r}"
        issues.append(Issue("error", "sim.engine", message))
    if isinstance(sim.seed, bool) or not isinstance(sim.seed, int) or sim.seed < 0:
        issues.append(Issue("error", "sim.seed", f"must be a whole number >= 0, got {sim.seed!r}"))


def _initial(scn: Scenario, room: Any, issues: list[Issue]) -> InitialConditions | None:
    spec = scn.initial
    if scn.room is not None and spec.T_room is not None:
        message = "leave this out: the [room] section already gives the room temperature"
        issues.append(Issue("error", "initial.T_room", message))
        return None
    T_room = spec.T_room if spec.T_room is not None else 20.0
    if room is not None:
        T_room = room.start_C
    numbers = {"T_room": T_room, "T_probe": spec.T_probe}
    numbers["u_before_start_W"] = spec.u_before_start_W
    numbers.update({f"states.{k}": v for k, v in (spec.states or {}).items()})
    bad = [k for k, v in numbers.items() if v is not None and not _is_number(v)]
    issues.extend(Issue("error", f"initial.{k}", "must be a number") for k in bad)
    if bad:
        return None
    try:
        return InitialConditions(
            **{f.name: getattr(spec, f.name) for f in dataclasses.fields(spec)} | {"T_room": T_room}
        )
    except ValueError as exc:
        issues.append(Issue("error", "initial", str(exc)))
        return None


__all__ = [
    "BlockSpec",
    "ControllerSpec",
    "InitialSpec",
    "ModelSpec",
    "Scenario",
    "SimSpec",
    "load_scenario",
    "save_scenario",
    "simulate",
    "validate",
]
