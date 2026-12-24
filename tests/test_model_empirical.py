"""Data-driven models: exact responses, delay, steady state, and golden tests on real logs."""

import numpy as np
import pytest

from bathsim.core.model import Env, InitialConditions, capabilities
from bathsim.core.openloop import run_open_loop
from bathsim.core.paramsets import default_param_set
from bathsim.core.registry import MODELS
from bathsim.data.logs import load_log
from bathsim.models.empirical import (
    EmpiricalFOPDT,
    EmpiricalFOPDTParams,
    EmpiricalSOPDT,
    EmpiricalSOPDTParams,
)


def test_registered_with_session5_sets():
    for name, cls, pcls in [
        ("empirical_fopdt", EmpiricalFOPDT, EmpiricalFOPDTParams),
        ("empirical_sopdt", EmpiricalSOPDT, EmpiricalSOPDTParams),
    ]:
        assert MODELS.get(name) is cls
        ps = default_param_set(name)
        assert ps.name == "session5_2026-12-21"
        assert ps.params == pcls()  # shipped file equals the documented defaults
    assert "poorly" in MODELS.entry("empirical_fopdt").description


def test_capabilities_and_outputs():
    m = EmpiricalSOPDT()
    assert capabilities(m) == {"linearize", "hold_power"}
    out = m.outputs(np.array([5.0, 3.0]), Env(T_room=21.0), EmpiricalSOPDTParams())
    assert out == {"T_probe": 24.0}  # no T_water: the states are not physical temperatures


def test_fopdt_exact_step_with_delay():
    p = EmpiricalFOPDTParams()
    P = 100.0
    tr = run_open_loop("empirical_fopdt", InitialConditions.rest(20.0), P, 4 * 3600.0)
    rise = tr["T_probe"] - 20.0
    before = tr.t <= p.theta_s
    assert np.all(rise[before] == 0.0)  # exactly zero until the dead time has passed
    t = tr.t[~before] - p.theta_s
    exact = p.K_K_per_W * P * (1 - np.exp(-t / p.tau1_s))
    np.testing.assert_allclose(rise[~before], exact, atol=1e-6)


def test_sopdt_exact_step_with_delay():
    p = EmpiricalSOPDTParams()
    P = 50.0
    tr = run_open_loop("empirical_sopdt", InitialConditions.rest(20.0), P, 3600.0)
    t = np.maximum(tr.t - p.theta_s, 0.0)
    a, b = p.tau1_s, p.tau2_s
    exact = p.K_K_per_W * P * (1 - (a * np.exp(-t / a) - b * np.exp(-t / b)) / (a - b))
    np.testing.assert_allclose(tr["T_probe"] - 20.0, exact, atol=1e-6)


@pytest.mark.parametrize("name", ["empirical_fopdt", "empirical_sopdt"])
def test_steady_init_holds(name):
    init = InitialConditions.steady(50.0, 20.0)
    m = MODELS.get(name)()
    p = m.Params()
    u = m.hold_power(50.0, 20.0, p)
    tr = run_open_loop(name, init, u, 10 * 3600.0, record_dt=600)
    np.testing.assert_allclose(tr["T_probe"], 50.0, atol=1e-9)
    assert tr.meta["u_before_start_W"] == pytest.approx(u)


def test_linearize_matches_derivatives():
    m, p = EmpiricalSOPDT(), EmpiricalSOPDTParams()
    A, B, C, D = m.linearize(np.zeros(2), p)
    x, u, Tr = np.array([12.0, 7.0]), 60.0, 19.0
    np.testing.assert_allclose(A @ x + B @ [u, Tr], m.derivatives(0, x, u, Env(T_room=Tr), p))
    assert (C @ x + D @ [u, Tr])[0] == pytest.approx(Tr + 7.0)


# ---- golden regression tests against real data (model guide 3.2) -----------------------


def _replay(log_path, init, P_rated_W=180.0):
    run = load_log(log_path).resample(1.0)
    tr = run_open_loop(
        "empirical_sopdt",
        init,
        run.heater_input(P_rated_W),
        float(run.t_s[-1]),
        solver="rk4",
        record_dt=1.0,
    )
    assert np.array_equal(tr.t, run.t_s)
    return run, tr["T_probe"] - run.T_C, tr


def test_golden_session5(log_dir):
    run, err, tr = _replay(log_dir / "session_5.csv", InitialConditions.rest(20.62))
    rms = float(np.sqrt(np.mean(err**2)))
    assert rms <= 0.03, rms
    assert np.max(np.abs(err)) <= 0.15
    assert abs(tr["T_probe"].max() - 54.88) <= 0.1


def test_golden_session4(log_dir):
    T_room = 23.57
    run = load_log(log_dir / "session_4.csv").resample(1.0)
    init = InitialConditions.explicit(
        {"x1": 37.61, "x2": 50.63 - T_room},
        T_room,
        # the reference fit assumed the first logged power was applied before t = 0
        u_before_start_W=float(run.duty[0] * 180.0),
    )
    _, err, _ = _replay(log_dir / "session_4.csv", init)
    rms = float(np.sqrt(np.mean(err**2)))
    assert rms <= 0.035, rms
