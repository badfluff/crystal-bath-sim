from pathlib import Path

import numpy as np
import pytest

from bathsim import api
from bathsim.__main__ import main
from bathsim.controllers.loader import ControllerFileError, load_controller_file
from bathsim.core.issues import ValidationError
from bathsim.core.registry import CONTROLLERS
from bathsim.core.scenario import Scenario

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "configs" / "scenarios").glob("*.toml"))

FULL = {
    "model": {
        "name": "empirical_sopdt", "param_set": "session5_2026-12-21", "params": {"theta_s": 12},
    },
    "controller": {
        "name": "firmware_pid", "param_set": "session2_2026-07-15", "params": {"Kp": 0.03},
    },
    "setpoint": {"kind": "ramp", "from_C": 50, "to_C": 49, "rate_C_per_h": 6},
    "sensor": {"name": "ds18b20", "noise_std_C": 0.02},
    "actuator": {"name": "slow_pwm", "period_s": 10},
    "solver": {"name": "rk4", "max_step_s": 2},
    "initial": {"mode": "steady", "T_room": 21, "T_probe": 50},
    "sim": {"t_end_s": 900, "record_dt_s": 5, "seed": 3},
}  # fmt: skip

USER_CONTROLLER = """
from dataclasses import dataclass
from bathsim.core.controller import Controller
from bathsim.core.params import ParamsBase, param
from bathsim.core.registry import register_controller

@dataclass(frozen=True)
class P(ParamsBase):
    level: float = param({level}, unit="", min=0, max=1, doc="duty")

@register_controller("{name}", description="test")
class C(Controller):
    Params = P
    def update(self, ctx):
        return self.p.level
"""


@pytest.fixture
def scn():
    return Scenario.from_dict(FULL)


@pytest.fixture(autouse=True)
def clean_registry():
    """Forget controllers that a test loaded from files."""
    before = set(CONTROLLERS.names())
    yield
    for name in set(CONTROLLERS.names()) - before:
        CONTROLLERS.unregister(name)


def write_controller(path, name="mine", level=0.3):
    path.write_text(USER_CONTROLLER.format(name=name, level=level), encoding="utf-8")
    return path


def minimal(**controller):
    return {
        "controller": controller or {"name": "firmware_pid"},
        "setpoint": {"kind": "constant", "T_C": 50},
        "sim": {"t_end_s": 60},
    }


# ---- files and copies --------------------------------------------------------------------


def test_round_trip_gives_the_same_scenario_and_the_same_run(scn, tmp_path):
    back = api.load_scenario(api.save_scenario(scn, tmp_path / "a.toml"))
    assert back == scn and back.to_dict() == scn.to_dict()
    a, b = api.simulate(scn), api.simulate(back)
    for name in a.signals:
        assert np.array_equal(a[name], b[name], equal_nan=True), name


def test_simulate_uses_every_section(scn):
    r = api.simulate(scn)
    assert r.scenario is scn
    m = r.meta
    assert m["model"] == "empirical_sopdt" and m["params"]["theta_s"] == 12
    # Session 2's set, with one change on top
    assert m["controller_params"]["Ki"] == 0.001 and m["controller_params"]["Kp"] == 0.03
    assert m["sensor_params"]["noise_std_C"] == 0.02 and m["seed"] == 3
    assert m["actuator"] == "SlowPWM" and m["actuator_params"]["period_s"] == 10
    assert "max_step_s=2" in m["solver"]
    assert r["T_room"][0] == 21 and r.t[1] == 5 and r.t[-1] == 900
    assert r["setpoint"][-1] == 49


def test_with_value_changes_a_copy(scn):
    new = scn.with_value("controller.params.Kp", 0.1).with_value("setpoint.to_C", 45)
    assert new.controller.params["Kp"] == 0.1 and new.setpoint.params["to_C"] == 45
    assert scn.controller.params["Kp"] == 0.03 and scn.setpoint.params["to_C"] == 49
    assert "Kp" not in scn.with_value("controller.params.Kp", None).controller.params
    assert scn.with_value("sim.seed", None).sim.seed == 0


def test_defaults():
    scn = Scenario.from_dict(minimal())
    assert api.validate(scn) == []
    d = scn.to_dict()
    assert d["sensor"] == {"name": "ds18b20"} and d["actuator"] == {"name": "averaged"}


# ---- mistakes ----------------------------------------------------------------------------


def test_validate_reports_every_problem_at_once():
    bad = {
        "model": {"name": "empirical_sopdt", "params": {"tau1_s": -5, "typo": 1}},
        "controller": {"name": "firmware_pid", "params": {"Kp": "big"}},
        "setpoint": {"kind": "zigzag"},
        "actuator": {"name": "averaged", "period_s": 1e9},
        "sensor": {"name": "ds18b20", "conversion_s": 2},
        "initial": {"mode": "steady"},
        "sim": {"t_end_s": 0, "decide_on": "never", "seed": 1.5},
    }
    issues = api.validate(Scenario.from_dict(bad))
    assert {i.path for i in issues} == {
        "model.params.tau1_s", "model.params.typo", "controller.params.Kp", "setpoint.kind",
        "actuator.period_s", "sensor.conversion_s", "initial", "sim.t_end_s", "sim.decide_on",
        "sim.seed",
    }  # fmt: skip
    with pytest.raises(ValidationError, match="zigzag"):
        api.simulate(Scenario.from_dict(bad))


@pytest.mark.parametrize(
    "path, value, where",
    [
        ("model.param_set", "nope", "model.param_set"),
        ("controller.name", "nope", "controller.name"),
        ("sim.t_end_s", 0.5, "sim.t_end_s"),
        ("initial.T_room", "warm", "initial.T_room"),
        ("initial.states", {"x9": 1.0}, "initial"),
    ],
)
def test_single_mistakes(scn, path, value, where):
    if path == "initial.states":
        scn = scn.with_value("initial.mode", "explicit")
    assert where in [i.path for i in api.validate(scn.with_value(path, value))]


def test_layout_mistakes():
    with pytest.raises(ValidationError, match="modle: unknown section"):
        Scenario.from_dict({**minimal(), "modle": {}})
    with pytest.raises(ValidationError, match=r"controller.Kp.*\[controller.params\]"):
        Scenario.from_dict(minimal(name="firmware_pid", Kp=0.1))
    with pytest.raises(ValidationError) as e:
        Scenario.from_dict({})
    assert {i.path for i in e.value.issues} == {"controller.name", "setpoint.kind", "sim.t_end_s"}


def test_bad_toml_names_the_file(tmp_path):
    p = tmp_path / "x.toml"
    p.write_text("[sim\n")
    with pytest.raises(ValidationError, match=r"x\.toml.*not valid TOML"):
        api.load_scenario(p)


# ---- your own controllers ----------------------------------------------------------------


def test_controller_file_is_relative_to_the_scenario(tmp_path):
    write_controller(tmp_path / "mine.py")
    scn = Scenario.from_dict(minimal(name="mine", file="mine.py"), base_dir=tmp_path)
    assert api.simulate(scn)["duty"][-1] == 0.3
    # Saved into another folder, it still finds the same file.
    moved = api.load_scenario(api.save_scenario(scn, tmp_path / "sub" / "s.toml"))
    assert moved.controller.file == "../mine.py"
    assert api.simulate(moved)["duty"][-1] == 0.3


def test_edited_file_is_picked_up(tmp_path):
    f = write_controller(tmp_path / "mine.py", level=0.3)
    scn = Scenario.from_dict(minimal(name="mine", file=str(f)))
    assert api.simulate(scn)["duty"][-1] == 0.3
    write_controller(f, level=0.6)
    assert api.simulate(scn)["duty"][-1] == 0.6


def test_two_files_may_share_a_controller_name(tmp_path):
    files = [write_controller(tmp_path / f"{v}.py", level=v / 10) for v in (2, 4)]
    scns = [Scenario.from_dict(minimal(name="mine", file=str(f))) for f in files]
    assert [api.simulate(s)["duty"][-1] for s in (*scns, scns[0])] == [0.2, 0.4, 0.2]


def test_controller_file_mistakes(tmp_path):
    def issue(file, name="mine"):
        found = api.validate(Scenario.from_dict(minimal(name=name, file=str(file))))
        assert len(found) == 1
        return str(found[0])

    names = CONTROLLERS.names()
    assert "can't read" in issue(tmp_path / "missing.py")
    (tmp_path / "broken.py").write_text("x = 1 / 0")
    assert "ZeroDivisionError" in issue(tmp_path / "broken.py")
    (tmp_path / "empty.py").write_text("x = 1")
    assert "doesn't register" in issue(tmp_path / "empty.py")
    assert "already registered" in issue(write_controller(tmp_path / "c.py", "bang_bang"))
    assert CONTROLLERS.names() == names  # failed files leave nothing behind
    assert "It has: mine" in issue(write_controller(tmp_path / "d.py"), "other")


def test_failed_reload_keeps_the_last_good_version(tmp_path):
    f = write_controller(tmp_path / "mine.py")
    good = load_controller_file(f)["mine"]
    f.write_text("x = 1 / 0")
    with pytest.raises(ControllerFileError):
        load_controller_file(f)
    assert CONTROLLERS.get("mine") is good


# ---- examples and the command line -------------------------------------------------------


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_examples_are_valid_and_run(path):
    scn = api.load_scenario(path)
    assert api.validate(scn) == []
    api.simulate(scn.with_value("sim.t_end_s", 120))


def test_cli_run(tmp_path, capsys):
    args = ["run", str(ROOT / "configs/scenarios/heat_to_50.toml"), "--out", str(tmp_path)]
    assert main([*args, "--set", "sim.t_end_s=60", "--set", "actuator.name=slow_pwm"]) == 0
    assert "heat_to_50: ends at" in capsys.readouterr().out
    assert len((tmp_path / "heat_to_50.csv").read_text().splitlines()) == 62


def test_cli_reports_problems(tmp_path, capsys):
    path = str(ROOT / "configs/scenarios/heat_to_50.toml")
    assert main(["run", path, "--set", "controller.params.Kp=-1"]) == 1
    assert "controller.params.Kp" in capsys.readouterr().err
    assert main(["run", str(tmp_path / "none.toml")]) == 1
    assert main(["run", path, "--set", "oops"]) == 1
