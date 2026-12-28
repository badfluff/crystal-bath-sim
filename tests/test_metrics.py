"""Metrics checked on signals whose scores are known, then on simulated controllers."""

import csv
import math

import numpy as np
import pytest

from bathsim import api
from bathsim.__main__ import main
from bathsim.core.metrics import METRICS, count_reversals, moving_average, sliding_slope
from bathsim.core.setpoint import Phase
from bathsim.profiles.recipe import HoldSegment, RampSegment, Recipe, StepSegment
from bathsim.profiles.setpoints import Constant, Ramp

H = 3600.0
RAMP = Phase("ramp", 0, 10 * H, 50, 45)
HOLD = Phase("hold", 0, 4 * H, 50, 50)
STEP = Phase("step", 0, 4 * H, 50, 50)


def score(phase, error, dt=1.0, **kw):
    """Score a bath that is off its target by ``error(t)``."""
    t = np.arange(phase.t_start_s, phase.t_end_s + dt / 2, dt)
    target = phase.T_start_C + phase.rate_C_per_h * (t - phase.t_start_s) / H
    return api.score_phase(phase, t, target + error(t), target, **kw)


# ---- ramps -------------------------------------------------------------------------------


def test_perfect_ramp_scores_zero():
    m = score(RAMP, lambda t: 0 * t)
    assert m["reversals"] == 0
    assert all(abs(v) < 1e-6 for v in m.values())


def test_constant_lag_is_not_ripple_or_rate_error():
    m = score(RAMP, lambda t: 0.3 + 0 * t)
    assert m["mean_error_C"] == pytest.approx(0.3)
    assert m["ripple_pp_C"] < 1e-9 and m["rate_error_worst_C_per_h"] < 1e-6


def test_wrong_rate_is_a_rate_error():
    m = score(RAMP, lambda t: -0.1 * t / H)  # cools at 0.6 instead of 0.5 °C/h
    for name in ("rate_error_rms_C_per_h", "rate_error_worst_C_per_h"):
        assert m[name] == pytest.approx(0.1, abs=1e-6)
    assert m["rate_error_long_rms_C_per_h"] == pytest.approx(0.1, abs=1e-6)


def test_swing_shows_in_the_short_window_and_hides_in_the_long_one():
    A, period = 0.5, 1800.0
    m = score(RAMP, lambda t: A * np.sin(2 * np.pi * t / period))
    assert m["ripple_rms_C"] == pytest.approx(A / math.sqrt(2), rel=0.01)
    assert m["ripple_pp_C"] == pytest.approx(2 * A, rel=0.05)  # the line fit tilts it a little
    # Fitting a line over a window of width w scales a sine's slope by a known factor.
    x = math.pi * 180 / period
    peak = A * 2 * math.pi / period * H * 3 * (math.sin(x) - x * math.cos(x)) / x**3
    assert m["rate_error_worst_C_per_h"] == pytest.approx(peak, rel=0.01)
    assert m["rate_error_long_rms_C_per_h"] < 0.15 * m["rate_error_rms_C_per_h"]
    assert m["reversals"] == 21  # 20 swings; it climbs first thing and out of every dip


def test_readings_are_scored_over_the_longer_window():
    def swing(t):
        return 0.5 * np.sin(2 * np.pi * t / 1800)

    worst = "rate_error_worst_C_per_h"
    o = api.MetricOptions()
    same = api.MetricOptions(rate_window_min=o.sensor_rate_window_min)
    readings = score(RAMP, swing, readings=True)[worst]
    assert readings == score(RAMP, swing, options=same)[worst]
    assert readings < 0.95 * score(RAMP, swing)[worst]
    assert "over 3 min" in api.score_label(worst, o)
    assert "over 10 min" in api.score_label(worst, o, "measured")


def test_trouble_at_the_start_is_scored_separately():
    m = score(RAMP, lambda t: 0.3 * np.exp(-t / 300))
    assert m["rate_error_worst_C_per_h"] > 1
    assert m["rate_error_worst_after_start_C_per_h"] < 1e-3


@pytest.mark.parametrize("direction", [1, -1])
def test_one_bump_is_one_reversal_in_either_direction(direction):
    phase = Phase("ramp", 0, 10 * H, 50, 50 - 5 * direction)
    m = score(phase, lambda t: direction * 0.4 * np.exp(-(((t - 5 * H) / 60) ** 2)))
    assert m["reversals"] == 1
    assert 0.35 < m["largest_reversal_C"] < 0.4


def test_reversal_counting():
    assert count_reversals(np.array([5, 4, 4.04, 3]), 0.05) == 0
    assert count_reversals(np.array([5, 4, 4.2, 4.18, 4.3, 3, 3.1]), 0.05) == 2


def test_sensor_effects_are_not_blamed_on_the_controller():
    """A perfect ramp seen through the DS18B20 (values from the Stage 3 plan)."""
    t = np.arange(0, 10 * H, 0.82)
    target = 50 - 0.5 * t / H
    for noise in (0, 0.02, 0.05):
        T = target + np.random.default_rng(1).normal(0, noise, len(t))
        T = np.floor(T / 0.0625 + 0.5) * 0.0625
        m = api.score_phase(RAMP, t, T, target, readings=True)
        assert m["reversals"] == 0
        assert m["rate_error_rms_C_per_h"] < 0.06
        assert m["rate_error_long_rms_C_per_h"] < 0.01


# ---- steps and holds ---------------------------------------------------------------------


def test_overshoot_and_settling_time():
    def approach(t):  # 20 °C to 52, down to 50 at 2 h
        return np.interp(t, [0, H, 2 * H], [-30, 2, 0])

    m = score(STEP, approach)
    assert m["overshoot_C"] == pytest.approx(2)
    assert m["settling_h"] == pytest.approx(2 - 0.25 / 2, abs=1e-3)
    assert m["steady_error_C"] == 0 and "ripple_rms_C" not in m
    down = score(STEP, lambda t: -approach(t))
    assert down["overshoot_C"] == pytest.approx(2)


def test_never_settling_is_infinite_and_settled_from_the_start_is_zero():
    assert score(STEP, lambda t: np.sin(t / 100))["settling_h"] == math.inf
    assert score(STEP, lambda t: 0.1 + 0 * t)["settling_h"] == 0


def test_hold_ignores_drift_in_the_ripple():
    m = score(HOLD, lambda t: 0.1 * t / H)
    assert m["ripple_pp_C"] < 1e-9 and m["steady_error_C"] == pytest.approx(0.35, abs=1e-3)


# ---- building blocks ---------------------------------------------------------------------


def test_sliding_slope_matches_polyfit_on_uneven_samples():
    rng = np.random.default_rng(0)
    t = 2e5 + np.cumsum(rng.uniform(0.5, 1.5, 3000))
    y = 50 + np.cumsum(rng.normal(0, 0.01, 3000))
    slope, start = sliding_slope(t, y, 600)
    for k in (0, 777, len(slope) - 1):
        w = (t >= start[k]) & (t <= start[k] + 600)
        assert slope[k] == pytest.approx(np.polyfit(t[w] - start[k], y[w], 1)[0] * H, abs=1e-6)
    assert start[-1] + 600 <= t[-1]


def test_too_few_samples_gives_no_score():
    m = score(Phase("ramp", 0, H, 50, 49.5), lambda t: 0 * t, dt=300)
    assert math.isnan(m["rate_error_rms_C_per_h"]) and not math.isnan(m["rms_error_C"])
    short = score(Phase("ramp", 0, 150, 50, 49.9), lambda t: 0 * t)
    assert math.isnan(short["rate_error_worst_C_per_h"])


def test_moving_average():
    t = np.arange(10.0)
    assert moving_average(t, t, 4).tolist() == [2.5, 3.5, 4.5, 5.5, 6.5, 7.5]
    assert moving_average(t, t, 0) is t


# ---- phases ------------------------------------------------------------------------------


def test_recipe_phases():
    r = Recipe([StepSegment(55, 3), RampSegment(35, 0.5), HoldSegment(6)])
    p = r.phases(r.end_s)
    assert [x.kind for x in p] == ["step", "ramp", "hold"]
    assert p[1].rate_C_per_h == pytest.approx(-0.5) and p[2].t_end_s == 49 * H
    cut = r.phases(4 * H)
    assert len(cut) == 2 and cut[1].T_end_C == pytest.approx(54.5)
    assert [x.kind for x in r.phases(60 * H)] == ["step", "ramp", "hold", "hold"]
    assert "ramp from 55 to 35 °C at -0.5 °C/h, 3 to 43 h" in str(p[1])


def test_other_phases():
    assert [p.kind for p in Constant().phases(H)] == ["step"]
    assert [p.kind for p in Ramp(start_s=0).phases(H)] == ["ramp"]
    points = api.SETPOINTS.get("points")
    curve = {"t_h": [0, 1, 2, 3, 4, 4, 5], "T_C": [50, 50, 49, 46, 47, 30, 30]}
    sp, _ = points.from_spec(curve)
    assert [p.kind for p in sp.phases(5 * H)] == ["step", "ramp", "ramp", "step"]
    assert sp.phases(5 * H)[1].T_end_C == pytest.approx(46)


def test_target_lookup_for_arrays_matches_single_times():
    r = Recipe([StepSegment(55, 1), RampSegment(50, 5), StepSegment(40, 1)])
    t = np.linspace(-10, 4 * H, 999)
    assert r.table.values(t) == pytest.approx([r.value(x) for x in t], abs=1e-12)


# ---- whole runs --------------------------------------------------------------------------


def run(model, Ki):
    pid = api.CONTROLLERS.get("firmware_pid")(Ki=Ki)
    recipe = Recipe([StepSegment(55, 2.5), RampSegment(54, 0.5)])
    init = api.InitialConditions.rest(20.6)
    return api.run_closed_loop(model, pid, recipe, init, recipe.end_s, record_dt=10)


@pytest.mark.parametrize("model", ["empirical_sopdt", "empirical_fopdt", "theoretical_4node"])
def test_metrics_prefer_the_gentler_integral_on_every_model(model):
    c = api.compare({"default": run(model, 0.0003), "gentle": run(model, 0.00002)})
    for phase, name in [(0, "overshoot_C"), (1, "rate_error_rms_C_per_h"), (1, "ripple_rms_C")]:
        v = c.get(phase, name)
        assert v["default"] > 2 * v["gentle"], name
    assert c.get(0, "settling_h")["gentle"] < 2.5
    text = str(c)
    assert "default" in text and "gentle" in text and "Rate error over 3 min, RMS" in text


def test_scores_of_a_run():
    init = api.InitialConditions.steady(50, 20.6)
    r = api.run_closed_loop("empirical_sopdt", "constant_duty", 50, init, 600)
    m = r.metrics()
    duty = r["duty"][-1] * 100
    assert m.get(0, "duty_mean") == pytest.approx(duty) and m.get(0, "duty_at_zero") == 0
    assert math.isnan(m.get(0, "reversals")) and math.isnan(m.get(0, "duty_mean", "measured"))
    assert set(m.scores[0].names()) <= set(METRICS)
    with pytest.raises(KeyError, match="no metric"):
        m.get(0, "speed")
    options = api.MetricOptions(settle_band_C=10)
    assert r.metrics(options).options.settle_band_C == 10


def test_runs_with_different_phases_cannot_be_compared():
    init = api.InitialConditions.rest(20)
    a = api.run_closed_loop("empirical_fopdt", "bang_bang", 50, init, 60)
    b = api.run_closed_loop("empirical_fopdt", "bang_bang", Ramp(), init, 60)
    with pytest.raises(ValueError, match="different phases"):
        api.compare({"a": a, "b": b})
    with pytest.raises(ValueError, match="at least one"):
        api.compare({})


def test_cli_prints_and_saves_metrics(tmp_path, capsys):
    path = tmp_path / "s.toml"
    path.write_text(
        '[controller]\nname = "bang_bang"\n[setpoint]\nkind = "constant"\n[sim]\nt_end_s = 600\n'
    )
    assert main(["run", str(path), "--out", str(tmp_path)]) == 0
    assert "Overshoot" in capsys.readouterr().out
    rows = list(csv.DictReader((tmp_path / "s_metrics.csv").open()))
    settling = {r["signal"]: r["value"] for r in rows if r["metric"] == "settling_h"}
    assert settling == {"true": "inf", "measured": "inf"}


def test_cooling_rate_is_centered():
    t = np.arange(0, 7200, 10.0)
    T = 50 - 0.5 * t / 3600
    when, rate = api.cooling_rate(t, T, 10)
    assert when[0] == 300 and when[-1] == t[-1] - 300
    assert rate == pytest.approx(-0.5)


def test_cooling_rate_to_the_ends_is_right_for_a_bend():
    t = np.append(np.arange(0, 7200, 10.0), 7195.0)
    h = t / 3600
    T = 50 - 0.5 * h + 3 * h**2
    middle, short = api.cooling_rate(t, T)
    when, rate = api.cooling_rate(t, T, to_the_ends=True)
    assert when[0] == 0 and when[-1] == t[-1] and (np.diff(when) > 0).all()
    assert rate == pytest.approx(-0.5 + 6 * when / 3600, abs=0.02)
    inside = np.isin(when, middle)
    assert inside.sum() == len(middle) and (rate[inside] == short).all()
