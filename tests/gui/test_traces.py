"""What the plots draw, without a window."""

import numpy as np
import pytest
from helpers import ROOT

from bathsim import api
from bathsim.gui.traces import averaged, trace_of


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


def test_the_error_scale_skips_the_heat_up_only(recipe):
    result, trace = recipe
    line = trace.lines["error"]
    first = np.flatnonzero(line.matters)[0]
    assert abs(line.y[first]) <= 0.25 < abs(line.y[first - 1])
    assert not line.matters[:first].any()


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
