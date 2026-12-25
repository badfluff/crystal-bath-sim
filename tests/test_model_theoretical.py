"""Physics models: model guide sections 2.1 (tests 1-5) and 2.2."""

import bathsim_engine
import numpy as np
import pytest
from helpers import scipy_states
from scipy.linalg import expm

from bathsim.core.model import Env, InitialConditions
from bathsim.core.openloop import run_open_loop
from bathsim.core.paramsets import default_param_set
from bathsim.core.registry import MODELS, SOLVERS
from bathsim.engine import numbers

FOUR, THREE = MODELS.get("theoretical_4node"), MODELS.get("theoretical_3node")
BOTH = pytest.mark.parametrize("cls", [THREE, FOUR], ids=["3node", "4node"])
ENV = Env(T_room=20.0)
NONLINEAR = {"radiation": "explicit", "k_evap_W_per_kPa": 1.5}
LINEAR = {"k_evap_W_per_kPa": 0.0}  # radiation is lumped by default


def capacities(p):
    """Heat capacity of the plate, the water, the probe (none) and the tote, in J/K."""
    water = p.V_water_L * p.rho_liquid_kg_per_L * p.c_liquid_J_per_kgK + p.C_beaker_J_per_K
    tote = [p.C_tote_J_per_K] if hasattr(p, "C_tote_J_per_K") else []
    return np.array([p.C_plate_J_per_K, water, 0.0, *tote])


def exact(model, x0, u_W, t):
    """Exact solution of a linear model for constant inputs, from the matrix exponential."""
    x0 = np.asarray(x0, float)
    n = len(x0)
    aug = np.zeros((n + 1, n + 1))
    aug[:n, :n] = model.linearize(x0, 20.0)[0]
    aug[:n, n] = model.derivatives(x0, u_W, ENV)
    return x0 + (expm(aug * t) @ np.append(np.zeros(n), 1.0))[:n]


@BOTH
def test_shipped_set_equals_the_defaults(cls):
    ps = default_param_set(cls.name)
    assert ps.name == "first_principles" and ps.params == cls.Params()


def test_outputs():
    out = FOUR().outputs([60.0, 50.0, 49.0, 30.0], 20.0)
    assert set(out) == set(FOUR.output_names)
    assert out["P_into_water_W"] == pytest.approx(10.0 / 0.4)


def test_evaporation_follows_the_vapor_pressure_of_water():
    """2.338 kPa at 20 °C and 19.93 kPa at 60 °C, from steam tables."""
    x = [60.0, 60.0, 60.0]
    wet, dry = (
        THREE(k_evap_W_per_kPa=k, rh_surround=0.0).derivatives(x, 0.0, ENV)[1] for k in (1.0, 0.0)
    )
    assert (dry - wet) * capacities(THREE().p)[1] == pytest.approx(19.93, rel=0.01)
    x = [20.0, 20.0, 20.0]
    wet, dry = (
        THREE(k_evap_W_per_kPa=k, rh_surround=0.0).derivatives(x, 0.0, ENV)[1] for k in (1.0, 0.0)
    )
    assert (dry - wet) * capacities(THREE().p)[1] == pytest.approx(2.338, abs=0.01)


def test_4node_energy_is_conserved():
    """Test 1: what is stored is what the heater and stirrer give, less the loss to the room."""
    m = FOUR(**NONLINEAR)
    for x in np.random.default_rng(0).uniform(15, 90, (20, 4)):
        stored = capacities(m.p) @ m.derivatives(x, 100.0, ENV)
        lost = (x[3] - 20.0) / m.p.R_tote_room_K_per_W
        assert stored == pytest.approx(100.0 + m.p.P_stir_W - lost)


def test_3node_energy_is_conserved():
    """Without evaporation or radiation, heat leaves the open bench only through two paths."""
    m = THREE(**LINEAR)
    for x in np.random.default_rng(0).uniform(15, 90, (20, 3)):
        stored = capacities(m.p) @ m.derivatives(x, 100.0, ENV)
        lost = (x[0] - 20) / m.p.R_plate_room_K_per_W + (x[1] - 20) / m.p.R_water_room_K_per_W
        assert stored == pytest.approx(100.0 + m.p.P_stir_W - lost)


@BOTH
def test_decay_to_room(cls):
    """Test 2: all states reach room and never undershoot (default k_evap, rh_surround = 1)."""
    start = {"T_plate": 60, "T_water": 55, "T_probe": 55, "T_tote": 35}
    init = InitialConditions.explicit({n: start[n] for n in cls.state_names}, 20.0)
    env = Env(T_room=20.0, stirrer_on=False)
    tr = run_open_loop(cls(), init, 0.0, 48 * 3600.0, env=env, record_dt=60)
    for name in cls.state_names:
        assert abs(tr[name][-1] - 20.0) < 0.05
        assert tr[name].min() >= 20.0 - 1e-6


@BOTH
@pytest.mark.parametrize("changes", [{}, NONLINEAR], ids=["default", "nonlinear"])
def test_steady_state(cls, changes):
    """Test 3: a steady start with the holding power stays put for 10 h."""
    m = cls(**changes)
    u = m.hold_power(50.0, 20.0)
    tr = run_open_loop(m, InitialConditions.steady(50.0, 20.0), u, 36000.0, record_dt=600)
    assert np.max(np.abs(tr["T_probe"] - 50.0)) < 1e-3
    np.testing.assert_allclose(m.derivatives(tr.final_state(), u, ENV), 0, atol=1e-9)


@BOTH
def test_rk4_matches_the_exact_linear_solution(cls):
    """Test 4: RK4 at 0.1 s matches expm propagation to 1e-6 °C over 2 h of a step."""
    m, solver = cls(**LINEAR), SOLVERS.get("rk4")(max_step_s=0.1)
    init = InitialConditions.explicit(dict.fromkeys(cls.state_names, 20.0), 20.0)
    tr = run_open_loop(m, init, 180.0, 7200.0, solver=solver, record_dt=7200)
    x_exact = exact(m, np.full(len(cls.state_names), 20.0), 180.0, 7200.0)
    np.testing.assert_allclose(tr.final_state(), x_exact, atol=1e-6)


def test_4node_order_of_magnitude_vs_data():
    """Test 5: heating rate after 12 min at 180 W and the slow time constant."""
    tr = run_open_loop("theoretical_4node", InitialConditions.rest(20.6), 180.0, 720.0)
    rate = tr["T_probe"][-1] - tr["T_probe"][-61]  # °C per minute
    assert 1.5 <= rate <= 2.6, rate
    A = FOUR(**LINEAR).linearize(np.full(4, 20.0), 20.0)[0]
    taus = np.sort(-1.0 / np.linalg.eigvals(A).real)
    # reference values from the guide: about 10 s, 160 s, 15 min, 2.3 h
    np.testing.assert_allclose(taus, [10, 161.5, 871.8, 8327.5], rtol=0.01)


@BOTH
def test_linearize_matches_small_changes(cls):
    m = cls(radiation="explicit", k_evap_W_per_kPa=1.0, rh_surround=0.6)
    x, T_room, h = np.array([70.0, 55.0, 54.0, 30.0])[: len(cls.state_names)], 21.0, 1e-5
    A, B, C, D = m.linearize(x, T_room)

    def f(x=x, u_W=50.0, T_room=T_room):
        return m.derivatives(x, u_W, Env(T_room))

    J = np.column_stack([(f(x + h * e) - f(x - h * e)) / (2 * h) for e in np.eye(len(x))])
    np.testing.assert_allclose(A, J, rtol=1e-6, atol=1e-9)
    np.testing.assert_allclose(B[:, 0], (f(u_W=51.0) - f(u_W=49.0)) / 2, rtol=1e-6, atol=1e-12)
    d_room = (f(T_room=T_room + h) - f(T_room=T_room - h)) / (2 * h)
    np.testing.assert_allclose(B[:, 1], d_room, rtol=1e-6, atol=1e-9)
    np.testing.assert_allclose(C, [np.eye(len(x))[2]], atol=1e-9)
    np.testing.assert_allclose(D, 0, atol=1e-12)


@BOTH
def test_rk4_matches_scipy_when_nonlinear(cls):
    m = cls(**NONLINEAR)
    x0 = np.full(len(cls.state_names), 20.0)
    init = InitialConditions.explicit(dict.fromkeys(cls.state_names, 20.0), 20.0)
    tr = run_open_loop(m, init, 180.0, 3600.0, record_dt=3600)
    x = scipy_states(m, x0, [(0.0, 180.0)], 3600.0, ENV)
    np.testing.assert_allclose(tr.final_state(), x, atol=1e-6)


def test_tote_limit_matches_3node():
    """A 4-node tote with almost no capacity or wall resistance is the open-bench 3-node model.

    These values are far outside the allowed range, so the engine is asked directly.
    """
    p = numbers(FOUR(**LINEAR).p) | {"R_tote_room_K_per_W": 1e-4, "C_tote_J_per_K": 1.0}
    A = bathsim_engine.Model("theoretical_4node", p).linearize([20.0] * 4, 20.0)[0]
    A3 = THREE(**LINEAR).linearize([20.0] * 3, 20.0)[0]
    # The tote follows the others at once, so it can be eliminated.
    reduced = A[:3, :3] - np.outer(A[:3, 3], A[3, :3]) / A[3, 3]
    np.testing.assert_allclose(reduced, A3, rtol=1e-3, atol=1e-6)


@BOTH
def test_net_evaporation_zero_at_equilibrium(cls):
    d = cls(k_evap_W_per_kPa=2.0).derivatives(
        [30.0] * len(cls.state_names), 0.0, Env(T_room=30.0, stirrer_on=False)
    )
    np.testing.assert_allclose(d, 0.0, atol=1e-15)


@pytest.mark.parametrize("R_tote_room", [0.05, 0.4, 0.52, 0.55, 1.0, 3.0])
def test_steady_state_exists_for_every_allowed_tote_resistance(R_tote_room):
    """The search for it must stay above -243 °C, where the evaporation formula breaks."""
    for changes in ({}, {"radiation": "explicit"}, {"k_evap_W_per_kPa": 3.0}):
        m = FOUR(R_tote_room_K_per_W=R_tote_room, **changes)
        for T in (25.0, 50.0, 80.0):
            x, u = m.steady_state(T, 20.0)
            assert x[2] == pytest.approx(T)
            np.testing.assert_allclose(m.derivatives(x, u, ENV), 0, atol=1e-9)


@pytest.mark.parametrize("name", MODELS.names())
def test_steady_states_exist_over_the_whole_allowed_range(name):
    rng, cls = np.random.default_rng(1), MODELS.get(name)
    for _ in range(300):
        values = {
            i.name: str(rng.choice(i.meta.choices))
            if i.kind == "option"
            else float(rng.uniform(i.meta.min, i.meta.max))
            for i in cls.Params().describe()
        }
        m, T_room = cls(**values), float(rng.uniform(5, 35))
        T = float(rng.uniform(25, 95))
        x, u = m.steady_state(T, T_room)
        assert m.outputs(x, T_room)["T_probe"] == pytest.approx(T)
        np.testing.assert_allclose(m.derivatives(x, u, Env(T_room)), 0, atol=1e-8)
