"""Cross-cutting checks: every solver on every compatible model, shipped sets, public API."""

import pytest
from helpers import scipy_states

from bathsim import api
from bathsim.core.model import Env, InitialConditions
from bathsim.core.openloop import run_open_loop, standard_input
from bathsim.core.paramsets import BUILTIN_DIR, default_param_set, load_param_set
from bathsim.core.registry import MODELS

STAGE1_MODELS = {
    "theoretical_1node",
    "theoretical_3node",
    "theoretical_4node",
    "empirical_fopdt",
    "empirical_sopdt",
}
TOL = {"rk4": 1e-6, "euler": 0.05}
STD_INPUT = standard_input(180.0, 1200.0, 25.0)  # 20 min at 180 W, then 25 W
T_END = 2 * 3600.0


@pytest.mark.parametrize("path", sorted(BUILTIN_DIR.glob("*.toml")), ids=lambda p: p.stem)
def test_every_shipped_param_set_loads(path):
    ps = load_param_set(path)
    assert ps.params.validate() == []
    assert ps.model in MODELS


@pytest.mark.parametrize("name", sorted(STAGE1_MODELS))
def test_every_solver_on_every_model(name):
    model = MODELS.get(name)(default_param_set(name).params)
    x0, delay = model.rest(20.0), model.input_delay_s
    pieces = [(0.0, 0.0), (delay, 180.0)] if delay else [(0.0, 180.0)]
    x = scipy_states(model, x0, [*pieces, (1200.0 + delay, 25.0)], T_END, Env(20.0))
    expected = model.outputs(x, 20.0)["T_probe"]
    for solver, tol in TOL.items():
        tr = run_open_loop(model, InitialConditions.rest(20.0), STD_INPUT, T_END, solver=solver)
        assert tr["T_probe"][-1] == pytest.approx(expected, abs=tol), solver


def test_api_surface():
    assert {e.name for e in api.list_models()} >= STAGE1_MODELS
    assert "rk4" in {e.name for e in api.list_solvers()}
    assert any(
        p.stem.endswith("first_principles") for p in api.list_param_sets("theoretical_4node")
    )
    m = api.make_model("empirical_sopdt", "session5_2026-12-21", K_K_per_W=1.0)
    assert m.hold_power(50.0, 20.0) == pytest.approx(30.0) and m.p.tau1_s == 167.3
    info = api.describe(api.default_param_set("empirical_sopdt").params)
    assert [i.name for i in info] == ["K_K_per_W", "tau1_s", "tau2_s", "theta_s"]
    tr = api.run_open_loop("empirical_sopdt", api.InitialConditions.rest(20.0), 100.0, 60.0)
    assert tr["T_probe"].shape == (61,)
