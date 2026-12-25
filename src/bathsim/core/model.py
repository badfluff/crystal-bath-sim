"""Conditions around the bath, and how a run starts."""

from __future__ import annotations

import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

if TYPE_CHECKING:
    from bathsim.engine import Model


@dataclass(frozen=True)
class Env:
    """External conditions at one instant.

    Attributes:
        T_room: Room temperature in degrees C.
        stirrer_on: Whether the magnetic stirrer is running.
    """

    T_room: float
    stirrer_on: bool = True


InitMode = Literal["rest", "steady", "explicit"]


@dataclass(frozen=True)
class InitialConditions:
    """How to start a simulation.

    Modes:
        ``"rest"``: everything at ``T_room``, heater off for a long time.
        ``"steady"``: steady state holding ``T_probe`` with constant heater power.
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


def resolve_initial(model: Model, init: InitialConditions) -> tuple[np.ndarray, float]:
    """The starting state and the heater power before t = 0, filling in automatic values."""
    u_before = 0.0
    if init.mode == "rest":
        x0 = model.rest(init.T_room)
    elif init.mode == "steady":
        try:
            x0, u_before = model.steady_state(init.T_probe, init.T_room)
        except RuntimeError as exc:
            raise ValueError(f"{model.name}: {exc} at {init.T_probe:g} °C") from None
    else:
        x0 = _explicit(model, init)
        if init.u_before_start_W is None and model.input_delay_s > 0:
            warnings.warn(
                "explicit initial state with an input delay: assuming 0 W before t = 0; "
                "set u_before_start_W to override",
                stacklevel=2,
            )
    if init.u_before_start_W is not None:
        u_before = float(init.u_before_start_W)
    return x0, u_before


def _explicit(model: Model, init: InitialConditions) -> np.ndarray:
    """The state from ``init.states``: every name required, no extras allowed."""
    states = dict(init.states or {})
    missing = [n for n in model.state_names if n not in states]
    extra = sorted(set(states) - set(model.state_names))
    if missing or extra:
        raise ValueError(
            f"{model.name}: explicit initial state needs exactly {list(model.state_names)}"
            f" (missing {missing}, unknown {extra})"
        )
    return np.array([float(states[n]) for n in model.state_names])
