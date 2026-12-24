from dataclasses import dataclass

import numpy as np
import pytest

from bathsim.core.model import ContinuousModel, Env, InitialConditions
from bathsim.core.openloop import run_open_loop, standard_input
from bathsim.core.params import ParamsBase, param
from bathsim.core.signals import PiecewiseConstant
from bathsim.models.theoretical_1node import Theoretical1NodeParams, exact_response

P = Theoretical1NodeParams()


def test_constant_input_matches_exact():
    tr = run_open_loop("theoretical_1node", InitialConditions.rest(20.0), 150.0, 7200.0)
    assert tr.t[0] == 0 and tr.t[-1] == 7200 and len(tr.t) == 7201
    np.testing.assert_allclose(tr["T_probe"], exact_response(tr.t, 20, 150, 20, P), atol=1e-7)
    assert tr.meta["param_set"] == "theoretical_1node__default"
    assert tr.meta["solver"].startswith("rk4")
    assert np.all(tr.u_cmd_W == 150.0) and np.all(tr.u_applied_W == 150.0)


def test_standard_input_piecewise_exact():
    tr = run_open_loop("theoretical_1node", InitialConditions.rest(20.0), standard_input(), 7200.0)
    T1200 = exact_response(1200.0, 20, 180, 20, P)
    expected = np.where(
        tr.t <= 1200,
        exact_response(tr.t, 20, 180, 20, P),
        exact_response(np.maximum(tr.t - 1200, 0), T1200, 0, 20, P),
    )
    np.testing.assert_allclose(tr["T_probe"], expected, atol=1e-7)
    assert tr.u_cmd_W[1199] == 180 and tr.u_cmd_W[1200] == 0


def test_record_grid_includes_t_end():
    tr = run_open_loop("theoretical_1node", InitialConditions.rest(20.0), 0.0, 10.5, record_dt=2)
    np.testing.assert_allclose(tr.t, [0, 2, 4, 6, 8, 10, 10.5])


def test_input_changes_off_record_grid_are_exact():
    u = PiecewiseConstant([0.0, 100.3], [100.0, 0.0])
    tr = run_open_loop("theoretical_1node", InitialConditions.rest(20.0), u, 300.0, record_dt=50)
    T_switch = exact_response(100.3, 20, 100, 20, P)
    assert tr["T_probe"][-1] == pytest.approx(
        exact_response(300 - 100.3, T_switch, 0, 20, P), abs=1e-9
    )


def test_env_step():
    env = PiecewiseConstant([0.0, 500.0], [Env(T_room=20.0), Env(T_room=30.0)])
    tr = run_open_loop(
        "theoretical_1node", InitialConditions.rest(20.0), 0.0, 1000.0, env=env, record_dt=100
    )
    expected = exact_response(500.0, 20.0, 0.0, 30.0, P)
    assert tr["T_probe"][-1] == pytest.approx(expected, abs=1e-9)
    assert tr.T_room.tolist()[:5] == [20.0] * 5 and tr.T_room[-1] == 30.0


def test_explicit_solver_and_params():
    p = P.replace(R_water_room_K_per_W=2.0)
    tr = run_open_loop(
        "theoretical_1node",
        InitialConditions.explicit({"T_water": 40.0}, 20.0),
        0.0,
        600.0,
        params=p,
        solver="scipy",
    )
    assert tr["T_probe"][-1] == pytest.approx(exact_response(600, 40, 0, 20, p), abs=1e-7)
    assert tr.meta["param_set"] == "custom"


def test_trajectory_access_and_csv(tmp_path):
    tr = run_open_loop("theoretical_1node", InitialConditions.rest(20.0), 50.0, 10.0)
    assert set(tr.signal_names()) >= {"t", "T_probe", "T_water", "P_loss_W", "u_cmd_W"}
    with pytest.raises(KeyError):
        tr["nope"]
    path = tr.to_csv(tmp_path / "run.csv")
    header = path.read_text().splitlines()[0]
    assert header.startswith("t,u_cmd_W,u_applied_W,T_room,T_probe")
    assert tr.final_state().shape == (1,)


def test_missing_env_input_rejected():
    class NeedsTote(ContinuousModel):
        Params = Theoretical1NodeParams
        state_names = ("x",)
        output_names = ("T_probe",)
        env_inputs = ("T_room", "T_tote_measured")

        def derivatives(self, t, x, u, env, p):
            return np.zeros(1)

        def outputs(self, x, env, p):
            return {"T_probe": 0.0}

        def initial_state(self, p, init):
            return np.zeros(1)

    with pytest.raises(ValueError, match="T_tote_measured"):
        run_open_loop(NeedsTote(), InitialConditions.rest(20), 0.0, 10.0)


# ---- delay handling --------------------------------------------------------------------


@dataclass(frozen=True)
class LagParams(ParamsBase):
    tau1_s: float = param(50, unit="s", min=1, max=1000, doc="lag")
    theta_s: float = param(7.5, unit="s", min=0, max=600, doc="delay")


class DelayedLag(ContinuousModel):
    Params = LagParams
    state_names = ("x1",)
    output_names = ("T_probe",)

    def input_delay_s(self, p):
        return p.theta_s

    def derivatives(self, t, x, u_heater_W, env, p):
        return np.array([(u_heater_W - x[0]) / p.tau1_s])

    def outputs(self, x, env, p):
        return {"T_probe": env.T_room + float(x[0])}

    def initial_state(self, p, init):
        return np.zeros(1)


def test_delay_applied_exactly():
    p = LagParams()
    tr = run_open_loop(
        DelayedLag(), InitialConditions.rest(20.0), 10.0, 100.0, params=p, record_dt=0.5
    )
    before = tr.t <= p.theta_s
    assert np.all(tr["T_probe"][before] == 20.0)
    after = ~before
    exact = 20.0 + 10.0 * (1 - np.exp(-(tr.t[after] - p.theta_s) / p.tau1_s))
    np.testing.assert_allclose(tr["T_probe"][after], exact, atol=1e-8)
    assert tr.u_applied_W[0] == 0.0 and tr.u_applied_W[-1] == 10.0
    assert tr.meta["input_delay_s"] == 7.5


def test_delay_uses_u_before_start():
    p = LagParams()
    init = InitialConditions.rest(20.0, u_before_start_W=10.0)

    # Start in steady state for 10 W (x1 = 10) and switch the command off at t=0.
    class Hot(DelayedLag):
        def initial_state(self, p, init):
            return np.array([10.0])

    tr = run_open_loop(Hot(), init, 0.0, 50.0, params=p, record_dt=0.5)
    assert np.allclose(tr["T_probe"][tr.t <= 7.5], 30.0)
    assert tr["T_probe"][-1] < 30.0
