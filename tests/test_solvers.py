"""Solver correctness on theoretical_1node, which has a closed-form solution."""

from dataclasses import dataclass

import numpy as np
import pytest

import bathsim.solvers  # noqa: F401
from bathsim.core.model import DiscreteModel, Env, InitialConditions
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import SOLVERS
from bathsim.core.solver import Solver, Stepper, n_substeps
from bathsim.models.theoretical_1node import (
    Theoretical1Node,
    Theoretical1NodeParams,
    exact_response,
)
from bathsim.solvers.fixed_step import RK4, Euler
from bathsim.solvers.scipy_ivp import ScipyIVP

M, P, ENV = Theoretical1Node(), Theoretical1NodeParams(), Env(T_room=20.0)


def solve(solver, t_end, T0=25.0, u=150.0):
    return solver.advance(M, P, np.array([T0]), u, ENV, 0.0, t_end)[0]


def test_registered():
    assert {"euler", "rk4", "scipy"} <= set(SOLVERS.names())


def test_n_substeps():
    assert n_substeps(0, 10, 1.0) == 10
    assert n_substeps(0, 10.0000000001, 1.0) == 10  # no sliver step from float noise
    assert n_substeps(0, 10.5, 1.0) == 11
    assert n_substeps(0, 0.25, 1.0) == 1
    assert n_substeps(3, 3, 1.0) == 0
    with pytest.raises(ValueError):
        n_substeps(1, 0, 1.0)


def test_rk4_matches_exact_10h():
    t = 10 * 3600.0
    assert solve(RK4(max_step_s=1.0), t) == pytest.approx(
        exact_response(t, 25, 150, 20, P), abs=1e-6
    )


def test_euler_matches_exact_10h():
    t = 10 * 3600.0
    assert solve(Euler(max_step_s=1.0), t) == pytest.approx(
        exact_response(t, 25, 150, 20, P), abs=0.01
    )


def test_scipy_matches_exact():
    t = 10 * 3600.0
    assert solve(ScipyIVP(), t) == pytest.approx(exact_response(t, 25, 150, 20, P), abs=1e-6)


@pytest.mark.parametrize(
    "cls,dts,ratio",
    [(Euler, (120.0, 60.0), (1.8, 2.2)), (RK4, (240.0, 120.0), (14.0, 18.0))],
)
def test_convergence_order(cls, dts, ratio):
    t = 3600.0
    exact = exact_response(t, 25, 150, 20, P)
    e1, e2 = (abs(solve(cls(max_step_s=dt), t) - exact) for dt in dts)
    assert ratio[0] < e1 / e2 < ratio[1]


def test_lands_exactly_and_short_segments():
    # Many uneven short segments must give the same answer as one long call.
    s = RK4(max_step_s=1.0)
    x = np.array([25.0])
    edges = np.concatenate([[0.0], np.cumsum(np.full(1000, 0.37))])
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        x = s.advance(M, P, x, 150.0, ENV, a, b)
    assert x[0] == pytest.approx(exact_response(edges[-1], 25, 150, 20, P), abs=1e-9)


def test_zero_length_segment_returns_copy():
    x = np.array([30.0])
    for s in (RK4(), Euler(), ScipyIVP()):
        y = s.advance(M, P, x, 0.0, ENV, 5.0, 5.0)
        assert y[0] == 30.0 and y is not x


def test_solver_options_validated():
    with pytest.raises(ValueError):
        RK4(max_step_s=-1)
    assert "max_step_s=0.5" in RK4(max_step_s=0.5).describe()


# ---- Stepper ---------------------------------------------------------------------------


class NeedsLinearize(Solver):
    name = "needs_linearize"
    requires = frozenset({"linearize", "numba_derivatives"})
    Options = RK4.Options

    def advance(self, model, p, x, u_W, env, t0, t1):  # pragma: no cover
        return x


def test_stepper_capability_check():
    with pytest.raises(ValueError, match="numba_derivatives"):
        Stepper(M, P, NeedsLinearize())


def test_stepper_continuous_needs_solver():
    with pytest.raises(ValueError, match="needs a solver"):
        Stepper(M, P, None)


@dataclass(frozen=True)
class DiscParams(ParamsBase):
    a: float = param(0.5, unit="", min=0, max=1, doc="pole")


class HalfDecay(DiscreteModel):
    Params = DiscParams
    state_names = ("y",)
    output_names = ("T_probe",)
    native_dt = 2.0

    def step(self, x, u_heater_W, env, dt, p):
        if dt != self.native_dt:
            raise ValueError("wrong dt")
        return np.array([p.a * x[0] + u_heater_W])

    def outputs(self, x, env, p):
        return {"T_probe": env.T_room + x[0]}

    def initial_state(self, p, init: InitialConditions):
        return np.zeros(1)


def test_discrete_stepper():
    st = Stepper(HalfDecay(), DiscParams(), RK4())  # solver ignored for discrete models
    assert st.solver is None
    y = st.advance(np.array([8.0]), 0.0, ENV, 0.0, 6.0)  # three steps
    assert y[0] == 1.0
    with pytest.raises(ValueError, match="whole number"):
        st.advance(np.array([8.0]), 0.0, ENV, 0.0, 3.0)
