"""Slider ranges and number formatting."""

import pytest

from bathsim import api
from bathsim.gui.ranges import RangeStore, SliderRange, automatic, checked
from bathsim.gui.widgets import number_text


def setting(value, lo=0.0, hi=0.01):
    return api.Setting("controller.params.Ki", "number", value, "", min=lo, max=hi)


def test_automatic_range_of_a_small_gain():
    span = automatic(0.00002, 0, 0.01)
    assert (span.lo, span.hi, span.step) == (0, 0.0002, 0.000005) and span.last == 40
    assert span.value(4) == 0.00002 and span.position(0.00002) == 4


@pytest.mark.parametrize("value", [None, 0, 50, 0.002])
def test_automatic_range_never_leaves_the_limits(value):
    span = automatic(value, 0.01, 60)
    assert 0.01 <= span.lo < span.hi <= 60 and span.step > 0


@pytest.mark.parametrize(
    "span", [SliderRange(0.01, 5, 0.1), SliderRange(0.5, 1.9, 0.4, 0.5), SliderRange(-3, 7, 0.3)]
)
def test_positions_and_values_match(span):
    values = [span.value(i) for i in range(span.last + 1)]
    assert values[0] == span.lo and values[-1] == span.hi
    assert values == sorted(set(values))
    assert [span.position(v) for v in values] == list(range(span.last + 1))


def test_a_typed_range_counts_from_its_lowest_value():
    span = checked(0.5, 1.1, 0.2, 0, 10)
    assert [span.value(i) for i in range(span.last + 1)] == [0.5, 0.7, 0.9, 1.1]


@pytest.mark.parametrize(
    "bad", [(-1, 5, 1), (0, 11, 1), (5, 5, 1), (6, 5, 1), (0, 5, 0), (0, 5, 6), (0, 5, 1e-6)]
)
def test_impossible_ranges_are_refused(bad):
    with pytest.raises(ValueError):
        checked(*bad, 0, 10)


def test_store_widens_remembers_and_resets(prefs):
    store = RangeStore(prefs)
    assert store.get("k", setting(0.00002)).hi == 0.0002
    assert store.get("k", setting(0.001)).hi == 0.001  # typed: the range grows
    assert store.get("k", setting(0.00001)).hi == 0.001  # and doesn't shrink during a drag
    store.set("k", checked(0, 0.0004, 0.0001, 0, 0.01))
    assert RangeStore(prefs).get("k", setting(0.00002)).hi == 0.0004
    assert RangeStore(prefs).get("k", setting(0.00002, hi=0.0003)).hi == 0.0002  # limits changed
    store.reset("k")
    assert RangeStore(prefs).get("k", setting(0.00002)).hi == 0.0002


@pytest.mark.parametrize(
    ("value", "text"),
    [(2e-5, "0.00002"), (0.1 + 0.2, "0.3"), (72.0, "72"), (0, "0"), (None, ""), (1e-12, "1e-12")],
)
def test_number_text(value, text):
    assert number_text(value) == text
