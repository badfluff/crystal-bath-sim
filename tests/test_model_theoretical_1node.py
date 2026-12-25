"""The 1-node model has an exact solution, so it also checks the solvers."""

import numpy as np
import pytest
from helpers import exact_1node

from bathsim.core.model import Env, InitialConditions
from bathsim.core.openloop import run_open_loop
from bathsim.core.paramsets import default_param_set
from bathsim.core.registry import MODELS, SOLVERS

NAME = "theoretical_1node"
M, ENV = MODELS.get(NAME)(), Env(T_room=20.0)


def test_shipped_set_equals_the_defaults():
    ps = default_param_set(NAME)
    assert ps.name == "default" and ps.params == M.p


def test_derivative_values():
    # At room temperature, all heater power heats the water.
    assert M.derivatives([20.0], 100.0, ENV)[0] == pytest.approx(100.0 / 4400.0)
    # With heater off above room, it cools at (T - T_room)/(R C).
    assert M.derivatives([52.0], 0.0, ENV)[0] == pytest.approx(-32.0 / (1.28 * 4400.0))


def test_outputs():
    out = M.outputs([45.6], 20.0)
    assert set(out) == set(M.output_names)
    assert out["T_probe"] == out["T_water"] == 45.6
    assert out["P_loss_W"] == pytest.approx(25.6 / 1.28)


def test_steady_state():
    x, u = M.steady_state(50.0, 20.0)
    assert x.tolist() == [50.0] and u == pytest.approx(30.0 / 1.28)
    assert M.derivatives(x, u, ENV)[0] == pytest.approx(0.0, abs=1e-15)


def test_linearize_matches_derivatives():
    A, B, C, D = M.linearize([40.0], 20.0)
    x, u, T_room = np.array([37.0]), 80.0, 21.0
    np.testing.assert_allclose(A @ x + B @ [u, T_room], M.derivatives(x, u, Env(T_room)), rtol=1e-9)
    assert C.tolist() == [[pytest.approx(1.0)]] and D.shape == (1, 2)


# ---- solvers -----------------------------------------------------------------------------


def error(solver, max_step_s, t_end):
    """How far the end of a run at 150 W from 25 °C is from the exact answer."""
    init = InitialConditions.explicit({"T_water": 25.0}, 20.0)
    s = SOLVERS.get(solver)(max_step_s=max_step_s)
    tr = run_open_loop(M, init, 150.0, t_end, solver=s, record_dt=t_end)
    return abs(tr["T_probe"][-1] - exact_1node(t_end, 25, 150, 20, M.p))


@pytest.mark.parametrize(("solver", "tol"), [("rk4", 1e-6), ("euler", 0.01)])
def test_solver_matches_exact_10h(solver, tol):
    assert error(solver, 1.0, 36000.0) < tol


@pytest.mark.parametrize(
    ("solver", "step", "ratio"), [("euler", 120.0, (1.8, 2.2)), ("rk4", 240.0, (14.0, 18.0))]
)
def test_halving_the_step_shrinks_the_error_as_it_should(solver, step, ratio):
    assert ratio[0] < error(solver, step, 3600.0) / error(solver, step / 2, 3600.0) < ratio[1]
