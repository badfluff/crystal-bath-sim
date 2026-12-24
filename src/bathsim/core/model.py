"""Plant model interfaces.

A *model* answers one question: given the current state and inputs, how does the plant
evolve? It knows nothing about controllers, actuators, sensors or solvers.

Two kinds of model share one base:

* :class:`ContinuousModel` provides ``derivatives(t, x, u_heater_W, env, p)`` and needs a
  solver to advance it (the physics models, FOPDT/SOPDT).
* :class:`DiscreteModel` provides ``step(x, u_heater_W, env, dt, p)`` and advances itself
  at a fixed ``native_dt`` (for example ARX models).

Contracts every model follows (docs/models/model-implementation-guide.md section 1):

* State is a 1-D float64 array ordered by ``state_names``.
* Input is heater power in watts. Duty, PWM and rated power belong to the actuator.
* A pure dead time is declared through :meth:`Model.input_delay_s`; the run loop applies
  it. Models never keep their own delay buffer.
* External conditions arrive in :class:`Env`; a model reads only the names it lists in
  ``env_inputs``.
* ``outputs()`` always contains ``"T_probe"``, the temperature the probe would report
  before quantization and noise.

Optional capabilities (detected with :func:`capabilities`):

* ``linearize(x_op, p) -> (A, B, C, D)``: inputs ordered as ``linear_inputs``, output
  ``T_probe``. Delay is not included.
* ``hold_power(T_probe, T_room, p) -> W``: steady-state heater power holding ``T_probe``.
"""

from __future__ import annotations

import warnings
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, ClassVar, Literal

import numpy as np

from bathsim.core.params import ParamsBase

# ------------------------------------------------------------------------------------------
# Environment
# ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Env:
    """External conditions at one instant.

    Attributes:
        T_room: Room temperature in degrees C.
        stirrer_on: Whether the magnetic stirrer is running.
        signals: Extra measured disturbances by name (for example ``"T_tote_measured"``).
    """

    T_room: float
    stirrer_on: bool = True
    signals: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if not isinstance(self.signals, MappingProxyType):
            object.__setattr__(self, "signals", MappingProxyType(dict(self.signals)))

    def has(self, name: str) -> bool:
        """True if ``name`` is a built-in field or an available signal."""
        return name in ("T_room", "stirrer_on") or name in self.signals

    def get(self, name: str) -> Any:
        """Value of a built-in field or a signal."""
        if name in ("T_room", "stirrer_on"):
            return getattr(self, name)
        return self.signals[name]


# ------------------------------------------------------------------------------------------
# Initial conditions
# ------------------------------------------------------------------------------------------

InitMode = Literal["rest", "steady", "explicit"]


@dataclass(frozen=True)
class InitialConditions:
    """How to start a simulation.

    Modes:
        ``"rest"``: everything at ``T_room``, heater off for a long time.
        ``"steady"``: steady state holding ``T_probe`` with constant heater power
        (needs the model's ``hold_power``).
        ``"explicit"``: ``states`` gives every state by name.

    ``u_before_start_W`` is the heater power assumed before t = 0, which feeds a model's
    input delay. ``None`` means automatic: 0 W for ``rest`` and ``explicit``, the hold
    power for ``steady``.
    """

    mode: InitMode = "rest"
    T_room: float = 20.0
    T_probe: float | None = None
    states: Mapping[str, float] | None = None
    u_before_start_W: float | None = None

    def __post_init__(self) -> None:
        if self.mode not in ("rest", "steady", "explicit"):
            raise ValueError(f"unknown initial-condition mode {self.mode!r}")
        if self.mode == "steady" and self.T_probe is None:
            raise ValueError("mode 'steady' needs T_probe")
        if self.mode == "explicit" and not self.states:
            raise ValueError("mode 'explicit' needs states")

    @classmethod
    def rest(cls, T_room: float, **kw: Any) -> InitialConditions:
        return cls(mode="rest", T_room=T_room, **kw)

    @classmethod
    def steady(cls, T_probe: float, T_room: float, **kw: Any) -> InitialConditions:
        return cls(mode="steady", T_room=T_room, T_probe=T_probe, **kw)

    @classmethod
    def explicit(cls, states: Mapping[str, float], T_room: float, **kw: Any) -> InitialConditions:
        return cls(mode="explicit", T_room=T_room, states=dict(states), **kw)


# ------------------------------------------------------------------------------------------
# Model base classes
# ------------------------------------------------------------------------------------------


class Model(ABC):
    """Common base of continuous and discrete models. Models are stateless objects."""

    #: Parameter dataclass for this model.
    Params: ClassVar[type[ParamsBase]]
    #: Names of the state vector entries, in order.
    state_names: ClassVar[tuple[str, ...]]
    #: Keys always present in ``outputs()``.
    output_names: ClassVar[tuple[str, ...]]
    #: Env fields this model reads.
    env_inputs: ClassVar[tuple[str, ...]] = ("T_room",)
    #: Input order of ``linearize``'s B and D matrices.
    linear_inputs: ClassVar[tuple[str, ...]] = ("u_heater_W", "T_room")

    def input_delay_s(self, p: ParamsBase) -> float:
        """Pure dead time on the heater input, in seconds (applied by the run loop)."""
        return 0.0

    @abstractmethod
    def outputs(self, x: np.ndarray, env: Env, p: ParamsBase) -> dict[str, float]:
        """Named observables. Must include ``"T_probe"``."""

    @abstractmethod
    def initial_state(self, p: ParamsBase, init: InitialConditions) -> np.ndarray:
        """State vector for the given initial conditions."""

    # ---- helpers for subclasses ----------------------------------------------------------
    @classmethod
    def n_states(cls) -> int:
        return len(cls.state_names)

    @classmethod
    def state_index(cls, name: str) -> int:
        return cls.state_names.index(name)

    @classmethod
    def explicit_state(cls, init: InitialConditions) -> np.ndarray:
        """Build the state from ``init.states``; every name required, no extras allowed."""
        states = dict(init.states or {})
        missing = [n for n in cls.state_names if n not in states]
        extra = sorted(set(states) - set(cls.state_names))
        if missing or extra:
            raise ValueError(
                f"{cls.__name__}: explicit initial state needs exactly {list(cls.state_names)}"
                f" (missing {missing}, unknown {extra})"
            )
        return np.array([float(states[n]) for n in cls.state_names], dtype=np.float64)


class ContinuousModel(Model):
    """A model written as ``dx/dt = f(t, x, u, env, p)``."""

    @abstractmethod
    def derivatives(
        self, t: float, x: np.ndarray, u_heater_W: float, env: Env, p: ParamsBase
    ) -> np.ndarray:
        """Time derivative of the state."""


class DiscreteModel(Model):
    """A model written as ``x[k+1] = f(x[k], u[k], env, p)`` at a fixed sample time."""

    #: The only step size this model accepts, in seconds.
    native_dt: ClassVar[float]

    @abstractmethod
    def step(
        self, x: np.ndarray, u_heater_W: float, env: Env, dt: float, p: ParamsBase
    ) -> np.ndarray:
        """Advance one sample. Must raise if ``dt != native_dt``."""


# ------------------------------------------------------------------------------------------
# Capabilities and initial-state resolution
# ------------------------------------------------------------------------------------------

#: Optional methods a model may provide.
OPTIONAL_CAPABILITIES = ("linearize", "hold_power", "numba_derivatives")


def capabilities(model: Model) -> frozenset[str]:
    """Names of the optional capabilities ``model`` implements."""
    return frozenset(c for c in OPTIONAL_CAPABILITIES if callable(getattr(model, c, None)))


def resolve_initial(
    model: Model, p: ParamsBase, init: InitialConditions
) -> tuple[np.ndarray, float]:
    """Return ``(x0, u_before_start_W)`` for ``init``, filling in automatic values."""
    if init.mode == "steady" and "hold_power" not in capabilities(model):
        raise ValueError(f"{type(model).__name__} has no hold_power, so 'steady' init is invalid")
    x0 = np.asarray(model.initial_state(p, init), dtype=np.float64)
    if x0.shape != (model.n_states(),):
        raise ValueError(
            f"{type(model).__name__}.initial_state returned shape {x0.shape}, "
            f"expected ({model.n_states()},)"
        )
    if init.u_before_start_W is not None:
        u_before = float(init.u_before_start_W)
    elif init.mode == "steady":
        u_before = float(model.hold_power(init.T_probe, init.T_room, p))  # type: ignore[attr-defined]
    else:
        u_before = 0.0
        if init.mode == "explicit" and model.input_delay_s(p) > 0:
            warnings.warn(
                "explicit initial state with an input delay: assuming 0 W before t = 0; "
                "set u_before_start_W to override",
                stacklevel=2,
            )
    return x0, u_before
