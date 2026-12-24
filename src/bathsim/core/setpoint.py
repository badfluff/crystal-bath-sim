"""Setpoint interface: the target temperature as a function of time."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

from bathsim.core.params import ParamsBase


class Setpoint(ABC):
    """A target temperature over time. Setpoints are stateless."""

    #: Parameter dataclass.
    Params: ClassVar[type[ParamsBase]]

    def __init__(self, params: ParamsBase | None = None, **overrides: Any) -> None:
        base = params if params is not None else self.Params()
        self.p = base.replace(**overrides) if overrides else base.checked()

    @abstractmethod
    def value(self, t: float) -> float:
        """Target in °C at time ``t`` in seconds."""
