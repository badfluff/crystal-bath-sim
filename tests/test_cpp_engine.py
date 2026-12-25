"""The C++ engine gives the same results as the Python one, and is chosen when it should be."""

import threading
import time
from pathlib import Path

import numpy as np
import pytest

from bathsim import api, cpp_engine
from bathsim.controllers.basic import ConstantDuty
from bathsim.core.issues import ValidationError
from bathsim.core.registry import ACTUATORS, MODELS, SENSORS, SOLVERS
from bathsim.models.empirical import EmpiricalFOPDT

engine = pytest.importorskip("bathsim_engine", reason="needs `uv sync --extra cpp`")

FOLDER = Path(__file__).resolve().parents[1] / "configs" / "reference"
SCENARIOS = {p.stem: api.load_scenario(p) for p in sorted(FOLDER.glob("*.toml"))}
SHORT = SCENARIOS["2_sopdt_firmware_recipe"].with_value("sim.t_end_s", 1200)

#: How closely everything must agree (stage 3b plan, S3b-D10).
TOL = 1e-9


def assert_same(a, b):
    """Every array of two results agrees, and the sensor's readings exactly."""
    assert (a.meta["engine"], b.meta["engine"]) == ("python", "cpp")
    np.testing.assert_array_equal(a.t, b.t)
    for x, y in ((a.signals, b.signals), (a.decisions, b.decisions), (a.readings, b.readings)):
        assert list(x) == list(y)
        for name in x:
            np.testing.assert_allclose(y[name], x[name], rtol=0, atol=TOL, err_msg=name)
    if a.meta["sensor"] == "DS18B20":
        np.testing.assert_array_equal(a.readings["T_C"], b.readings["T_C"])


def both(scn):
    return [api.simulate(scn.with_value("sim.engine", e)) for e in ("python", "cpp")]


# ---- same results ------------------------------------------------------------------------


@pytest.mark.parametrize("name", SCENARIOS)
def test_reference_scenarios(name):
    assert_same(*both(SCENARIOS[name]))


def test_sensor_noise():
    scn = SHORT.with_value("sensor.noise_std_C", 0.05).with_value("sim.seed", 7)
    a, b = both(scn)
    assert_same(a, b)
    other = api.simulate(scn.with_value("sim.seed", 8))
    assert not np.array_equal(other.readings["T_C"], b.readings["T_C"])


@pytest.mark.parametrize("model", ["theoretical_3node", "theoretical_4node"])
def test_explicit_radiation(model):
    scn = SHORT.with_value("model", {"name": model, "params": {"radiation": "explicit"}})
    a, b = both(scn)
    assert_same(a, b)
    lumped = api.simulate(scn.with_value("model.params.radiation", "lumped"))
    assert np.max(np.abs(lumped["T_probe"] - b["T_probe"])) > 0.01


def test_changing_surroundings_and_a_last_record_off_the_grid():
    env = api.PiecewiseConstant(
        [100.0, 700.0, 1500.0],
        [api.Env(25), api.Env(25, stirrer_on=False), api.Env(18)],
        before=api.Env(20),
    )
    start = api.InitialConditions.steady(45, 20)
    a, b = (
        api.run_closed_loop(
            "theoretical_4node", "firmware_pid", 46, start, 2000.5, env=env, record_dt=7, engine=e
        )
        for e in ("python", "cpp")
    )
    assert b.t[-1] == 2000.5 and len(np.unique(b["T_room"])) == 3
    assert_same(a, b)


def test_every_builtin_block_has_a_cpp_twin():
    assert {MODELS.get(n) for n in MODELS.names()} == set(cpp_engine.MODELS)
    assert set(cpp_engine.MODELS.values()) == set(engine.model_names())
    assert {SOLVERS.get(n) for n in SOLVERS.names() if n != "scipy"} == set(cpp_engine.SOLVERS)
    assert {SENSORS.get(n) for n in SENSORS.names()} == set(cpp_engine.SENSORS)
    assert {ACTUATORS.get(n) for n in ACTUATORS.names()} == set(cpp_engine.ACTUATORS)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"K_K_per_W": None}, "missing parameter K_K_per_W"),
        ({"bogus": 1.0}, "unknown parameter bogus"),
    ],
)
def test_cpp_models_notice_wrong_parameter_lists(monkeypatch, change, message):
    def wrong(p):
        values = p.to_dict() | change
        return {k: v for k, v in values.items() if v is not None}

    monkeypatch.setattr(cpp_engine, "_model_params", wrong)
    with pytest.raises(ValueError, match=message):
        api.simulate(SHORT)


# ---- choosing the engine -----------------------------------------------------------------


class MyModel(EmpiricalFOPDT):
    pass


def run(**kw):
    args = {"model": "empirical_fopdt", "controller": ConstantDuty(), "setpoint": 50}
    args |= {"init": api.InitialConditions.rest(20), "t_end": 60}
    return api.run_closed_loop(**args | kw)


def test_auto_uses_cpp_when_it_can():
    assert run().meta["engine"] == "cpp"
    assert run(engine="python").meta["engine"] == "python"


def test_auto_falls_back_to_python_and_says_why():
    meta = run(model=MyModel()).meta
    assert meta["engine"] == "python" and "MyModel exists only in Python" in meta["why_python"]
    assert "ScipyIVP" in run(solver="scipy").meta["why_python"]
    env = api.Env(20, signals={"T_tote": 25})
    assert "extra measured signals" in run(env=env).meta["why_python"]


def test_insisting_on_cpp():
    with pytest.raises(ValueError, match="MyModel exists only in Python"):
        run(model=MyModel(), engine="cpp")
    scn = SHORT.with_value("sim.engine", "cpp").with_value("solver", {"name": "scipy"})
    [issue] = api.validate(scn)
    assert issue.path == "sim.engine" and "exists only in Python" in issue.message
    with pytest.raises(ValidationError):
        api.simulate(scn)


def test_without_the_package(monkeypatch):
    monkeypatch.setattr(cpp_engine, "problem", lambda: "not installed")
    assert run().meta["why_python"] == "not installed"
    assert api.simulate(SHORT).meta["engine"] == "python"
    assert api.validate(SHORT.with_value("sim.engine", "cpp"))[0].path == "sim.engine"


def test_an_outdated_package_is_not_used(monkeypatch):
    monkeypatch.setattr(engine, "VERSION", 0)
    assert "another version" in run().meta["why_python"]


def test_unknown_engine():
    [issue] = api.validate(SHORT.with_value("sim.engine", "fortran"))
    assert issue.path == "sim.engine"
    with pytest.raises(ValueError, match="engine must be"):
        run(engine="fortran")


# ---- failures behave as in Python --------------------------------------------------------


class Broken(ConstantDuty):
    def update(self, ctx):
        if ctx.t > 30:
            raise ZeroDivisionError("oops")
        return 0.1


class NotANumber(ConstantDuty):
    def update(self, ctx):
        return float("nan")


@pytest.mark.parametrize("engine_name", ["python", "cpp"])
def test_controller_errors(engine_name):
    with pytest.raises(ZeroDivisionError, match="oops"):
        run(controller=Broken(), engine=engine_name)
    with pytest.raises(ValueError, match=r"NotANumber returned nan at t = 0\.75 s"):
        run(controller=NotANumber(), engine=engine_name)


def test_cancel_and_progress():
    calls = []

    def cancel():
        calls.append(1)
        return len(calls) > 3

    with pytest.raises(api.SimulationCancelled, match="cancelled at t = "):
        run(t_end=1e5, cancel=cancel, engine="cpp")
    seen = []
    run(t_end=1e6, record_dt=60, progress=seen.append, engine="cpp")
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
