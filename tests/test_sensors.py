import numpy as np
import pytest

from bathsim.core.issues import ValidationError
from bathsim.sensors.ds18b20 import DS18B20
from bathsim.sensors.ideal import Ideal


def test_ds18b20_rounds_to_nearest_step():
    s = DS18B20()
    assert s.measure(50.0) == 50.0
    assert s.measure(50.03) == 50.0
    assert s.measure(50.04) == 50.0625
    assert s.measure(-0.04) == -0.0625
    T = np.linspace(20, 80, 5001)
    r = np.array([s.measure(x) for x in T])
    assert np.all(np.abs(r - T) <= 0.03125 + 1e-12)
    assert np.all(r / 0.0625 == np.round(r / 0.0625))


def test_rounding_can_be_turned_off():
    assert DS18B20(resolution_C=0).measure(50.0123) == 50.0123


def test_ds18b20_timing():
    r = DS18B20().read(10, 50.0)
    assert r.t_sample == pytest.approx(8.2)
    assert r.t_ready == pytest.approx(8.95)
    assert DS18B20(conversion_s=0).read(10, 50.0).t_ready == pytest.approx(8.2)


def test_conversion_cannot_outlast_the_sample_period():
    with pytest.raises(ValidationError, match="conversion_s"):
        DS18B20(sample_period_s=0.5)


def test_noise_is_seeded_and_has_the_requested_size():
    def draw(sensor, n=4000):
        return np.array([sensor.measure(50.0) for _ in range(n)])

    s = DS18B20(noise_std_C=0.1, resolution_C=0, seed=1)
    a = draw(s)
    s.reset(seed=1)
    assert np.array_equal(a, draw(s))
    assert not np.array_equal(a, draw(DS18B20(noise_std_C=0.1, resolution_C=0, seed=2)))
    assert a.mean() == pytest.approx(50.0, abs=0.01)
    assert a.std() == pytest.approx(0.1, rel=0.05)


def test_ideal_is_exact_and_immediate():
    r = Ideal().read(3, 50.0123)
    assert r.T_C == 50.0123
    assert r.t_ready == r.t_sample == pytest.approx(3 * 0.82)
