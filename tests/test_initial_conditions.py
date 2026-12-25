"""How a run starts: the initial state, and the heater power before t = 0."""

import warnings

import pytest

from bathsim.core.model import Env, InitialConditions, resolve_initial
from bathsim.core.registry import MODELS

M = MODELS.get("empirical_sopdt")()  # states x1 and x2, and a delay


def test_env():
    env = Env(T_room=21.0)
    assert env.stirrer_on is True
    with pytest.raises(AttributeError):
        env.T_room = 3


def test_initial_conditions_checks():
    assert InitialConditions.rest(19.0).T_room == 19.0
    for mode in ("steady", "explicit", "hot"):
        with pytest.raises(ValueError):
            InitialConditions(mode=mode)


def test_explicit_state_requires_exact_names():
    def state(**states):
        return resolve_initial(M, InitialConditions.explicit(states, 20, u_before_start_W=0))[0]

    assert state(x2=2, x1=1).tolist() == [1.0, 2.0]
    with pytest.raises(ValueError, match=r"missing \['x2'\]"):
        state(x1=1)
    with pytest.raises(ValueError, match=r"unknown \['x3'\]"):
        state(x1=1, x2=2, x3=3)


def test_rest():
    x0, u = resolve_initial(M, InitialConditions.rest(20))
    assert u == 0.0 and x0.tolist() == [0.0, 0.0]
    _, u = resolve_initial(M, InitialConditions.rest(20, u_before_start_W=33))
    assert u == 33.0


def test_steady():
    x0, u = resolve_initial(M, InitialConditions.steady(50, 20))
    assert x0 == pytest.approx([30.0, 30.0]) and u == pytest.approx(30 / 1.278)


def test_explicit_state_with_a_delay_warns():
    states = {"x1": 1, "x2": 0}
    with pytest.warns(UserWarning, match="input delay"):
        resolve_initial(M, InitialConditions.explicit(states, 20))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        resolve_initial(M, InitialConditions.explicit(states, 20, u_before_start_W=5))
