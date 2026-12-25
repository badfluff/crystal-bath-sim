"""What the sensors report and when, and when the heaters switch."""

import numpy as np
import pytest
from helpers import own_controller

from bathsim import api
from bathsim.core import closedloop
from bathsim.core.issues import ValidationError
from bathsim.core.registry import ACTUATORS, SENSORS

DS18B20, Ideal = SENSORS.get("ds18b20"), SENSORS.get("ideal")
Averaged, SlowPWM = ACTUATORS.get("averaged"), ACTUATORS.get("slow_pwm")


def readings(sensor, t_end=300.0, T_room=20.0, controller="constant_duty", **kw):
    """The readings of a run, and the true temperature at each sample time."""
    period = sensor.p.sample_period_s
    r = api.run_closed_loop(
        "theoretical_1node", controller, 50, api.InitialConditions.rest(T_room), t_end,
        sensor=sensor, record_dt=period, **kw,
    )  # fmt: skip
    return r.readings, r["T_probe"][: len(r.readings["T_C"])]


# ---- sensors -----------------------------------------------------------------------------


def test_ds18b20_rounds_to_the_nearest_step():
    r, T = readings(DS18B20(), 3600.0)
    assert np.ptp(T) > 10
    assert np.all(np.abs(r["T_C"] - T) <= 0.03125 + 1e-9)
    assert np.all(r["T_C"] / 0.0625 == np.round(r["T_C"] / 0.0625))


@pytest.mark.parametrize(
    ("T", "shown"), [(50.0, 50.0), (50.03, 50.0), (50.04, 50.0625), (-0.04, -0.0625)]
)
def test_ds18b20_rounding_by_hand(T, shown):
    off = api.CONTROLLERS.get("constant_duty")(duty=0)
    r, _ = readings(DS18B20(), 10.0, T, off)
    assert set(r["T_C"]) == {shown}


def test_rounding_can_be_turned_off():
    r, T = readings(DS18B20(resolution_C=0))
    assert r["T_C"] == pytest.approx(T, abs=1e-9)


def test_timing():
    r, _ = readings(DS18B20())
    assert (r["t_sample"][10], r["t_ready"][10]) == pytest.approx((8.2, 8.95))
    r, _ = readings(DS18B20(conversion_s=0))
    assert r["t_ready"][10] == pytest.approx(8.2)
    r, T = readings(Ideal())
    assert np.array_equal(r["t_ready"], r["t_sample"])
    assert r["T_C"] == pytest.approx(T, abs=1e-9)
    assert (DS18B20().first_reading_s, Ideal().first_reading_s) == (0.75, 0)


def test_conversion_cannot_outlast_the_sample_period():
    with pytest.raises(ValidationError, match="conversion_s"):
        DS18B20(sample_period_s=0.5)


def test_noise_has_the_requested_size():
    r, T = readings(DS18B20(noise_std_C=0.1, resolution_C=0), 4000.0, seed=1)
    noise = r["T_C"] - T
    assert noise.mean() == pytest.approx(0, abs=0.01)
    assert noise.std() == pytest.approx(0.1, rel=0.05)


# ---- heaters -----------------------------------------------------------------------------


@pytest.fixture
def switching(monkeypatch):
    """Runs the ``spy`` controller with four duties in turn; returns every change of power."""
    seen, original = [], closedloop.engine.closed_loop

    def closed_loop(*args, **kw):
        seen.append(original(*args, **kw))
        return seen[-1]

    monkeypatch.setattr(closedloop.engine, "closed_loop", closed_loop)

    def run(heater, duties, t_end, sensor="ideal", **kw):
        spy = own_controller("spy")(**{f"d{i}": d for i, d in enumerate(duties)})
        api.run_closed_loop(
            "theoretical_1node", spy, 50, api.InitialConditions.rest(20), t_end,
            actuator=heater, sensor=sensor, record_dt=t_end, **kw,
        )  # fmt: skip
        return seen[-1].power_t[1:], seen[-1].power_W[1:]  # the first entry is t = 0

    return run


def test_averaged_is_steady(switching):
    t, W = switching(Averaged(), [0.3, 0.5, 0.0, 1.0], 8)
    assert t.tolist() == [0, 2, 4, 6] and W == pytest.approx([54, 90, 0, 180])


def test_slow_pwm_edges_and_no_switching_at_the_limits(switching):
    t, W = switching(SlowPWM(period_s=20), [0.25, 1.0, 0.0, 0.5], 80)
    changes = list(zip(t.tolist(), W.tolist(), strict=True))
    assert changes == [(0, 180), (5, 0), (20, 180), (40, 0), (60, 180), (70, 0)]


@pytest.mark.parametrize("period", [0.7, 2.0, 20.0])
@pytest.mark.parametrize("sensor", ["ideal", "ds18b20"])
def test_same_energy_in_every_period_even_late_in_a_long_run(switching, period, sensor):
    duties, n = [0.01, 0.37, 0.62, 0.99], 40_000
    t0 = SENSORS.get(sensor)().first_reading_s
    t, W = switching(SlowPWM(period_s=period), duties, t0 + n * period - period / 2, sensor)
    k = np.arange(n - 1)
    starts, on = t0 + k * period, period * np.array(duties)[k % 4]
    np.testing.assert_allclose(t[0 : 2 * n - 2 : 2], starts, atol=1e-7)
    np.testing.assert_allclose(t[1 : 2 * n - 2 : 2] - starts, on, atol=1e-7)
    assert set(W[0::2]) == {180.0} and set(W[1::2]) == {0.0}


def test_duty_changed_partway_through_a_period(switching):
    """Like the old firmware: a new duty applies at once, measured from the period's start."""
    t, W = switching(
        SlowPWM(), [0.2, 0.6, 0.1, 0.0], 2.4, Ideal(sample_period_s=0.8), decide_on="reading"
    )
    # Raised to 0.6 at 0.8 s: back on until 0.6 × 2 s = 1.2 s. Lowered to 0.1 at 1.6 s: off, then
    # on again when the next period starts.
    keep = np.concatenate([[True], np.diff(W) != 0])
    assert t[keep] == pytest.approx([0, 0.4, 0.8, 1.2, 2.0, 2.2])
    assert W[keep].tolist() == [180, 0, 180, 0, 180, 0]
