"""Reference solver: SciPy ``solve_ivp`` called once per segment.

Adaptive and accurate to tight tolerances, but each call has overhead, so it's slow for long
runs with many segments. Its job is to be the trusted answer in tests.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.integrate import solve_ivp

from bathsim.core.params import ParamsBase, option, param
from bathsim.core.registry import register_solver
from bathsim.core.solver import Solver


@dataclass(frozen=True)
class ScipyOptions(ParamsBase):
    method: str = option(
        "LSODA",
        choices=("LSODA", "RK45", "DOP853", "Radau", "BDF"),
        doc="solve_ivp integration method",
    )
    rtol: float = param(1e-9, unit="", min=1e-13, max=1e-2, doc="Relative tolerance", log=True)
    atol: float = param(1e-9, unit="C", min=1e-13, max=1e-2, doc="Absolute tolerance", log=True)


@register_solver("scipy", description="SciPy solve_ivp per segment (reference; slow)")
class ScipyIVP(Solver):
    name = "scipy"
    Options = ScipyOptions

    def advance(self, model, p, x, u_W, env, t0, t1):
        x = np.array(x, dtype=np.float64)
        if t1 < t0:
            raise ValueError(f"cannot advance backwards ({t0} -> {t1})")
        if t1 == t0:
            return x
        o = self.options
        sol = solve_ivp(
            lambda t, y: model.derivatives(t, y, u_W, env, p),
            (t0, t1),
            x,
            method=o.method,
            rtol=o.rtol,
            atol=o.atol,
        )
        if not sol.success:
            raise RuntimeError(f"solve_ivp failed on [{t0}, {t1}]: {sol.message}")
        return sol.y[:, -1].copy()
