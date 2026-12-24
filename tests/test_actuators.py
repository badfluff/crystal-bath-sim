import numpy as np
import pytest

from bathsim import api
from bathsim.actuators.heater import Averaged, SlowPWM
from bathsim.core.registry import ACTUATORS, SENSORS


def energy(changes, t1):
    t = [c[0] for c in changes] + [t1]
    return sum(w * (b - a) for (_, w), a, b in zip(changes, t, t[1:], strict=False))


def test_registered_and_listed():
    assert ACTUATORS.names() == ["averaged", "slow_pwm"]
    assert SENSORS.names() == ["ds18b20", "ideal"]
    assert [e.name for e in api.list_actuators()] == ACTUATORS.names()
    assert [e.name for e in api.list_sensors()] == SENSORS.names()


def test_averaged_is_steady():
    assert Averaged().power(0.3, 4.0, 6.0) == [(4.0, pytest.approx(54.0))]


def test_slow_pwm_edges():
    assert SlowPWM(period_s=20).power(0.25, 40, 60) == [(40.0, 180.0), (45.0, 0.0)]


@pytest.mark.parametrize("duty, watts", [(0.0, 0.0), (1.0, 180.0)])
def test_slow_pwm_does_not_switch_at_the_limits(duty, watts):
    assert SlowPWM().power(duty, 0, 2) == [(0.0, watts)]
    assert SlowPWM().power(duty, 0, 10) == [(0.0, watts)]


@pytest.mark.parametrize("period", [0.7, 2.0, 20.0])
@pytest.mark.parametrize("origin", [0.0, 0.75])
def test_same_energy_in_every_period_even_late_in_a_long_run(period, origin):
    avg, pwm = Averaged(period_s=period), SlowPWM(period_s=period)
    rng = np.random.default_rng(0)
    for k in [0, 1, 2, 3, 1000, 123_457]:
        t0, t1 = origin + k * period, origin + (k + 1) * period
        duty = float(rng.uniform(0.01, 0.99))
        changes = pwm.power(duty, t0, t1, origin)
        assert [w for _, w in changes] == [180.0, 0.0]
        assert changes[0][0] == t0
        assert changes[1][0] == pytest.approx(t0 + duty * period, abs=1e-8)
        assert energy(changes, t1) == pytest.approx(energy(avg.power(duty, t0, t1), t1), abs=1e-5)


def test_several_periods_in_one_call():
    assert SlowPWM().power(0.5, 0, 4) == [(0.0, 180.0), (1.0, 0.0), (2.0, 180.0), (3.0, 0.0)]


def test_duty_changed_partway_through_a_period():
    """Old-firmware behavior: a new duty applies at once, measured from the period's start."""
    pwm = SlowPWM()
    assert pwm.power(0.2, 0.0, 0.8) == [(0.0, 180.0), (0.4, 0.0)]
    # Raised to 0.6 at 0.8 s: the relay turns back on until 0.6 × 2 s = 1.2 s.
    assert pwm.power(0.6, 0.8, 1.6) == [(0.8, 180.0), (1.2, 0.0)]
    # Lowered to 0.1 at 1.6 s: off, then on again when the next period starts.
    assert pwm.power(0.1, 1.6, 2.4) == [(1.6, 0.0), (2.0, 180.0), (2.2, 0.0)]


@pytest.mark.parametrize("bad", [-0.01, 1.01, float("nan")])
def test_duty_must_be_in_range(bad):
    with pytest.raises(ValueError, match="duty"):
        Averaged().power(bad, 0, 2)


def test_empty_interval_rejected():
    with pytest.raises(ValueError, match="after"):
        SlowPWM().power(0.5, 2, 2)
