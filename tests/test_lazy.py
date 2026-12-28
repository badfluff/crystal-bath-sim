import numpy as np
import pytest

from bathsim import api
from bathsim.core.lazy import LazyArrays
from bathsim.core.scenario import check


def test_an_array_is_made_once_and_only_when_needed():
    made = []
    arrays = LazyArrays({"a": lambda: made.append("a") or np.arange(3), "b": lambda: 1 / 0})
    assert list(arrays) == ["a", "b"] and "b" in arrays and "c" not in arrays
    assert made == []
    assert arrays["a"] is arrays["a"]
    assert made == ["a"]
    with pytest.raises(KeyError):
        arrays["c"]


def test_columns():
    arrays = LazyArrays.columns(["a", "b"], np.array([[1.0, 2.0], [3.0, 4.0]]))
    np.testing.assert_array_equal(arrays["b"], [2, 4])
    with pytest.raises(ValueError):
        LazyArrays.columns(["a"], np.zeros((1, 2)))


def test_rooms_with_the_same_settings_share_their_steps():
    def room(**table):
        data = {
            "controller": {"name": "firmware_pid"},
            "setpoint": {"kind": "constant", "T_C": 40},
            "sim": {"t_end_s": 7200},
        }
        scenario = api.Scenario.from_dict(data)
        return check(scenario.with_value("room", table)).run.arguments["env"]

    day = {"kind": "day_night", "mean_C": 20, "swing_C": 4}
    assert room(**day) is room(**day)
    assert room(**day) is not room(**day | {"swing_C": 5})
    points = {"kind": "points", "t_h": [0, 1], "T_C": [20, 22]}
    other = room(**points | {"T_C": [20, 23]})
    assert room(**points).value_at(3600).T_room != other.value_at(3600).T_room
