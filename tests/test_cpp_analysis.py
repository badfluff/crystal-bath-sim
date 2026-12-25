"""Steady states, linearization and open-loop runs in C++ agree with the Python versions."""

import numpy as np
import pytest
from test_cpp_random import nearby

from bathsim import api, cpp_engine
from bathsim.core.model import resolve_initial
from bathsim.core.registry import MODELS, SOLVERS

engine = pytest.importorskip("bathsim_engine", reason="needs `uv sync --extra cpp`")

NAMES = MODELS.names()


def anywhere(rng, params):
    """Values from the whole allowed range, the odd corners included."""
    out = {}
    for info in params.describe():
        if info.kind == "option":
            out[info.name] = str(rng.choice(info.meta.choices))
        else:
            out[info.name] = float(rng.uniform(info.meta.min, info.meta.max))
    return out


@pytest.mark.parametrize("name", NAMES)
def test_steady_state(name):
    rng = np.random.default_rng(1)
    py = MODELS.get(name)()
    for _ in range(300):
        p = py.Params().replace(**anywhere(rng, py.Params()))
        T, T_room = float(rng.uniform(25, 95)), float(rng.uniform(5, 35))
        want, u_want = resolve_initial(py, p, api.InitialConditions.steady(T, T_room))
        x, u = cpp_engine.model(name, p).steady_state(T, T_room)
        np.testing.assert_allclose(x, want, rtol=1e-9, atol=1e-8)
        assert u == pytest.approx(u_want, rel=1e-9, abs=1e-8)


@pytest.mark.parametrize("name", NAMES)
def test_linearize(name):
    rng = np.random.default_rng(2)
    py = MODELS.get(name)()
    for _ in range(50):
        p = py.Params().replace(**nearby(rng, py.Params()))
        x, T_room = rng.uniform(20, 80, py.n_states()), float(rng.uniform(10, 30))
        at = {"T_room_op": T_room} if name == "theoretical_3node" else {}
        A, B, C, D = py.linearize(x, p, **at)
        got = cpp_engine.model(name, p).linearize(x.tolist(), T_room)
        # The C++ version leaves out the stirrer's heat, the third input of some models.
        for want, have in zip((A, B[:, :2], C, D[:, :2]), got, strict=True):
            assert have.shape == want.shape
            np.testing.assert_allclose(have, want, rtol=1e-6, atol=1e-9 * np.abs(A).max())


@pytest.mark.parametrize("solver", ["rk4", "euler"])
@pytest.mark.parametrize("name", NAMES)
def test_open_loop(name, solver):
    power = api.PiecewiseConstant([0.0, 100.0, 700.0, 701.5], [180.0, 0.0, 90.0, 30.0])
    env = api.PiecewiseConstant([300.0], [api.Env(25, stirrer_on=False)], before=api.Env(20))
    start = api.InitialConditions.steady(40, 20)
    want = api.run_open_loop(name, start, power, 3000.0, env=env, solver=solver, record_dt=7)
    py, p = MODELS.get(name)(), api.default_param_set(name).params
    x0, u_before = resolve_initial(py, p, start)
    got = cpp_engine.open_loop(
        model=py,
        params=p,
        solver=SOLVERS.get(solver)(),
        env=env,
        x0=x0,
        u_before_W=u_before,
        power=power,
        record_times=want.t,
    )
    # Python also ends a step where the power changes before the delay, so Euler differs a bit.
    tol = 1e-8 if solver == "rk4" else 2e-3
    for j, state in enumerate(py.state_names):
        np.testing.assert_allclose(got["states"][:, j], want[state], atol=tol)
    for j, output in enumerate(py.output_names):
        np.testing.assert_allclose(got["outputs"][:, j], want[output], atol=tol)
    np.testing.assert_array_equal(got["applied"], np.column_stack([want.u_applied_W, want.T_room]))


def test_model_input_is_checked():
    p = MODELS.get("empirical_sopdt")().Params()
    with pytest.raises(ValueError, match="wrong number of state values"):
        cpp_engine.model("empirical_sopdt", p).derivatives([1.0], 0.0, 20.0)
    with pytest.raises(ValueError, match="no C\\+\\+ model named nope"):
        engine.Model("nope", {})
