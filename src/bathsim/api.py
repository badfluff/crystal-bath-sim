"""Public API of the backend.

The GUI, CLI scripts and notebooks use this module and nothing else (roadmap section 5).
Scripts use ``Scenario`` and ``simulate()``. Interactive front ends use ``Session``.

Example::

    from bathsim import api
    api.list_models()
    tr = api.run_open_loop("empirical_sopdt", api.InitialConditions.rest(20.6),
                           api.standard_input(), t_end=7200)
    tr["T_probe"]
"""

from __future__ import annotations

from pathlib import Path
from typing import overload

import bathsim.controllers  # noqa: F401  (registers built-in controllers)
import bathsim.profiles  # noqa: F401  (registers built-in setpoints and rooms)
from bathsim.controllers.loader import controller_files, copy_controller, load_controller_file
from bathsim.controllers.replay import ControllerReplay, replay_controller
from bathsim.core.closedloop import SimResult, SimulationCancelled, run_closed_loop
from bathsim.core.controller import ControlContext, Controller
from bathsim.core.issues import Issue, ValidationError
from bathsim.core.metrics import (
    METRICS,
    Comparison,
    MetricOptions,
    Metrics,
    compare,
    compute_metrics,
    cooling_rate,
    format_score,
    score_label,
    score_phase,
)
from bathsim.core.model import Env, InitialConditions
from bathsim.core.openloop import Trajectory, run_open_loop, standard_input
from bathsim.core.params import ParamInfo, ParamsBase
from bathsim.core.paramsets import (
    ParamSet,
    default_param_set,
    find_param_set,
    load_param_set,
    save_param_set,
)
from bathsim.core.paramsets import list_param_sets as _list_param_set_paths
from bathsim.core.registry import (
    ACTUATORS,
    CONTROLLERS,
    MODELS,
    ROOMS,
    SENSORS,
    SETPOINTS,
    SOLVERS,
    RegistryEntry,
)
from bathsim.core.scenario import (
    PreparedRun,
    Scenario,
    load_scenario,
    save_scenario,
    simulate,
    target_of,
    validate,
)
from bathsim.core.setpoint import Phase
from bathsim.core.settings import Setting, describe_scenario
from bathsim.core.signals import PiecewiseConstant
from bathsim.data.logs import MeasuredRun, load_log
from bathsim.engine import Model
from bathsim.logcheck import LogComparison, clean_log, compare_with_log
from bathsim.modelcheck import check_models, on_model
from bathsim.session import Event, Session


def list_models() -> list[RegistryEntry]:
    """Registered plant models (name, description, metadata such as family)."""
    return MODELS.list()


def list_solvers() -> list[RegistryEntry]:
    """Registered solvers."""
    return SOLVERS.list()


def list_sensors() -> list[RegistryEntry]:
    """Registered sensors."""
    return SENSORS.list()


def list_actuators() -> list[RegistryEntry]:
    """Registered actuators (duty to heater watts)."""
    return ACTUATORS.list()


def list_controllers() -> list[RegistryEntry]:
    """Registered controllers."""
    return CONTROLLERS.list()


def list_setpoints() -> list[RegistryEntry]:
    """Registered setpoint profiles."""
    return SETPOINTS.list()


def list_rooms() -> list[RegistryEntry]:
    """Registered room-temperature profiles."""
    return ROOMS.list()


def list_param_sets(model: str) -> list[Path]:
    """Parameter-set files for a model or controller (built-in first, then ./configs)."""
    return _list_param_set_paths(model)


@overload
def describe(what: ParamsBase) -> list[ParamInfo]: ...
@overload
def describe(what: Scenario) -> list[Setting]: ...
def describe(what):
    """Every adjustable value of a scenario or a Params object, with unit, range and docs.

    For a scenario, each :class:`Setting` has the path that ``with_value`` takes.
    """
    return describe_scenario(what) if isinstance(what, Scenario) else what.describe()


def make_model(name: str, param_set: str = "", **changes: float | str) -> Model:
    """A model to ask questions, for example its steady state or its linearization.

    ``param_set`` is the name of a set (default: the model's own), and ``changes`` go on top.
    """
    ps = find_param_set(name, param_set) if param_set else default_param_set(name)
    return MODELS.get(name)(ps.params, **changes)


__all__ = [
    "METRICS",
    "Comparison",
    "ControlContext",
    "Controller",
    "ControllerReplay",
    "Env",
    "Event",
    "InitialConditions",
    "Issue",
    "LogComparison",
    "MeasuredRun",
    "MetricOptions",
    "Metrics",
    "Model",
    "ParamInfo",
    "ParamSet",
    "Phase",
    "PiecewiseConstant",
    "PreparedRun",
    "Scenario",
    "Session",
    "Setting",
    "SimResult",
    "SimulationCancelled",
    "Trajectory",
    "ValidationError",
    "check_models",
    "clean_log",
    "compare",
    "compare_with_log",
    "compute_metrics",
    "controller_files",
    "cooling_rate",
    "copy_controller",
    "default_param_set",
    "describe",
    "find_param_set",
    "format_score",
    "list_actuators",
    "list_controllers",
    "list_models",
    "list_param_sets",
    "list_rooms",
    "list_sensors",
    "list_setpoints",
    "list_solvers",
    "load_controller_file",
    "load_log",
    "load_param_set",
    "load_scenario",
    "make_model",
    "on_model",
    "replay_controller",
    "run_closed_loop",
    "run_open_loop",
    "save_param_set",
    "save_scenario",
    "score_label",
    "score_phase",
    "simulate",
    "standard_input",
    "target_of",
    "validate",
]
