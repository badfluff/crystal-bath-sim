import numpy as np
import pytest

from bathsim import api
from bathsim.controllers.basic import BangBang, ConstantDuty
from bathsim.controllers.firmware_pid import FirmwarePID
from bathsim.core.controller import ControlContext
from bathsim.core.paramsets import default_param_set, find_param_set, load_param_set, save_param_set
from bathsim.core.registry import CONTROLLERS
from bathsim.core.sensor import Reading


def rms(a):
    return float(np.sqrt(np.mean(np.square(a))))


def ctx(measured, setpoint=50.0, t=0.0, dt=2.0, **kw):
    return ControlContext(t=t, dt=dt, setpoint=setpoint, measured=measured, **kw)


def hold(pid, T, n, dt=1.0, t0=0.0, setpoint=50.0):
    """Feed a constant temperature n times; return the last duty."""
    for i in range(n):
        out = pid.update(ctx(T, setpoint, t=t0 + (i + 1) * dt, dt=dt))
    return out


# ---- interface ---------------------------------------------------------------------------


def test_registered():
    assert {"bang_bang", "constant_duty", "firmware_pid"} <= set(CONTROLLERS.names())
    assert [e.name for e in api.list_controllers()] == CONTROLLERS.names()


def test_context_looks_ahead():
    assert ctx(20.0, setpoint=50.0).setpoint_at(1e6) == 50.0
    assert ctx(20.0, setpoint_at=lambda t: 60 - t).setpoint_at(5) == 55


# ---- simple controllers ------------------------------------------------------------------


def test_constant_duty():
    assert ConstantDuty(duty=0.3).update(ctx(99.0)) == 0.3


def test_bang_bang_hysteresis():
    c = BangBang(hysteresis_C=1.0)
    temps = [49.0, 49.9, 50.4, 50.5, 50.0, 49.6, 49.5, 49.4]
    assert [c.update(ctx(T)) for T in temps] == [1, 1, 1, 0, 0, 0, 0, 1]


def test_bang_bang_without_hysteresis():
    c = BangBang(hysteresis_C=0)
    assert [c.update(ctx(T)) for T in (49.99, 50.0, 49.99, 50.01)] == [1, 0, 1, 0]


# ---- firmware PID: behavior --------------------------------------------------------------


def test_pid_terms_by_hand():
    pid = FirmwarePID()
    # A 0.01 °C/s rise ending at 48 °C, seen through five readings.
    readings = tuple(Reading(t, t, 48 + 0.01 * (t - 4)) for t in range(5))
    duty = pid.update(ctx(48.0, t=4.0, dt=2.0, readings=readings))
    tel = pid.telemetry()
    assert tel["p_term"] == pytest.approx(0.05 * 2)
    assert tel["i_term"] == pytest.approx(0.0003 * 2 * 2)
    assert tel["d_term"] == pytest.approx(-15 * 0.01)
    assert duty == pytest.approx(max(0.1 + 0.0012 - 0.15, 0.0))


def test_falling_temperature_uses_its_own_gain():
    pid = FirmwarePID()
    readings = tuple(Reading(t, t, 50 - 0.01 * t) for t in range(5))
    pid.update(ctx(49.96, readings=readings))
    assert pid.telemetry()["d_term"] == pytest.approx(5 * 0.01)


def test_slope_forgets_readings_older_than_the_window():
    pid = FirmwarePID(deriv_window_s=10)
    for t in range(1, 101):
        T = 40 + 0.1 * min(t, 60)  # rises, then flat from t = 60
        pid.update(ctx(T, t=float(t), dt=1.0))
        if t == 60:
            assert pid.telemetry()["slope_C_per_s"] == pytest.approx(0.1)
    assert pid.telemetry()["slope_C_per_s"] == pytest.approx(0.0, abs=1e-12)


def test_integral_only_learns_inside_the_band():
    pid = FirmwarePID(integral_band_C=3)
    hold(pid, 46.0, 100)
    assert pid.telemetry()["i_term"] == 0.0
    hold(pid, 48.0, 100, t0=100)
    assert pid.telemetry()["i_term"] == pytest.approx(0.0003 * 2 * 100)


def test_integral_does_not_wind_up_at_full_power():
    pid = FirmwarePID(Kp=1.0)
    assert hold(pid, 48.0, 500) == 1.0
    assert pid.telemetry()["i_term"] == 0.0


def test_integral_does_not_move_further_below_zero_output():
    pid = FirmwarePID(Kp=1.0)
    pid.reset(initial_duty=0.15)
    assert hold(pid, 51.0, 500) == 0.0
    assert pid.telemetry()["i_term"] == 0.15


def test_reset_clears_memory_and_can_start_from_a_holding_duty():
    pid = FirmwarePID()
    hold(pid, 48.0, 200)
    pid.reset(initial_duty=0.14)
    assert pid.update(ctx(50.0)) == pytest.approx(0.14)
    pid.reset()
    assert pid.update(ctx(50.0)) == 0.0


# ---- firmware PID: against the real board ------------------------------------------------
# The logs begin with the board already running, but the PID computes no terms on its first
# call, so the first row is left out of the P comparison.


def test_reproduces_session_2(log_dir):
    """Same temperatures in, same duty out as the ESP32 logged, with all three terms."""
    run = api.load_log(log_dir / "session_2.csv")
    ps = find_param_set("firmware_pid", "session2_2026-07-15")
    out = api.replay_controller(FirmwarePID(ps.params), run)
    assert rms(out.duty - run.duty) < 0.003
    assert rms((out.telemetry["p_term"] - run.extras["pterm"])[1:]) < 0.0005
    assert rms(out.telemetry["i_term"] - run.extras["iterm"]) < 0.003
    # The board's 30 s of history before the log began is unknown.
    later = run.t_s > 40
    assert rms((out.telemetry["d_term"] - run.extras["dterm"])[later]) < 0.003


def test_reproduces_session_4_p_and_d(log_dir):
    """The default gains match session 4. (Its integral started before the log did.)"""
    run = api.load_log(log_dir / "session_4.csv")
    out = api.replay_controller(FirmwarePID(), run)
    later = run.t_s > 40
    assert rms((out.telemetry["p_term"] - run.extras["pterm"])[1:]) < 0.0005
    assert rms((out.telemetry["d_term"] - run.extras["dterm"])[later]) < 0.003


def test_replay_needs_a_target(log_dir):
    from dataclasses import replace

    run = replace(api.load_log(log_dir / "session_4.csv"), target_C=None)
    with pytest.raises(ValueError, match="target"):
        api.replay_controller(FirmwarePID(), run)


# ---- controller parameter sets -----------------------------------------------------------


def test_controller_param_set_round_trip(tmp_path):
    ps = find_param_set("firmware_pid", "session2_2026-07-15")
    assert ps.kind == "controller"
    back = load_param_set(save_param_set(ps, directory=tmp_path))
    assert back.params == ps.params and back.kind == "controller"
    d = default_param_set("firmware_pid", kind="controller")
    assert d.params == FirmwarePID.Params() and d.kind == "controller"
