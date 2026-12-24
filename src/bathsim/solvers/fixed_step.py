"""Fixed-step explicit solvers: forward Euler and classic 4th-order Runge-Kutta.

Both split each segment [t0, t1] into the smallest number of *equal* substeps no longer than
``max_step_s``, so they land exactly on t1.

* Euler is first order: halving the step halves the error. It's here as a deliberately
  crude baseline for the convergence tests and the numerics write-up.
* RK4 is fourth order: halving the step cuts the error about 16x. It's the default solver.
  For a linear system it is stable for steps up to about 2.8x the fastest time constant.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_solver
from bathsim.core.solver import Solver, n_substeps


@dataclass(frozen=True)
class FixedStepOptions(ParamsBase):
    max_step_s: float = param(
        1.0, unit="s", min=1e-3, max=600, doc="Largest substep", log=True, source="plan S1-D3"
    )


@register_solver("euler", description="Forward Euler, fixed step (first order; for comparison)")
class Euler(Solver):
    name = "euler"
    Options = FixedStepOptions

    def advance(self, model, p, x, u_W, env, t0, t1):
        n = n_substeps(t0, t1, self.options.max_step_s)
        x = np.array(x, dtype=np.float64)
        if n == 0:
            return x
        h = (t1 - t0) / n
        f = model.derivatives
        t = t0
        for i in range(n):
            x = x + h * f(t, x, u_W, env, p)
            t = t0 + (i + 1) * h
        return x


@register_solver("rk4", description="Classic 4th-order Runge-Kutta, fixed step (default)")
class RK4(Solver):
    name = "rk4"
    Options = FixedStepOptions

    def advance(self, model, p, x, u_W, env, t0, t1):
        n = n_substeps(t0, t1, self.options.max_step_s)
        x = np.array(x, dtype=np.float64)
        if n == 0:
            return x
        h = (t1 - t0) / n
        h2, h6 = h / 2.0, h / 6.0
        f = model.derivatives
        for i in range(n):
            t = t0 + i * h
            k1 = f(t, x, u_W, env, p)
            k2 = f(t + h2, x + h2 * k1, u_W, env, p)
            k3 = f(t + h2, x + h2 * k2, u_W, env, p)
            k4 = f(t + h, x + h * k3, u_W, env, p)
            x = x + h6 * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
        return x
