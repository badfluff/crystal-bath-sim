"""Cross-cutting checks: every solver on every compatible model, shipped sets, public API."""

import numpy as np
import pytest

from bathsim import api
from bathsim.core.model import InitialConditions
from bathsim.core.openloop import run_open_loop, standard_input
from bathsim.core.paramsets import BUILTIN_DIR, load_param_set
from bathsim.core.registry import MODELS, SOLVERS

STAGE1_MODELS = {
    "theoretical_1node",
    "theoretical_3node",
    "theoretical_4node",
    "empirical_fopdt",
    "empirical_sopdt",
}
TOL = {"rk4": 1e-3, "euler": 0.05}
STD_INPUT = standard_input(180.0, 1200.0, 25.0)  # 20 min at 180 W, then 25 W
T_END = 2 * 3600.0


def test_stage1_models_registered():
    assert STAGE1_MODELS <= set(MODELS.names())
    assert {"euler", "rk4", "scipy"} <= set(SOLVERS.names())


@pytest.mark.parametrize("path", sorted(BUILTIN_DIR.glob("*.toml")), ids=lambda p: p.stem)
def test_every_shipped_param_set_loads(path):
    ps = load_param_set(path)
    assert ps.params.validate() == []
    assert ps.model in MODELS


@pytest.fixture(scope="module")
def reference():
    return {
        m: run_open_loop(
            m, InitialConditions.rest(20.0), STD_INPUT, T_END, solver="scipy", record_dt=60
        )
        for m in sorted(STAGE1_MODELS)
    }


@pytest.mark.parametrize("solver", ["rk4", "euler"])
@pytest.mark.parametrize("model", sorted(STAGE1_MODELS))
def test_swap_every_solver_every_model(model, solver, reference):
    tr = run_open_loop(
        model, InitialConditions.rest(20.0), STD_INPUT, T_END, solver=solver, record_dt=60
    )
    err = np.max(np.abs(tr["T_probe"] - reference[model]["T_probe"]))
    assert err < TOL[solver], err


def test_api_surface():
    assert {e.name for e in api.list_models()} >= STAGE1_MODELS
    assert "rk4" in {e.name for e in api.list_solvers()}
    assert any(
        p.stem.endswith("first_principles") for p in api.list_param_sets("theoretical_4node")
    )
    assert api.model_capabilities("empirical_sopdt") == {"linearize", "hold_power"}
    info = api.describe(api.default_param_set("empirical_sopdt").params)
    assert [i.name for i in info] == ["K_K_per_W", "tau1_s", "tau2_s", "theta_s"]
    tr = api.run_open_loop("empirical_sopdt", api.InitialConditions.rest(20.0), 100.0, 60.0)
    assert tr["T_probe"].shape == (61,)
