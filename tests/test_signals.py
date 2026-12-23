import numpy as np
import pytest

from bathsim.core.signals import DelayLine, PiecewiseConstant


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


def test_delay_line_basic():
    d = DelayLine(10.0, u_before_W=5.0)
    d.push(0.0, 100.0)
    d.push(30.0, 0.0)
    assert d.value_at(9.9) == 5.0
    assert d.value_at(10.0) == 100.0
    assert d.value_at(39.9) == 100.0
    assert d.value_at(40.0) == 0.0
    np.testing.assert_array_equal(d.breakpoints(0, 100), [10.0, 40.0])
    # segment just after a breakpoint is robust to float error at the boundary
    assert d.value_on(10.0, 11.0) == 100.0


def test_delay_line_zero_delay_is_passthrough():
    d = DelayLine(0.0)
    d.push(0.0, 1.0)
    d.push(2.0, 3.0)
    assert d.value_on(0, 2) == 1.0 and d.value_on(2, 4) == 3.0


def test_delay_line_float_boundary():
    # 0.1 + 0.2 style: delayed breakpoint not exactly representable
    d = DelayLine(0.3, 0.0)
    d.push(0.1, 1.0)
    (bp,) = d.breakpoints(0, 1)
    assert d.value_on(bp, bp + 0.5) == 1.0
    assert d.value_on(0.0, bp) == 0.0


def test_delay_line_push_rules_and_prune():
    d = DelayLine(5.0)
    d.push(0.0, 1.0)
    d.push(0.0, 2.0)  # same time replaces
    assert len(d) == 1 and d.value_at(10) == 2.0
    with pytest.raises(ValueError):
        d.push(-1.0, 0.0)
    for t in range(1, 20):
        d.push(float(t), float(t))
    d.prune(18.0)  # outputs at t >= 18 need commands from t >= 13
    assert d.value_at(18.0) == 13.0 and d.value_at(30.0) == 19.0
    assert len(d) == 7
    with pytest.raises(ValueError):
        DelayLine(-1.0)
