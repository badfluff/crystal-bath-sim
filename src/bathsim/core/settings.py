"""Every adjustable value of a scenario, described well enough to build a form from.

A front end calls :func:`describe_scenario`, shows one control per :class:`Setting`, and sends
edits back with ``scenario.with_value(setting.path, new_value)``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from bathsim.controllers.loader import ControllerFileError, load_controller_file
from bathsim.core.closedloop import ENGINES
from bathsim.core.issues import Issue
from bathsim.core.params import OptionMeta, ParamsBase
from bathsim.core.paramsets import list_param_sets
from bathsim.core.registry import CONTROLLERS, MODELS, Registry
from bathsim.core.scenario import (
    _BLOCKS,
    _PROFILES,
    _REGISTRIES,
    ControllerSpec,
    ModelSpec,
    Scenario,
    SimSpec,
    _base_params,
    _load_builtins,
)
from bathsim.profiles.recipe import SEGMENTS

Kind = Literal["number", "integer", "choice", "text", "list"]


@dataclass(frozen=True)
class Setting:
    """One adjustable value.

    Attributes:
        path: Where it is, as used by :meth:`Scenario.with_value`.
        kind: ``"number"``, ``"integer"``, ``"choice"``, ``"text"`` or ``"list"``.
        value: The value in effect, whether the scenario sets it or a default applies. It may be
            invalid: :func:`~bathsim.core.scenario.validate` says so. None means "not set".
        doc: One-line description.
        unit: Unit for display.
        min: Lowest value for a slider, or None if there is no natural limit.
        max: Highest value for a slider.
        log: Whether a logarithmic slider suits it.
        choices: What a ``"choice"`` may be.
        optional: True if None is allowed (``with_value(path, None)``).
        is_set: True if the scenario gives the value itself, False if it comes from a default or
            a parameter set. A block name or ``sim`` value equal to its default counts as
            not set, because a scenario doesn't record the difference.
    """

    path: str
    kind: Kind
    value: Any
    doc: str
    unit: str = ""
    min: float | None = None
    max: float | None = None
    log: bool = False
    choices: tuple[str, ...] = ()
    optional: bool = False
    is_set: bool = False

    @property
    def section(self) -> str:
        """The part of the path before the first dot, for grouping."""
        return self.path.split(".", 1)[0]


def describe_scenario(scn: Scenario) -> list[Setting]:
    """Every adjustable value, section by section.

    It also works on a scenario with mistakes, so that a form can show them. A part that can't
    be looked up, such as the parameters of an unknown controller, is left out.
    """
    _load_builtins()
    return [
        *_model(scn.model),
        *_controller(scn),
        *_setpoint_or_room(scn, "setpoint"),
        *_setpoint_or_room(scn, "room"),
        *(s for section in _REGISTRIES for s in _block(scn, section)),
        *_initial(scn),
        *_sim(scn),
    ]


def _params(p: ParamsBase, changes: Mapping[str, Any], path: str) -> Iterable[Setting]:
    """Settings of a parameter object, with the scenario's own values on top."""
    for info in p.describe():
        value = changes.get(info.name, info.value)
        where, is_set = f"{path}.{info.name}", info.name in changes
        m = info.meta
        if isinstance(m, OptionMeta):
            yield Setting(where, "choice", value, m.doc, choices=m.choices, is_set=is_set)
        else:
            yield Setting(where, "number", value, m.doc, m.unit, m.min, m.max, m.log, is_set=is_set)


def _named(
    path: str, value: str | None, names: Iterable[str], doc: str, default: str = "", **kw: Any
) -> Setting:
    is_set = value not in (None, default)
    return Setting(path, "choice", value, doc, choices=tuple(names), is_set=is_set, **kw)


def _param_set(section: str, spec: ModelSpec | ControllerSpec) -> Setting:
    names = dict.fromkeys(p.stem.split("__", 1)[1] for p in list_param_sets(spec.name))
    doc = "Saved values to start from (empty = the default)"
    return _named(f"{section}.param_set", spec.param_set, ["", *names], doc)


def _model(spec: ModelSpec) -> Iterable[Setting]:
    yield _named(
        "model.name", spec.name, MODELS.names(), "Which model of the bath", ModelSpec().name
    )
    if spec.name not in MODELS:
        return
    yield _param_set("model", spec)
    yield from _spec_params(spec, MODELS.get(spec.name), "model")


def _controller(scn: Scenario) -> Iterable[Setting]:
    spec = scn.controller
    path = scn.controller_path()
    classes: Mapping[str, Any] = {}
    if path is None:
        names = CONTROLLERS.names()
        classes = {n: CONTROLLERS.get(n) for n in names}
    else:
        try:
            classes = load_controller_file(path)
        except ControllerFileError:
            pass  # validate() reports it
    yield _named("controller.name", spec.name, sorted(classes), "Which controller")
    doc = "Your own .py or .cpp file, relative to the scenario file (empty = built-in controllers)"
    yield Setting("controller.file", "text", spec.file, doc, is_set=bool(spec.file))
    if spec.name in classes:
        yield _param_set("controller", spec)
        yield from _spec_params(spec, classes[spec.name], "controller")


def _spec_params(spec: ModelSpec | ControllerSpec, cls: Any, section: str) -> Iterable[Setting]:
    ignored: list[Issue] = []  # validate() reports these
    base = _base_params(spec, cls.Params, section, ignored)
    return [] if base is None else _params(base, spec.params, f"{section}.params")


def _block(scn: Scenario, section: str) -> Iterable[Setting]:
    registry: Registry = _REGISTRIES[section]
    spec = getattr(scn, section)
    path = f"{section}.{_BLOCKS[section][0]}"
    yield _named(path, spec.name, registry.names(), f"Which {section}", _BLOCKS[section][1])
    if spec.name in registry:
        cls = registry.get(spec.name)
        p = cls.Options() if section == "solver" else cls.Params()
        yield from _params(p, spec.params, section)


def _setpoint_or_room(scn: Scenario, section: str) -> Iterable[Setting]:
    registry = _PROFILES[section]
    spec = getattr(scn, section)
    if section == "room":
        doc = "How the room temperature changes (not set = constant, at initial.T_room)"
    else:
        doc = "Shape of the target temperature"
    name = None if spec is None else spec.name
    yield _named(f"{section}.kind", name, registry.names(), doc, optional=section == "room")
    if spec is None or name not in registry:
        return
    if name == "points":
        yield from _points(spec.params, section)
    elif name == "recipe":
        yield from _segments(spec.params.get("segments"))
    else:
        yield from _params(registry.get(name).Params(), spec.params, section)


def _points(params: Mapping[str, Any], section: str) -> Iterable[Setting]:
    if "file" in params:
        file, column = params["file"], params.get("column", "T_C")
        doc = "CSV file, relative to the scenario file"
        yield Setting(f"{section}.file", "text", file, doc, is_set=True)
        doc = "Column with the temperature"
        yield Setting(f"{section}.column", "text", column, doc, is_set="column" in params)
        return
    for name, unit, doc in (
        ("t_h", "h", "Times. Two equal times make a jump"),
        ("T_C", "°C", "Temperature at each time"),
    ):
        yield Setting(
            f"{section}.{name}", "list", params.get(name), doc, unit, is_set=name in params
        )


def _segments(segments: Any) -> Iterable[Setting]:
    if not isinstance(segments, list | tuple):
        return
    for i, table in enumerate(segments):
        if not isinstance(table, Mapping):
            continue
        path, kind = f"setpoint.segments[{i}]", table.get("kind")
        yield _named(f"{path}.kind", kind, SEGMENTS, "What the target does in this segment")
        if isinstance(kind, str) and kind in SEGMENTS:
            cls = SEGMENTS[kind]
            for s in _params(cls(), table, path):
                # Segment values are required, so a missing one has no value in effect.
                yield s if s.is_set else _without_value(s)


def _without_value(s: Setting) -> Setting:
    return Setting(s.path, s.kind, None, s.doc, s.unit, s.min, s.max, s.log, s.choices)


def _initial(scn: Scenario) -> Iterable[Setting]:
    spec = scn.initial
    doc = "rest = everything at room temperature, steady = already holding a temperature"
    modes = ("rest", "steady", "explicit")
    yield _named("initial.mode", spec.mode, modes, f"{doc}, explicit = every state given", "rest")
    if scn.room is None or spec.T_room is not None:
        T = 20.0 if spec.T_room is None else spec.T_room
        doc, is_set = "Room temperature", spec.T_room is not None
        yield Setting("initial.T_room", "number", T, doc, "°C", -20, 60, is_set=is_set)
    if spec.mode == "steady":
        doc, is_set = "Temperature the bath is holding at the start", spec.T_probe is not None
        yield Setting("initial.T_probe", "number", spec.T_probe, doc, "°C", 0, 100, is_set=is_set)
    if spec.mode == "explicit" and scn.model.name in MODELS:
        states = spec.states or {}
        for name in MODELS.get(scn.model.name).state_names:
            doc = "Starting value of this model state"
            path, value = f"initial.states.{name}", states.get(name)
            yield Setting(path, "number", value, doc, "°C", is_set=name in states)
    doc, u = "Heater power before the start (not set = automatic)", spec.u_before_start_W
    path = "initial.u_before_start_W"
    yield Setting(path, "number", u, doc, "W", 0, 2000, optional=True, is_set=u is not None)


def _sim(scn: Scenario) -> Iterable[Setting]:
    sim, t_end = scn.sim, scn.sim.t_end_s
    if t_end is None and scn.setpoint.name in _PROFILES["setpoint"]:
        cls = _PROFILES["setpoint"].get(scn.setpoint.name)
        setpoint, _ = cls.from_spec(scn.setpoint.params, scn.base_dir)
        t_end = None if setpoint is None else setpoint.end_s
    is_set = sim.t_end_s is not None
    doc = "Length of the run (not set = until the target ends)"
    yield Setting(
        "sim.t_end_s", "number", t_end, doc, "s", 60, 5e6, True, optional=True, is_set=is_set
    )
    doc, dt = "Time between recorded points", sim.record_dt_s
    yield Setting(
        "sim.record_dt_s", "number", dt, doc, "s", 0.1, 600, True, is_set=dt != SimSpec.record_dt_s
    )
    doc = "Pick a duty once per PWM period, or at every reading like the old firmware"
    yield _named("sim.decide_on", sim.decide_on, ("period", "reading"), doc, SimSpec.decide_on)
    doc = "Random seed for the sensor's noise"
    yield Setting("sim.seed", "integer", sim.seed, doc, "", 0, is_set=sim.seed != SimSpec.seed)
    doc = "What does the calculation (auto = C++ if it can, otherwise Python)"
    yield _named("sim.engine", sim.engine, ENGINES, doc, SimSpec.engine)


__all__ = ["Setting", "describe_scenario"]
