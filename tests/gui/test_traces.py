"""What the plots draw, without a window."""

from types import SimpleNamespace

import numpy as np
import pytest
from helpers import ROOT

from bathsim import api
from bathsim.gui.traces import close_to_target, held, trace_of, trace_of_log


@pytest.fixture(scope="module")
def recipe():
    scn = api.load_scenario(ROOT / "configs" / "scenarios" / "recipe.toml")
    result = api.simulate(scn.with_value("sim.record_dt_s", 10))
    return result, trace_of(result)


def test_the_target_rate_is_a_staircase(recipe):
    result, trace = recipe
    line = trace.targets["rate"]
    assert line.t_h[0] == 0 and line.t_h[-1] == pytest.approx(trace.end_h)
    assert (np.diff(line.t_h) >= 0).all()
    for phase in result.phases:
        middle = (phase.t_start_s + phase.t_end_s) / 7200
        rate = 0 if phase.kind == "step" else phase.rate_C_per_h
        assert np.interp(middle, line.t_h, line.y) == pytest.approx(rate)


def test_the_cooling_rate_covers_the_whole_run_but_not_a_whole_log(recipe):
    _, trace = recipe
    line = trace.lines["rate"]
    assert line.t_h[0] == 0 and line.t_h[-1] == pytest.approx(trace.end_h)
    assert (np.diff(line.t_h) > 0).all() and trace.rate_window_min == 3
    log = trace_of_log(api.load_log(ROOT / "data" / "logs" / "session_5.csv"))
    assert log.rate_window_min == 10
    assert log.lines["rate"].t_h[0] == pytest.approx(5 / 60)


def test_the_heat_up_ends_when_the_bath_is_close_to_its_target(recipe):
    result, trace = recipe
    line = trace.lines["error"]
    first = np.flatnonzero(line.after_heat_up)[0]
    step = line.t_h < result.phases[0].t_end_s / 3600
    assert (np.abs(line.y[step][first:]) <= 0.25).all() and abs(line.y[first - 1]) > 0.25
    assert not line.after_heat_up[:first].any() and line.after_heat_up[first:].all()


def test_the_heat_up_includes_swings_unless_they_never_end():
    t = np.arange(8.0)
    phases = (SimpleNamespace(kind="step", t_start_s=0, t_end_s=8),)
    swings = np.array([-9, 0.2, 3, 0.1, -1, 0.2, 0, 0.1])
    assert list(close_to_target(t, swings, phases)) == [False] * 5 + [True] * 3
    swings[-1] = 1
    assert list(close_to_target(t, swings, phases)) == [False] + [True] * 7
    assert close_to_target(t, 0 * t, phases).all()
    assert not close_to_target(t, 0 * t + 9, phases).any()


def test_a_run_too_short_for_a_rate_still_has_a_trace():
    scn = api.Scenario.from_dict(
        {
            "controller": {"name": "constant_duty"},
            "setpoint": {"kind": "constant", "T_C": 50},
            "sim": {"t_end_s": 60},
        }
    )
    trace = trace_of(api.simulate(scn))
    assert len(trace.lines["rate"].y) == 0 and np.isfinite(trace.lines["temperature"].y).all()


def test_a_held_signal_jumps_and_never_ramps():
    t, y = held(np.array([0.0, 2, 4]), np.array([1.0, 0, 0.5]), 6)
    assert t.tolist() == [0, 2, 2, 4, 4, 6] and y.tolist() == [1, 1, 0, 0, 0.5, 0.5]


def test_the_duty_is_what_the_controller_asked_for(recipe):
    result, trace = recipe
    line, decided = trace.line("duty"), result.decisions
    assert line.y[::2] == pytest.approx(100 * decided["duty"])
    assert line.t_h[::2] == pytest.approx(decided["t"] / 3600)
    assert (line.y[::2] == line.y[1::2]).all()


@pytest.mark.parametrize("decide_on", ["period", "reading"])
@pytest.mark.parametrize("controller", ["firmware_pid", "bang_bang"])
def test_the_relay_switches_as_in_the_engine(decide_on, controller):
    scn = api.Scenario.from_dict(
        {
            "controller": {"name": controller},
            "actuator": {"name": "slow_pwm", "period_s": 5},
            "setpoint": {"kind": "constant", "T_C": 30},
            "sim": {"t_end_s": 1800, "record_dt_s": 0.1, "decide_on": decide_on},
        }
    )
    result = api.simulate(scn)
    trace = trace_of(result)
    line = trace.line("relay")
    assert set(line.y) == {0, 100} and trace.relay_note == ""
    assert (np.diff(line.t_h) >= 0).all() and line.t_h[-1] == pytest.approx(trace.end_h)
    known = result.t > result.decisions["t"][0]
    # The value in force at a time is that of the last corner before it. Skip the jumps.
    t = result.t[known]
    corners = 3600 * line.t_h
    clear = np.abs(corners[np.clip(np.searchsorted(corners, t), 0, len(corners) - 1)] - t) > 1e-3
    clear &= np.abs(corners[np.clip(np.searchsorted(corners, t) - 1, 0, None)] - t) > 1e-3
    drawn = line.y[np.searchsorted(corners, t, "right") - 1]
    engine = result["u_cmd_W"][known] > 0
    assert clear.mean() > 0.8
    assert ((drawn > 0) == engine)[clear].all()


def test_a_log_has_a_duty_but_no_relay():
    log = api.load_log(ROOT / "data" / "logs" / "session_5.csv")
    trace = trace_of_log(log)
    assert trace.line("duty").y[::2] == pytest.approx(100 * log.duty, nan_ok=True)
    assert len(trace.line("relay").y) == 0 and trace.relay_note
