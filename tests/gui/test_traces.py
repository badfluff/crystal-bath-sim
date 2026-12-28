"""What the plots draw, without a window."""

from types import SimpleNamespace

import numpy as np
import pytest
from helpers import ROOT

from bathsim import api
from bathsim.gui.traces import averaged, close_to_target, trace_of, trace_of_log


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


def test_averaging_ignores_missing_values_and_keeps_a_constant():
    t = np.arange(10.0)
    y = np.full(10, 3.0)
    y[0] = np.nan
    assert averaged(t, y, 4) == pytest.approx(np.full(10, 3.0))
    assert averaged(t, t, 2)[1:-1] == pytest.approx(t[1:-1])
