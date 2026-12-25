"""Physics models: model guide sections 2.1 (tests 1-5) and 2.2."""

import numpy as np
import pytest
from scipy.linalg import expm

from bathsim.core.model import Env, InitialConditions, capabilities
from bathsim.core.openloop import run_open_loop
from bathsim.core.paramsets import default_param_set
from bathsim.core.registry import MODELS
from bathsim.core.solver import Stepper
from bathsim.models.theoretical import (
    Theoretical3Node,
    Theoretical3NodeParams,
    Theoretical4Node,
    Theoretical4NodeParams,
    dp_sat_dT,
    p_sat_kPa,
)
from bathsim.solvers.fixed_step import RK4
from bathsim.solvers.scipy_ivp import ScipyIVP

M4, P4 = Theoretical4Node(), Theoretical4NodeParams()
M3, P3 = Theoretical3Node(), Theoretical3NodeParams()
LINEAR4 = P4.replace(k_evap_W_per_kPa=0.0)  # lumped radiation by default
LINEAR3 = P3.replace(k_evap_W_per_kPa=0.0)


def integrate(model, p, x0, u, env, t_end, solver=None, chunk=600.0):
    """Advance without the runner, so tests can use deliberately out-of-range params."""
    st = Stepper(model, p, solver or RK4(max_step_s=1.0))
    x, t = np.array(x0, float), 0.0
    while t < t_end:
        t1 = min(t + chunk, t_end)
        x = st.advance(x, u, env, t, t1)
        t = t1
    return x


# ---- registration and basics -------------------------------------------------------------


@pytest.mark.parametrize(
    "name,cls,pcls",
    [
        ("theoretical_4node", Theoretical4Node, Theoretical4NodeParams),
        ("theoretical_3node", Theoretical3Node, Theoretical3NodeParams),
    ],
)
def test_registered_with_first_principles_set(name, cls, pcls):
    assert MODELS.get(name) is cls
    ps = default_param_set(name)
    assert ps.name == "first_principles" and ps.params == pcls()


def test_derived_heat_capacity():
    assert P4.C_water_J_per_K == pytest.approx(4396.0)


def test_capabilities():
    assert capabilities(M4) == {"linearize", "hold_power"}
    assert capabilities(M3) == {"linearize", "hold_power"}


def test_p_sat_and_derivative():
    assert p_sat_kPa(20.0) == pytest.approx(2.338, abs=0.01)
    assert p_sat_kPa(60.0) == pytest.approx(19.93, rel=0.01)
    h = 1e-5
    assert dp_sat_dT(50.0) == pytest.approx((p_sat_kPa(50 + h) - p_sat_kPa(50 - h)) / (2 * h))


def test_outputs_keys():
    out = M4.outputs(np.array([60.0, 50.0, 49.0, 30.0]), Env(T_room=20.0), P4)
    assert set(out) == set(M4.output_names)
    assert out["P_into_water_W"] == pytest.approx(10.0 / 0.4)


# ---- 4-node: model guide 2.1 tests 1-5 ---------------------------------------------------


def test_4node_energy_conservation():
    """Test 1: with the tote sealed, stored energy equals heater + stirrer energy."""
    p = P4.replace(R_tote_room_K_per_W=1e9, validate=False)
    x0 = np.full(4, 20.0)
    x = integrate(M4, p, x0, 100.0, Env(T_room=20.0, stirrer_on=True), 600.0)
    caps = np.array([p.C_plate_J_per_K, p.C_water_J_per_K, 0.0, p.C_tote_J_per_K])
    stored = float(caps @ (x - x0))
    supplied = (100.0 + p.P_stir_W) * 600.0
    assert stored == pytest.approx(supplied, rel=1e-3)


def test_4node_decay_to_room():
    """Test 2: all states reach room and never undershoot (default k_evap, rh_surround = 1)."""
    init = InitialConditions.explicit(
        {"T_plate": 60, "T_water": 55, "T_probe": 55, "T_tote": 35}, 20.0
    )
    tr = run_open_loop(
        "theoretical_4node",
        init,
        0.0,
        48 * 3600.0,
        params=P4,
        env=Env(T_room=20.0, stirrer_on=False),
        record_dt=60,
    )
    for name in M4.state_names:
        assert abs(tr[name][-1] - 20.0) < 0.05
        assert tr[name].min() >= 20.0 - 1e-6


@pytest.mark.parametrize(
    "p",
    [P4, P4.replace(radiation="explicit", k_evap_W_per_kPa=1.5)],
    ids=["default", "nonlinear"],
)
def test_4node_steady_state(p):
    """Test 3: hold_power from 'steady' init keeps T_probe within 0.001 °C for 10 h."""
    u = M4.hold_power(50.0, 20.0, p)
    tr = run_open_loop(
        "theoretical_4node",
        InitialConditions.steady(50.0, 20.0),
        u,
        10 * 3600.0,
        params=p,
        record_dt=600,
    )
    assert np.max(np.abs(tr["T_probe"] - 50.0)) < 1e-3
    for i, name in enumerate(M4.state_names):  # every state is stationary
        d = M4.derivatives(0, tr.final_state(), u, Env(T_room=20.0), p)[i]
        assert abs(d) < 1e-9, name


def test_4node_linearization_exact():
    """Test 4: RK4 at 0.1 s matches expm propagation to 1e-6 °C over 2 h of a step."""
    p = LINEAR4
    A, B, C, _ = M4.linearize(np.full(4, 20.0), p)
    u = np.array([180.0, 20.0, p.P_stir_W])
    x0 = np.full(4, 20.0)
    n = 4
    aug = np.zeros((n + 1, n + 1))
    aug[:n, :n] = A
    aug[:n, n] = B @ u
    t = 7200.0
    x_exact = (expm(aug * t) @ np.append(x0, 1.0))[:n]
    x_rk4 = integrate(M4, p, x0, 180.0, Env(T_room=20.0), t, RK4(max_step_s=0.1))
    np.testing.assert_allclose(x_rk4, x_exact, atol=1e-6)


def test_4node_order_of_magnitude_vs_data():
    """Test 5: heating rate after 12 min at 180 W and the slow time constant."""
    tr = run_open_loop(
        "theoretical_4node", InitialConditions.rest(20.6), 180.0, 12 * 60.0, record_dt=1
    )
    rate = (tr["T_probe"][-1] - tr["T_probe"][-61]) * 1.0  # °C per minute
    assert 1.5 <= rate <= 2.6, rate
    A, *_ = M4.linearize(np.full(4, 20.0), LINEAR4)
    taus = np.sort(-1.0 / np.linalg.eigvals(A).real)
    assert 3600 <= taus[-1] <= 4 * 3600, taus
    # reference values from the guide: about 10 s, 160 s, 15 min, 2.3 h
    np.testing.assert_allclose(taus, [10, 161.5, 871.8, 8327.5], rtol=0.01)


def test_4node_linearize_matches_jacobian_nonlinear():
    p = P4.replace(radiation="explicit", k_evap_W_per_kPa=1.0, rh_surround=0.6)
    x = np.array([70.0, 55.0, 54.0, 30.0])
    env = Env(T_room=21.0)
    A, B, *_ = M4.linearize(x, p)
    h = 1e-5
    J = np.empty((4, 4))
    for j in range(4):
        e = np.zeros(4)
        e[j] = h
        J[:, j] = (
            M4.derivatives(0, x + e, 50.0, env, p) - M4.derivatives(0, x - e, 50.0, env, p)
        ) / (2 * h)
    np.testing.assert_allclose(A, J, rtol=1e-6, atol=1e-12)
    du = (M4.derivatives(0, x, 51.0, env, p) - M4.derivatives(0, x, 49.0, env, p)) / 2
    np.testing.assert_allclose(B[:, 0], du, rtol=1e-9)


def test_4node_rk4_matches_scipy_nonlinear():
    p = P4.replace(radiation="explicit", k_evap_W_per_kPa=1.5)
    x0 = np.full(4, 20.0)
    env = Env(T_room=20.0)
    a = integrate(M4, p, x0, 180.0, env, 3600.0, RK4(max_step_s=1.0))
    b = integrate(M4, p, x0, 180.0, env, 3600.0, ScipyIVP(rtol=1e-11, atol=1e-11))
    np.testing.assert_allclose(a, b, atol=1e-4)


# ---- 3-node: model guide 2.2 -------------------------------------------------------------


def test_3node_energy_conservation():
    """With both room paths cut and k_evap = 0 (evaporated heat leaves the 3-node system),
    stored energy equals heater + stirrer energy."""
    p = LINEAR3.replace(R_plate_room_K_per_W=1e9, R_water_room_K_per_W=1e9, validate=False)
    x0 = np.full(3, 20.0)
    x = integrate(M3, p, x0, 100.0, Env(T_room=20.0), 600.0)
    caps = np.array([p.C_plate_J_per_K, p.C_water_J_per_K, 0.0])
    assert float(caps @ (x - x0)) == pytest.approx((100.0 + p.P_stir_W) * 600.0, rel=1e-3)


def test_3node_decay_to_room():
    init = InitialConditions.explicit({"T_plate": 60, "T_water": 55, "T_probe": 55}, 20.0)
    tr = run_open_loop(
        "theoretical_3node",
        init,
        0.0,
        48 * 3600.0,
        params=P3,
        env=Env(T_room=20.0, stirrer_on=False),
        record_dt=60,
    )
    for name in M3.state_names:
        assert abs(tr[name][-1] - 20.0) < 0.05
        assert tr[name].min() >= 20.0 - 1e-6


@pytest.mark.parametrize(
    "p", [P3, P3.replace(radiation="explicit", k_evap_W_per_kPa=1.5)], ids=["default", "nonlinear"]
)
def test_3node_steady_state(p):
    u = M3.hold_power(50.0, 20.0, p)
    tr = run_open_loop(
        "theoretical_3node",
        InitialConditions.steady(50.0, 20.0),
        u,
        10 * 3600.0,
        params=p,
        record_dt=600,
    )
    assert np.max(np.abs(tr["T_probe"] - 50.0)) < 1e-3


def test_3node_linearization_exact():
    p = LINEAR3
    A, B, *_ = M3.linearize(np.full(3, 20.0), p)
    u = np.array([180.0, 20.0, p.P_stir_W])
    x0 = np.full(3, 20.0)
    aug = np.zeros((4, 4))
    aug[:3, :3] = A
    aug[:3, 3] = B @ u
    x_exact = (expm(aug * 7200.0) @ np.append(x0, 1.0))[:3]
    x_rk4 = integrate(M3, p, x0, 180.0, Env(T_room=20.0), 7200.0, RK4(max_step_s=0.1))
    np.testing.assert_allclose(x_rk4, x_exact, atol=1e-6)


def test_tote_limit_matches_3node():
    """A 4-node tote with almost no capacity or wall resistance is the open-bench 3-node model.

    That limit is extremely stiff (tote time constant 1e-4 s), so the 4-node side is propagated
    exactly with the matrix exponential (both models are linear with k_evap = 0) and the 3-node
    side with RK4.
    """
    p4 = LINEAR4.replace(R_tote_room_K_per_W=1e-4, C_tote_J_per_K=1.0, validate=False)
    A, B, *_ = M4.linearize(np.full(4, 20.0), p4)
    u = np.array([180.0, 20.0, p4.P_stir_W])
    aug = np.zeros((5, 5))
    aug[:4, :4] = A
    aug[:4, 4] = B @ u
    step = expm(aug * 300.0)
    st3 = Stepper(M3, LINEAR3, RK4(max_step_s=1.0))
    env = Env(T_room=20.0)
    x4, x3 = np.append(np.full(4, 20.0), 1.0), np.full(3, 20.0)
    worst = 0.0
    for k in range(24):  # 2 h in 5-minute segments
        x4 = step @ x4
        x3 = st3.advance(x3, 180.0, env, k * 300.0, (k + 1) * 300.0)
        worst = max(worst, abs(x4[2] - x3[2]))
    assert worst < 0.01, worst


def test_3node_linearize_matches_jacobian_nonlinear():
    p = P3.replace(radiation="explicit", k_evap_W_per_kPa=1.0, rh_surround=0.6)
    x, Tr = np.array([70.0, 55.0, 54.0]), 21.0
    A, B, *_ = M3.linearize(x, p, T_room_op=Tr)
    h = 1e-5

    def f(xx, T_room):
        return M3.derivatives(0, xx, 50.0, Env(T_room=T_room), p)

    J = np.column_stack([(f(x + h * e, Tr) - f(x - h * e, Tr)) / (2 * h) for e in np.eye(3)])
    np.testing.assert_allclose(A, J, rtol=1e-6, atol=1e-12)
    dTr = (f(x, Tr + h) - f(x, Tr - h)) / (2 * h)
    np.testing.assert_allclose(B[:, 1], dTr, rtol=1e-6, atol=1e-12)


def test_net_evaporation_zero_at_equilibrium():
    for model, p, x in [
        (M4, P4.replace(k_evap_W_per_kPa=2.0), np.array([30.0, 30.0, 30.0, 30.0])),
        (M3, P3.replace(k_evap_W_per_kPa=2.0), np.array([30.0, 30.0, 30.0])),
    ]:
        d = model.derivatives(0, x, 0.0, Env(T_room=30.0, stirrer_on=False), p)
        np.testing.assert_allclose(d, 0.0, atol=1e-15)


@pytest.mark.parametrize("R_tote_room", [0.05, 0.4, 0.52, 0.55, 1.0, 3.0])
def test_steady_state_exists_for_every_allowed_tote_resistance(R_tote_room):
    """The search for it must stay above -243 °C, where the evaporation formula breaks."""
    m = Theoretical4Node()
    for changes in ({}, {"radiation": "explicit"}, {"k_evap_W_per_kPa": 3.0}):
        p = m.Params(R_tote_room_K_per_W=R_tote_room, **changes)
        for T in (25.0, 50.0, 80.0):
            init = InitialConditions.steady(T, 20.0)
            x, u = m.initial_state(p, init), m.hold_power(T, 20.0, p)
            np.testing.assert_allclose(m.derivatives(0.0, x, u, Env(20.0), p), 0, atol=1e-9)
