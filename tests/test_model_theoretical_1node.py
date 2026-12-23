import numpy as np
import pytest

from bathsim.core.model import Env, InitialConditions, capabilities, resolve_initial
from bathsim.core.paramsets import default_param_set
from bathsim.core.registry import MODELS
from bathsim.models.theoretical_1node import (
    Theoretical1Node,
    Theoretical1NodeParams,
    exact_response,
)

ENV = Env(T_room=20.0)


@pytest.fixture
def m():
    return Theoretical1Node()


@pytest.fixture
def p():
    return Theoretical1NodeParams()


def test_registered_with_default_set():
    assert MODELS.get("theoretical_1node") is Theoretical1Node
    ps = default_param_set("theoretical_1node")
    assert ps.name == "default"
    assert ps.params == Theoretical1NodeParams()


def test_capabilities(m):
    assert capabilities(m) == {"linearize", "hold_power"}


def test_derivative_values(m, p):
    # At room temperature, all heater power heats the water.
    d = m.derivatives(0.0, np.array([20.0]), 100.0, ENV, p)
    assert d[0] == pytest.approx(100.0 / 4400.0)
    # With heater off above room, it cools at (T - T_room)/(R C).
    d = m.derivatives(0.0, np.array([52.0]), 0.0, ENV, p)
    assert d[0] == pytest.approx(-32.0 / (1.28 * 4400.0))


def test_outputs(m, p):
    out = m.outputs(np.array([45.6]), ENV, p)
    assert set(out) == set(m.output_names)
    assert out["T_probe"] == out["T_water"] == 45.6
    assert out["P_loss_W"] == pytest.approx(25.6 / 1.28)


def test_hold_power_zeroes_derivative(m, p):
    u = m.hold_power(50.0, 20.0, p)
    assert m.derivatives(0.0, np.array([50.0]), u, ENV, p)[0] == pytest.approx(0.0, abs=1e-15)


def test_initial_modes(m, p):
    x, u = resolve_initial(m, p, InitialConditions.rest(18.0))
    assert x.tolist() == [18.0] and u == 0.0
    x, u = resolve_initial(m, p, InitialConditions.steady(50.0, 20.0))
    assert x.tolist() == [50.0] and u == pytest.approx(30.0 / 1.28)
    x, _ = resolve_initial(m, p, InitialConditions.explicit({"T_water": 33.0}, 20.0))
    assert x.tolist() == [33.0]


def test_linearize_matches_derivatives(m, p):
    A, B, C, D = m.linearize(np.array([40.0]), p)
    x, u, T_room = np.array([37.0]), 80.0, 21.0
    lin = A @ x + B @ np.array([u, T_room])
    nonlin = m.derivatives(0.0, x, u, Env(T_room=T_room), p)
    np.testing.assert_allclose(lin, nonlin, rtol=1e-12)
    assert C.tolist() == [[1.0]] and D.shape == (1, 2)


def test_exact_response_limits(p):
    assert exact_response(0.0, 25.0, 50.0, 20.0, p) == pytest.approx(25.0)
    assert exact_response(1e9, 25.0, 50.0, 20.0, p) == pytest.approx(20.0 + 50.0 * 1.28)
    arr = exact_response(np.array([0.0, p.tau_s]), 20.0, 0.0, 20.0, p)
    np.testing.assert_allclose(arr, [20.0, 20.0])
