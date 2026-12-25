import numpy as np
import pytest

from bathsim import api
from bathsim.core.issues import ValidationError
from bathsim.profiles.setpoints import Constant, Ramp, Step


def test_registered():
    assert [e.name for e in api.list_setpoints()] == [
        "constant",
        "points",
        "ramp",
        "recipe",
        "step",
    ]


def test_constant_and_step():
    assert Constant(T_C=42).value(1e6) == 42
    s = Step(from_C=20, to_C=50, at_s=60)
    assert [s.value(t) for t in (0, 59.9, 60, 1e6)] == [20, 20, 50, 50]


@pytest.mark.parametrize("a, b, sign", [(50, 48, -1), (30, 32, 1)])
def test_ramp_holds_moves_and_holds(a, b, sign):
    r = Ramp(from_C=a, to_C=b, rate_C_per_h=0.5, start_s=3600)
    assert r.p.duration_s == pytest.approx(4 * 3600)
    assert r.value(0) == r.value(3600) == a
    assert r.value(5 * 3600) == r.value(1e6) == b
    t = np.linspace(3600, 5 * 3600, 50)
    slope = np.diff([r.value(x) for x in t]) / np.diff(t) * 3600
    assert slope == pytest.approx(sign * 0.5)


def test_flat_ramp_and_bad_rate():
    assert Ramp(from_C=40, to_C=40).value(10) == 40
    with pytest.raises(ValidationError):
        Ramp(rate_C_per_h=-0.5)
