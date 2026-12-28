"""The engine: its catalog, runs with unusual inputs, errors, and long runs in the background."""

import importlib.util
import threading
import time
from pathlib import Path

import bathsim_engine
import numpy as np
import pytest

from bathsim import api, engine
from bathsim.core.registry import ACTUATORS, CONTROLLERS, MODELS, SENSORS, SOLVERS

FOLDER = Path(__file__).resolve().parents[1] / "configs" / "reference"
SHORT = api.load_scenario(FOLDER / "2_sopdt_firmware_recipe.toml").with_value("sim.t_end_s", 1200)


# ---- the catalog -------------------------------------------------------------------------


def test_the_catalog_fills_the_registries():
    assert SOLVERS.names() == ["euler", "rk4"]
    assert ACTUATORS.names() == ["averaged", "slow_pwm"]
    assert SENSORS.names() == ["ds18b20", "ideal"]
    assert CONTROLLERS.names() == ["bang_bang", "constant_duty", "firmware_pid"]
    assert {
        "empirical_fopdt",
        "empirical_sopdt",
        "theoretical_1node",
        "theoretical_3node",
        "theoretical_4node",
    } <= set(MODELS.names())


@pytest.mark.parametrize("registry", [MODELS, SOLVERS, SENSORS, ACTUATORS, CONTROLLERS])
def test_every_block_describes_its_parameters(registry):
    for entry in registry.list():
        p = entry.obj.Params()
        assert p.validate() == []
        for info in p.describe():
            assert info.meta.doc, (entry.name, info.name)


def test_model_details_come_from_the_engine():
    entry = MODELS.entry("theoretical_4node")
    assert entry.obj.state_names == ("T_plate", "T_water", "T_probe", "T_tote")
    assert entry.meta == {"family": "physics", "default_param_set": "first_principles"}
    p = entry.obj.Params()
    assert p.radiation == "lumped"
    radiation = next(i for i in p.describe() if i.name == "radiation")
    assert radiation.meta.choices == ("lumped", "explicit")
    assert next(i for i in p.describe() if i.name == "C_plate_J_per_K").meta.unit == "J/K"


def test_blocks_check_their_parameters():
    with pytest.raises(ValueError, match="max_step_s"):
        SOLVERS.get("rk4")(max_step_s=-1)
    assert SOLVERS.get("rk4")(max_step_s=0.5).describe() == "rk4(max_step_s=0.5)"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"K_K_per_W": None}, "missing parameter K_K_per_W"),
        ({"bogus": 1.0}, "unknown parameter bogus"),
    ],
)
def test_the_engine_notices_wrong_parameter_lists(change, message):
    values = MODELS.get("empirical_sopdt").Params().to_dict() | change
    with pytest.raises(ValueError, match=message):
        bathsim_engine.Model("empirical_sopdt", {k: v for k, v in values.items() if v is not None})


def test_model_input_is_checked():
    with pytest.raises(ValueError, match="wrong number of state values"):
        MODELS.get("empirical_sopdt")().derivatives([1.0], 0.0, api.Env(20.0))
    with pytest.raises(ValueError, match="no model named nope"):
        bathsim_engine.Model("nope", {})


def test_an_outdated_engine_is_refused(monkeypatch):
    monkeypatch.setattr(bathsim_engine, "VERSION", 0)
    spec = importlib.util.spec_from_file_location("second_copy", engine.__file__)
    with pytest.raises(ImportError, match="uv sync"):
        spec.loader.exec_module(importlib.util.module_from_spec(spec))


# ---- runs --------------------------------------------------------------------------------


def test_sensor_noise_follows_the_seed():
    scn = SHORT.with_value("sensor.noise_std_C", 0.05).with_value("sim.seed", 7)
    a, b, c = (api.simulate(s).readings["T_C"] for s in (scn, scn, scn.with_value("sim.seed", 8)))
    assert np.array_equal(a, b) and not np.array_equal(a, c)


@pytest.mark.parametrize("model", ["theoretical_3node", "theoretical_4node"])
def test_explicit_radiation_makes_a_difference(model):
    scn = SHORT.with_value("model", {"name": model, "params": {"radiation": "explicit"}})
    explicit, lumped = (
        api.simulate(scn.with_value("model.params.radiation", kind))["T_probe"]
        for kind in ("explicit", "lumped")
    )
    assert np.max(np.abs(lumped - explicit)) > 0.01


def test_changing_surroundings_and_a_last_record_off_the_grid():
    env = api.PiecewiseConstant(
        [100.0, 700.0, 1500.0],
        [api.Env(25), api.Env(25, stirrer_on=False), api.Env(18)],
        before=api.Env(20),
    )
    start = api.InitialConditions.steady(45, 20)
    r = api.run_closed_loop(
        "theoretical_4node", "firmware_pid", 46, start, 2000.5, env=env, record_dt=7
    )
    assert r.t[-1] == 2000.5 and r.t[-2] == 1995
    assert np.array_equal(r["T_room"], np.select([r.t < 100, r.t < 1500], [20, 25], 18))


def run(**kw):
    args = {"model": "empirical_fopdt", "controller": "constant_duty", "setpoint": 50}
    args |= {"init": api.InitialConditions.rest(20), "t_end": 60}
    return api.run_closed_loop(**args | kw)


def test_cancel_and_progress():
    calls = []

    def cancel():
        calls.append(1)
        return len(calls) > 3

    with pytest.raises(api.SimulationCancelled, match="cancelled at t = "):
        run(t_end=2e7, record_dt=600, cancel=cancel)  # asked every 20 ms of real time
    seen = []
    run(t_end=1e6, record_dt=60, progress=seen.append)
    assert seen == sorted(seen) and seen[0] == 0 and seen[-1] == 1 and len(seen) > 2


def test_results_own_their_memory():
    r = run()
    kept = r["T_probe"].copy()
    for _ in range(20):
        run(t_end=600)
    np.testing.assert_array_equal(r["T_probe"], kept)


def test_a_background_run_stops_quickly_and_leaves_python_free():
    s = api.Session(SHORT.with_value("sim.t_end_s", 5e6).with_value("sim.record_dt_s", 600))
    started = threading.Event()
    s.on_change(lambda e: started.set() if e.kind == "progress" else None)
    s.run_async()
    assert started.wait(5) and s.running
    longest, last = 0.0, time.perf_counter()
    for _ in range(100):  # the window's thread, waking 1000 times a second
        time.sleep(0.001)
        now = time.perf_counter()
        longest, last = max(longest, now - last), now
    assert s.running  # it was busy all along
    s.cancel()
    assert s.wait(2)
    assert longest < 0.25
