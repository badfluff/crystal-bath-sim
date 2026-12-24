"""The closed-loop runner, checked against the open-loop runner and against hand calculations."""

import math
from dataclasses import dataclass

import numpy as np
import pytest

from bathsim import api
from bathsim.actuators.heater import Averaged, SlowPWM
from bathsim.controllers.basic import ConstantDuty
from bathsim.controllers.firmware_pid import FirmwarePID
from bathsim.core.controller import Controller
from bathsim.core.model import Env, InitialConditions
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import ACTUATORS, CONTROLLERS, MODELS, SENSORS
from bathsim.core.signals import PiecewiseConstant
from bathsim.profiles.setpoints import Ramp, Step
from bathsim.sensors.ds18b20 import DS18B20
from bathsim.sensors.ideal import Ideal

REST = InitialConditions.rest(20.0)


@dataclass(frozen=True)
class PParams(ParamsBase):
    Kp: float = param(0.02, unit="1/°C", min=0, max=10, doc="gain")


class POnly(Controller):
    Params = PParams

    def update(self, ctx):
        return self.p.Kp * (ctx.setpoint - ctx.measured)


class Spy(Controller):
    """Records every context and cycles through duties, including out-of-range ones."""

    Params = PParams

    def reset(self, initial_duty=0.0):
        self.seen, self.initial_duty = [], initial_duty

    def update(self, ctx):
        self.seen.append(ctx)
        return (0.2, 1.5, -0.3, 0.7)[len(self.seen) % 4]


# ---- the plant is driven correctly -------------------------------------------------------


@pytest.mark.parametrize("model", ["empirical_sopdt", "theoretical_4node"])
def test_constant_duty_equals_open_loop(model):
    cl = api.run_closed_loop(model, ConstantDuty(duty=0.4), 50, REST, 3600)
    u = PiecewiseConstant([0.0, 0.75], [0.0, 72.0])  # the heater waits for the first reading
    ol = api.run_open_loop(model, REST, u, 3600)
    assert np.array_equal(cl.t, ol.t)
    assert np.abs(cl["T_probe"] - ol["T_probe"]).max() < 1e-7
    assert np.array_equal(cl["u_applied_W"], ol.u_applied_W)


def test_pwm_equals_open_loop_with_the_same_edges():
    cl = api.run_closed_loop(
        "empirical_sopdt", ConstantDuty(duty=0.3), 50, REST, 1200, actuator=SlowPWM(period_s=20)
    )
    starts = 0.75 + 20 * np.arange(60)
    times = np.concatenate([[0.0], np.column_stack([starts, starts + 6]).ravel()])
    u = PiecewiseConstant(times, [0.0, *([180.0, 0.0] * 60)])
    ol = api.run_open_loop("empirical_sopdt", REST, u, 1200)
    assert np.abs(cl["T_probe"] - ol["T_probe"]).max() < 1e-7


def test_room_temperature_change_reaches_the_plant():
    env = PiecewiseConstant([0.0, 600.3], [Env(20.0), Env(25.0)])
    cl = api.run_closed_loop("theoretical_1node", ConstantDuty(duty=0), 50, REST, 3600, env=env)
    ol = api.run_open_loop("theoretical_1node", REST, 0.0, 3600, env=env)
    assert np.abs(cl["T_probe"] - ol["T_probe"]).max() < 1e-9
    assert cl["T_room"][[600, 601]].tolist() == [20.0, 25.0]


# ---- the loop is closed correctly --------------------------------------------------------


def test_matches_the_exact_difference_equation():
    """A P controller on the 1-node model is T[k+1] = a·T[k] + b·u[k], solved by hand."""
    P, Kp = 20.0, 0.02
    r = api.run_closed_loop(
        "theoretical_1node", POnly(Kp=Kp), 50, REST, 2000, sensor=Ideal(sample_period_s=P),
        actuator=Averaged(period_s=P), record_dt=P,
    )  # fmt: skip
    p = MODELS.get("theoretical_1node").Params()
    R = p.R_water_room_K_per_W
    a = math.exp(-P / p.tau_s)
    T = [20.0]
    for _ in range(100):
        duty = min(max(Kp * (50 - T[-1]), 0), 1)
        T.append(20 + a * (T[-1] - 20) + R * (1 - a) * 180 * duty)
    assert np.abs(r["T_probe"] - T).max() < 1e-8


def test_proportional_control_settles_at_the_predicted_offset():
    r = api.run_closed_loop(
        "theoretical_1node", POnly(Kp=0.02), 50, REST, 6 * 3600, sensor="ideal", record_dt=60
    )
    L = 0.02 * 180 * MODELS.get("theoretical_1node").Params().R_water_room_K_per_W
    assert 50 - r["T_probe"][-1] == pytest.approx((50 - 20) / (1 + L), abs=1e-3)


def test_steady_start_stays_put():
    init = InitialConditions.steady(50.0, 20.0)
    r = api.run_closed_loop("empirical_sopdt", "firmware_pid", 50, init, 3600)
    assert np.abs(r["T_probe"] - 50).max() < 1e-6


# ---- timing ------------------------------------------------------------------------------


def test_one_decision_per_period_and_every_reading_delivered_once():
    spy = Spy()
    r = api.run_closed_loop(
        "empirical_sopdt", spy, 50, REST, 100, actuator=Averaged(period_s=10), record_dt=0.5
    )
    t = [c.t for c in spy.seen]
    assert t == pytest.approx([0.75 + 10 * k for k in range(10)])
    assert all(c.dt == 10 for c in spy.seen)
    # Readings keep arriving, but the heater command changes only at the period starts.
    assert len(r.readings["t_ready"]) == 122
    changes = r.t[1:][np.diff(r["u_cmd_W"]) != 0]
    assert changes == pytest.approx([math.ceil(2 * x) / 2 for x in t])
    # Each decision sees everything that became ready since the last one, and nothing newer.
    got = [x.t_ready for c in spy.seen for x in c.readings]
    assert got == pytest.approx(r.readings["t_ready"][: len(got)])
    for c in spy.seen:
        assert c.readings[-1].t_ready <= c.t + 1e-9 < c.readings[-1].t_ready + 0.82
        assert c.measured == c.readings[-1].T_C


def test_readings_describe_the_probe_when_they_were_sampled():
    r = api.run_closed_loop(
        "theoretical_1node", ConstantDuty(duty=1), 50, REST, 300,
        sensor=DS18B20(sample_period_s=1, conversion_s=0.75, resolution_C=0),
    )  # fmt: skip
    k = r.readings["t_sample"].astype(int)
    assert r.readings["T_C"] == pytest.approx(r["T_probe"][k], abs=1e-9)
    assert r.readings["t_ready"] - r.readings["t_sample"] == pytest.approx(0.75)


def test_deciding_at_every_reading():
    spy = Spy()
    r = api.run_closed_loop("empirical_sopdt", spy, 50, REST, 60, decide_on="reading")
    assert np.array_equal(r.decisions["t"], r.readings["t_ready"])
    assert spy.seen[0].dt == 0  # like the firmware's first call
    assert [c.dt for c in spy.seen[1:]] == pytest.approx([0.82] * (len(spy.seen) - 1))


def test_period_shorter_than_the_sensor_gives_empty_readings():
    spy = Spy()
    api.run_closed_loop("empirical_sopdt", spy, 50, REST, 20, actuator=Averaged(period_s=0.2))
    assert any(c.readings == () for c in spy.seen)
    assert sum(len(c.readings) for c in spy.seen) == 24


def test_averaged_and_pwm_deliver_the_same_energy():
    """Record finely and add up the commanded power over whole periods."""
    totals = []
    for act in (Averaged(period_s=10), SlowPWM(period_s=10)):
        r = api.run_closed_loop(
            "empirical_sopdt", ConstantDuty(duty=0.35), 50, REST, 101,
            sensor="ideal", actuator=act, record_dt=0.05,
        )  # fmt: skip
        totals.append(r["u_cmd_W"][r.t < 100 - 1e-6].sum() * 0.05)
    assert totals == pytest.approx([0.35 * 180 * 100] * 2, rel=1e-6)


# ---- limits, setpoints, bookkeeping ------------------------------------------------------


def test_duty_is_limited_and_the_raw_value_kept():
    r = api.run_closed_loop("empirical_sopdt", Spy(), 50, REST, 60)
    assert set(r.decisions["duty_raw"]) == {0.2, 1.5, -0.3, 0.7}
    assert set(r.decisions["duty"]) == {0.2, 1.0, 0.0, 0.7}


def test_controller_sees_the_setpoint_and_its_future():
    spy, ramp = Spy(), Ramp(from_C=50, to_C=40, rate_C_per_h=60)
    r = api.run_closed_loop("empirical_sopdt", spy, ramp, REST, 60)
    c = spy.seen[10]
    assert c.setpoint == ramp.value(c.t)
    assert c.setpoint_at(c.t + 300) == ramp.value(c.t + 300)
    assert r["setpoint"] == pytest.approx([ramp.value(t) for t in r.t])


def test_values_before_the_first_reading():
    r = api.run_closed_loop("empirical_sopdt", FirmwarePID(), Step(at_s=5), REST, 10)
    assert math.isnan(r["measured"][0]) and r["measured"][1] == 20.0
    assert r["duty"][0] == 0 and math.isnan(r["p_term"][0])
    # Decisions fall at 0.75, 2.75, 4.75 and 6.75 s, so the 5 s step is first acted on at 6.75 s.
    assert r["duty"][6] == 0 and r["duty"][7] > 0


def test_steady_start_hands_over_the_holding_duty():
    spy = Spy()
    init = InitialConditions.steady(50.0, 20.0)
    r = api.run_closed_loop("empirical_sopdt", spy, 50, init, 10)
    assert spy.initial_duty == pytest.approx(30 / 1.278 / 180)
    assert r["duty"][0] == spy.initial_duty


def test_same_seed_same_run():
    def go(seed):
        s = DS18B20(noise_std_C=0.05)
        return api.run_closed_loop("empirical_sopdt", "firmware_pid", 50, REST, 600, sensor=s,
                                   seed=seed)["T_probe"]  # fmt: skip

    assert np.array_equal(go(1), go(1))
    assert not np.array_equal(go(1), go(2))


def test_to_csv(tmp_path):
    r = api.run_closed_loop("empirical_sopdt", "firmware_pid", 50, REST, 10)
    lines = r.to_csv(tmp_path / "run.csv").read_text().splitlines()
    assert lines[0].startswith("t,T_probe") and len(lines) == 12


@pytest.mark.parametrize("kw", [{"t_end": 0.5}, {"decide_on": "sometimes"}, {"record_dt": 0}])
def test_bad_arguments(kw):
    args = {"t_end": 10, **kw}
    with pytest.raises(ValueError):
        api.run_closed_loop("empirical_sopdt", "firmware_pid", 50, REST, **args)


def test_non_finite_duty_is_an_error():
    class Broken(POnly):
        def update(self, ctx):
            return math.nan

    with pytest.raises(ValueError, match="Broken returned nan"):
        api.run_closed_loop("empirical_sopdt", Broken(), 50, REST, 10)


@pytest.mark.parametrize("model", MODELS.names())
def test_every_combination_runs(model):
    for c in CONTROLLERS.names():
        for a in ACTUATORS.names():
            for s in SENSORS.names():
                r = api.run_closed_loop(model, c, 50, REST, 60, actuator=a, sensor=s)
                assert np.all(np.isfinite(r["T_probe"])), (c, a, s)
