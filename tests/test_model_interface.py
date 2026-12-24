import warnings
from dataclasses import dataclass

import numpy as np
import pytest

from bathsim.core.model import (
    ContinuousModel,
    Env,
    InitialConditions,
    capabilities,
    resolve_initial,
)
from bathsim.core.params import ParamsBase, param


@dataclass(frozen=True)
class LagParams(ParamsBase):
    tau1_s: float = param(10, unit="s", min=1, max=100, doc="lag")
    theta_s: float = param(5, unit="s", min=0, max=600, doc="delay")


class DelayedLag(ContinuousModel):
    """Minimal model with a delay and no optional capabilities."""

    Params = LagParams
    state_names = ("x1", "x2")
    output_names = ("T_probe",)

    def input_delay_s(self, p):
        return p.theta_s

    def derivatives(self, t, x, u_heater_W, env, p):
        return np.array([(u_heater_W - x[0]) / p.tau1_s, 0.0])

    def outputs(self, x, env, p):
        return {"T_probe": env.T_room + float(x[0])}

    def initial_state(self, p, init):
        if init.mode == "rest":
            return np.zeros(2)
        return self.explicit_state(init)


def test_env_defaults_and_signals():
    env = Env(T_room=21.0, signals={"T_tote_measured": 25.0})
    assert env.stirrer_on is True
    assert env.get("T_room") == 21.0 and env.get("T_tote_measured") == 25.0
    assert env.has("T_tote_measured") and not env.has("nope")
    with pytest.raises(TypeError):
        env.signals["x"] = 1.0  # type: ignore[index]


def test_env_is_frozen():
    with pytest.raises(AttributeError):
        Env(T_room=20.0).T_room = 3  # type: ignore[misc]


def test_initial_conditions_checks():
    assert InitialConditions.rest(19.0).T_room == 19.0
    with pytest.raises(ValueError):
        InitialConditions(mode="steady")
    with pytest.raises(ValueError):
        InitialConditions(mode="explicit")
    with pytest.raises(ValueError):
        InitialConditions(mode="hot")  # type: ignore[arg-type]


def test_explicit_state_requires_exact_names():
    m = DelayedLag()
    x = m.explicit_state(InitialConditions.explicit({"x2": 2, "x1": 1}, 20))
    np.testing.assert_array_equal(x, [1.0, 2.0])
    with pytest.raises(ValueError, match="missing"):
        m.explicit_state(InitialConditions.explicit({"x1": 1}, 20))
    with pytest.raises(ValueError, match="unknown"):
        m.explicit_state(InitialConditions.explicit({"x1": 1, "x2": 2, "x3": 3}, 20))


def test_capabilities_detection():
    assert capabilities(DelayedLag()) == frozenset()


def test_resolve_initial_defaults():
    m, p = DelayedLag(), LagParams()
    x0, u = resolve_initial(m, p, InitialConditions.rest(20))
    assert u == 0.0 and x0.dtype == np.float64
    _, u = resolve_initial(m, p, InitialConditions.rest(20, u_before_start_W=33))
    assert u == 33.0


def test_resolve_initial_explicit_with_delay_warns():
    m, p = DelayedLag(), LagParams()
    init = InitialConditions.explicit({"x1": 1, "x2": 0}, 20)
    with pytest.warns(UserWarning, match="input delay"):
        resolve_initial(m, p, init)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        resolve_initial(
            m, p, InitialConditions.explicit({"x1": 1, "x2": 0}, 20, u_before_start_W=5)
        )


def test_steady_requires_hold_power():
    with pytest.raises(ValueError, match="hold_power"):
        resolve_initial(DelayedLag(), LagParams(), InitialConditions.steady(40, 20))
