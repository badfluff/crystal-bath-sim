import numpy as np
import pytest

from bathsim.core.signals import PiecewiseConstant


def test_piecewise_values():
    s = PiecewiseConstant([0.0, 10.0, 20.0], [1.0, 2.0, 3.0], before=-1.0)
    assert s.value_at(-5) == -1.0
    assert s.value_at(0) == 1.0  # right-continuous
    assert s.value_at(9.999) == 1.0
    assert s.value_at(10) == 2.0
    assert s.value_at(1e9) == 3.0
    assert s.value_on(10, 20) == 2.0
    np.testing.assert_array_equal(s.breakpoints(0, 20), [10.0])
    np.testing.assert_array_equal(s.breakpoints(-1, 21), [0.0, 10.0, 20.0])


def test_piecewise_default_before_and_constant():
    assert PiecewiseConstant([5.0], [7.0]).value_at(0) == 7.0
    c = PiecewiseConstant.constant(3.0)
    assert c.value_at(-1) == c.value_at(1e6) == 3.0
    assert len(c.breakpoints(0.5, 100)) == 0


def test_piecewise_shifted():
    s = PiecewiseConstant([0.0, 10.0], [1.0, 2.0]).shifted(5.0, before=0.0)
    assert s.value_at(4.9) == 0.0 and s.value_at(5) == 1.0 and s.value_at(15) == 2.0


@pytest.mark.parametrize(
    "times,values", [([], []), ([0, 0], [1, 2]), ([1, 0], [1, 2]), ([0], [1, 2])]
)
def test_piecewise_rejects_bad_input(times, values):
    with pytest.raises(ValueError):
        PiecewiseConstant(times, values)
