"""A model against a log of the real bath."""

from dataclasses import replace

import numpy as np
import pytest

from bathsim import api

SCN = api.Scenario.from_dict(
    {"controller": {"name": "firmware_pid"}, "setpoint": {"kind": "constant", "T_C": 50}}
)


def made_up(start=21.0, room=21.0, model="empirical_sopdt"):
    """A log that the model itself could have written."""
    t = np.arange(0, 3601.0, 2.0)
    duty = np.where(t < 1200, 0.8, 0.1)
    init = (
        api.InitialConditions.rest(room)
        if start == room
        else api.InitialConditions.steady(start, room)
    )
    power = api.PiecewiseConstant(t, 180 * duty)
    run = api.run_open_loop(model, init, power, t[-1], record_dt=2.0)
    return api.MeasuredRun("made_up", t, run["T_probe"], np.full(len(t), 50.0), duty)


@pytest.mark.parametrize("start", [21.0, 40.0])
def test_a_model_fits_its_own_log(start):
    found = api.compare_with_log(SCN, made_up(start), T_room=21.0)
    assert found.rms_C < 1e-6 and abs(found.worst_C) < 1e-6


def test_the_sign_and_the_heater_power():
    weaker = SCN.with_value("actuator.P_rated_W", 90)
    found = api.compare_with_log(weaker, made_up(), T_room=21.0)
    assert found.worst_C < -5 and found.rms_C > 1  # half the power: the model stays colder


def test_predicts_session_5(log_dir):
    """The model was fitted to this one, so it has to come out well."""
    found = api.compare_with_log(SCN, api.load_log(log_dir / "session_5.csv"), T_room=20.6)
    assert found.rms_C < 0.1


def test_uneven_readings_dont_count_more():
    log = made_up()
    off = replace(log, T_C=log.T_C + np.where(log.t_s < 1800, 1.0, 0.0))
    few = (log.t_s >= 1800) | (np.arange(len(log.t_s)) % 10 == 0)
    thin = replace(off, t_s=off.t_s[few], T_C=off.T_C[few], duty=off.duty[few], target_C=None)
    a = api.compare_with_log(SCN, off, 21.0).rms_C
    assert api.compare_with_log(SCN, thin, 21.0).rms_C == pytest.approx(a, rel=0.05)


def test_failed_readings_and_a_target_of_zero_are_dropped():
    log = made_up()
    T, target = log.T_C.copy(), log.target_C.copy()
    T[[0, 5]] = 0, np.nan
    target[:10] = 0
    clean = api.clean_log(replace(log, T_C=T, target_C=target))
    assert len(clean.t_s) == len(log.t_s) - 2 and clean.t_s[0] == 0
    assert np.isnan(clean.target_C[:8]).all() and clean.target_C[8] == 50


def test_logs_that_dont_work():
    with pytest.raises(ValueError, match="no heater duty"):
        api.compare_with_log(SCN, replace(made_up(), duty=None), 21.0)
    with pytest.raises(ValueError, match="no usable"):
        api.clean_log(replace(made_up(), T_C=np.zeros(1801)))
    bad = SCN.with_value("model.params", {"K_K_per_W": -1})
    with pytest.raises(api.ValidationError):
        api.compare_with_log(bad, made_up(), 21.0)


def test_a_cut_off_last_line(tmp_path):
    path = tmp_path / "log.csv"
    path.write_text(
        "timestamp,temperature,target\n"
        "2026-07-15T22:00:00Z,21,50\n2026-07-15T22:00:01Z,22,50\n2026-07-15T22:00:02Z\n"
    )
    assert len(api.clean_log(api.load_log(path)).t_s) == 2
