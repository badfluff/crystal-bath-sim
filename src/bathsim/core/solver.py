"""Solver interface and the :class:`Stepper` that pairs a model with a solver.

A solver only knows how to advance ``dx/dt = f(t, x)`` from ``t0`` to ``t1``. It never sees a
discontinuity: the run loop splits time at every input, delay and environment change, and
the heater power and environment are held constant over one :meth:`Solver.advance` call.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from typing import Any, ClassVar

import numpy as np

from bathsim.core.model import ContinuousModel, DiscreteModel, Env, Model, capabilities
from bathsim.core.params import ParamsBase

#: Relative tolerance used when checking that a segment is a whole number of samples.
_DT_TOL = 1e-9


class Solver(ABC):
    """Advances a :class:`ContinuousModel` over one segment with constant input."""

    #: Registry name, set by subclasses.
    name: ClassVar[str]
    #: Model capabilities this solver needs (for example ``{"linearize"}``).
    requires: ClassVar[frozenset[str]] = frozenset()
    #: Options dataclass (a ``ParamsBase`` subclass), so options get GUI metadata too.
    Options: ClassVar[type[ParamsBase]]

    def __init__(self, options: ParamsBase | None = None, **overrides: Any) -> None:
        opts = options if options is not None else self.Options()
        self.options = opts.replace(**overrides) if overrides else opts.checked()

    @abstractmethod
    def advance(
        self,
        model: ContinuousModel,
        p: ParamsBase,
        x: np.ndarray,
        u_W: float,
        env: Env,
        t0: float,
        t1: float,
    ) -> np.ndarray:
        """State at ``t1``, starting from ``x`` at ``t0`` with ``u_W`` and ``env`` held."""

    def describe(self) -> str:
        opts = ", ".join(f"{k}={v}" for k, v in self.options.to_dict().items())
        return f"{self.name}({opts})"


def n_substeps(t0: float, t1: float, max_step: float) -> int:
    """Number of equal substeps no longer than ``max_step`` that exactly cover [t0, t1]."""
    span = t1 - t0
    if span < 0:
        raise ValueError(f"cannot advance backwards ({t0} -> {t1})")
    if span == 0:
        return 0
    return max(1, math.ceil(span / max_step * (1 - _DT_TOL)))


class Stepper:
    """A model plus (for continuous models) a solver, behind one ``advance`` call."""

    def __init__(self, model: Model, params: ParamsBase, solver: Solver | None = None) -> None:
        self.model = model
        self.params = params
        if isinstance(model, ContinuousModel):
            if solver is None:
                raise ValueError(f"{type(model).__name__} is continuous and needs a solver")
            missing = solver.requires - capabilities(model)
            if missing:
                raise ValueError(
                    f"solver {solver.name!r} needs model capabilities {sorted(missing)}, "
                    f"which {type(model).__name__} does not provide"
                )
        elif not isinstance(model, DiscreteModel):
            raise TypeError(f"{type(model).__name__} is neither continuous nor discrete")
        self.solver = solver if isinstance(model, ContinuousModel) else None

    def advance(self, x: np.ndarray, u_W: float, env: Env, t0: float, t1: float) -> np.ndarray:
        """State at ``t1`` given state ``x`` at ``t0``."""
        if self.solver is not None:
            return self.solver.advance(self.model, self.params, x, u_W, env, t0, t1)
        model: DiscreteModel = self.model  # type: ignore[assignment]
        dt = model.native_dt
        steps = (t1 - t0) / dt
        n = round(steps)
        if n < 0 or abs(steps - n) > _DT_TOL * max(1.0, abs(steps)):
            raise ValueError(
                f"{type(model).__name__} steps at {dt} s; segment {t0}..{t1} is not a whole "
                "number of samples"
            )
        for _ in range(n):
            x = model.step(x, u_W, env, dt, self.params)
        return x
