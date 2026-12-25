"""Both engines agree on 100 short scenarios with random blocks and numbers.

The reference scenarios are hand-picked. These cover combinations nobody thought of. Each one is
made from its number, so a failure can be repeated: ``pytest -k "17"``, or ``random_scenario(17)``.
"""

import numpy as np
import pytest

from bathsim import api
from bathsim.core.registry import ACTUATORS, CONTROLLERS, MODELS, SENSORS
from bathsim.core.scenario import Scenario

pytest.importorskip("bathsim_engine", reason="needs `uv sync --extra cpp`")

CONTROLLER_NAMES = ["bang_bang", "constant_duty", "firmware_pid"]


def nearby(rng, params):
    """Half to twice each default, inside its allowed range. Options are picked at random."""
    out = {}
    for info in params.describe():
        if info.kind == "option":
            out[info.name] = str(rng.choice(info.meta.choices))
        else:
            value = info.value * 2 ** rng.uniform(-1, 1)
            out[info.name] = float(np.clip(value, info.meta.min, info.meta.max))
    return out


def random_scenario(number):
    rng = np.random.default_rng(number)

    def pick(names):
        return str(rng.choice(names))

    model, controller = pick(MODELS.names()), pick(CONTROLLER_NAMES)
    sensor, actuator = pick(SENSORS.names()), pick(ACTUATORS.names())
    sensor_values = nearby(rng, SENSORS.get(sensor).Params())
    if sensor == "ds18b20":
        sensor_values["conversion_s"] = sensor_values["sample_period_s"] * float(rng.uniform())
        sensor_values["resolution_C"] = float(rng.choice([0, 0.0625, 0.5]))
        sensor_values["noise_std_C"] = float(rng.choice([0, 0.05]))
    start = float(rng.uniform(30, 60))
    steady = rng.uniform() < 0.5
    times = [0.0, *np.sort(rng.uniform(0, 0.5, 4)).tolist()]
    scn = Scenario.from_dict(
        {
            "model": {"name": model, "params": nearby(rng, MODELS.get(model).Params())},
            "controller": {
                "name": controller,
                "params": nearby(rng, CONTROLLERS.get(controller).Params()),
            },
            "setpoint": {
                "kind": "points",
                "t_h": times,
                "T_C": (start + rng.uniform(-3, 3, 5)).tolist(),
            },
            "room": {
                "kind": "day_night",
                "mean_C": float(rng.uniform(15, 25)),
                "swing_C": float(rng.uniform(0, 10)),
            },
            "sensor": {"name": sensor, **sensor_values},
            "actuator": {
                "name": actuator,
                "period_s": float(rng.uniform(0.3, 30)),
                "P_rated_W": float(rng.uniform(50, 400)),
            },
            "solver": {
                "name": pick(["euler", "rk4"]),
                "max_step_s": float(rng.uniform(0.2, 3)),
            },
            "initial": {"mode": "steady", "T_probe": start} if steady else {"mode": "rest"},
            "sim": {
                "t_end_s": float(rng.uniform(300, 1800)),
                "record_dt_s": float(rng.uniform(0.3, 20)),
                "decide_on": pick(["period", "reading"]),
                "seed": number,
            },
        }
    )
    # hold_power() can't find the steady state for some valid 4-node values (a large
    # R_tote_room). That happens in Python before either engine runs, so start at rest instead.
    if any(issue.path == "initial" for issue in api.validate(scn)):
        scn = scn.with_value("initial", {"mode": "rest"})
    return scn


@pytest.mark.parametrize("number", range(100))
def test_random_scenario(number):
    scn = random_scenario(number)
    a = api.simulate(scn.with_value("sim.engine", "python"))
    b = api.simulate(scn.with_value("sim.engine", "cpp"))
    assert b.meta["controller_language"] == "cpp"
    assert np.isfinite(a["T_probe"]).all()
    for x, y in ((a.signals, b.signals), (a.decisions, b.decisions), (a.readings, b.readings)):
        assert list(x) == list(y)
        for name in x:
            np.testing.assert_allclose(y[name], x[name], rtol=1e-12, atol=1e-9, err_msg=name)


def test_random_scenarios_use_every_block():
    scenarios = [random_scenario(n) for n in range(100)]
    assert {s.model.name for s in scenarios} == set(MODELS.names())
    assert {s.controller.name for s in scenarios} == set(CONTROLLER_NAMES)
    assert {s.actuator.name for s in scenarios} == set(ACTUATORS.names())
    assert {s.initial.mode for s in scenarios} == {"steady", "rest"}
