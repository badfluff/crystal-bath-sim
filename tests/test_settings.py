"""The list of adjustable values, and progress and cancelling of runs."""

import math
from pathlib import Path

import numpy as np
import pytest

from bathsim import api
from bathsim.__main__ import main
from bathsim.core.scenario import Scenario

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "configs" / "scenarios").glob("*.toml"))


def scenario(base_dir=None, **sections):
    data = {"controller": {"name": "firmware_pid"}, "setpoint": {"kind": "constant"}, **sections}
    data.setdefault("sim", {"t_end_s": 60})
    return Scenario.from_dict(data, base_dir)


def by_path(scn):
    settings = api.describe(scn)
    found = {s.path: s for s in settings}
    assert len(found) == len(settings), "paths must be unique"
    return found


MORE = {
    "points": {"setpoint": {"kind": "points", "t_h": [0, 1], "T_C": [50, 40]}, "sim": {}},
    "steady": {"initial": {"mode": "steady", "T_probe": 45}, "room": {"kind": "day_night"}},
    "explicit": {
        "model": {"name": "theoretical_1node"},
        "initial": {"mode": "explicit", "states": {"T_water": 30}},
    },
    "log": {
        "setpoint": {"kind": "points", "file": "session_2.csv", "column": "target"},
        "base_dir": ROOT / "data" / "logs",
    },
}
ALL = {p.stem: lambda p=p: api.load_scenario(p) for p in EXAMPLES}
ALL |= {name: lambda kw=kw: scenario(**kw) for name, kw in MORE.items()}


@pytest.mark.parametrize("make", ALL.values(), ids=ALL.keys())
def test_writing_every_value_back_changes_nothing(make):
    """Paths work, and the values listed really are the ones in effect."""
    scn = make()
    assert api.validate(scn) == []
    full = scn
    for s in by_path(scn).values():
        assert s.doc
        if s.kind == "choice" and s.value is not None:
            assert s.value in s.choices, s.path
        if s.kind == "number" and s.value is not None and s.min is not None:
            assert s.min <= s.value <= s.max, s.path
        if s.value is not None:
            full = full.with_value(s.path, s.value)
        else:
            assert s.optional, s.path
    assert api.validate(full) == []
    a, b = (api.simulate(x.with_value("sim.t_end_s", 60)) for x in (scn, full))
    assert np.array_equal(a["T_probe"], b["T_probe"]) and np.array_equal(a["duty"], b["duty"])


def test_units_ranges_and_recipe_segments():
    s = by_path(api.load_scenario(ROOT / "configs" / "scenarios" / "recipe.toml"))
    rate = s["setpoint.segments[1].rate_C_per_h"]
    assert (rate.value, rate.unit, rate.log, rate.is_set) == (0.5, "°C/h", True, True)
    assert s["setpoint.segments[1].kind"].choices == ("step", "hold", "ramp")
    assert s["controller.params.Ki"].is_set and not s["controller.params.Kp"].is_set
    assert s["sim.t_end_s"].value == 16 * 3600 and not s["sim.t_end_s"].is_set
    assert "initial.T_room" not in s and s["room.swing_C"].value == 2
    assert s["model.params.tau1_s"].section == "model"
    assert not s["sensor.name"].is_set and not s["sim.seed"].is_set and s["sim.record_dt_s"].is_set


def test_parameter_set_values_are_shown():
    controller = {"name": "firmware_pid", "param_set": "session2_2026-07-15"}
    s = by_path(scenario(controller=controller))
    assert s["controller.params.Ki"].value == 0.001 and not s["controller.params.Ki"].is_set
    assert "session2_2026-07-15" in s["controller.param_set"].choices


def test_your_own_controller_is_described():
    s = by_path(api.load_scenario(ROOT / "configs" / "scenarios" / "my_pi.toml"))
    assert s["controller.name"].choices == ("my_pi",)
    assert s["controller.params.Kp"].doc and s["controller.file"].value.endswith("my_pi.py")


def test_mistakes_are_shown_not_raised():
    s = by_path(
        scenario(
            model={"name": "nope"},
            controller={"name": "firmware_pid", "params": {"Kp": "big", "typo": 1}},
            setpoint={"kind": "recipe", "segments": [{"kind": "ramp"}, {"kind": "zigzag"}, 3]},
            room={"kind": "nope"},
            initial={"mode": "explicit"},
        )
    )
    assert s["model.name"].value == "nope" and "model.param_set" not in s
    assert s["controller.params.Kp"].value == "big" and "controller.params.typo" not in s
    assert s["setpoint.segments[0].to_C"].value is None
    assert s["setpoint.segments[1].kind"].value == "zigzag"
    missing = by_path(scenario(controller={"name": "x", "file": "none.py"}))
    assert missing["controller.file"].value == "none.py"
    for setpoint in ({"kind": "recipe"}, {"kind": "points"}, {"kind": "nope"}):
        assert by_path(scenario(setpoint=setpoint))["setpoint.kind"].value == setpoint["kind"]


def test_params_objects_can_still_be_described():
    params = api.CONTROLLERS.get("firmware_pid").Params()
    assert [i.name for i in api.describe(params)][:2] == ["Kp", "Ki"]


def test_cli_settings(capsys):
    assert main(["settings", str(EXAMPLES[0])]) == 0
    out = capsys.readouterr().out
    assert "controller.params.Kp" in out and "0 to 1 1/°C" in out


# ---- progress and cancel -----------------------------------------------------------------


def test_progress_rises_to_one_and_changes_nothing():
    scn = scenario(sim={"t_end_s": 3600, "engine": "python"})  # slow enough to see progress
    seen = []
    a, b = api.simulate(scn, progress=seen.append), api.simulate(scn)
    assert seen == sorted(seen) and seen[0] == 0 and seen[-1] == 1 and len(seen) > 2
    assert np.array_equal(a["T_probe"], b["T_probe"])


def test_cancel_stops_early():
    asked = []

    def cancel():
        asked.append(1)
        return len(asked) == 3

    with pytest.raises(api.SimulationCancelled, match="cancelled at t = "):
        api.simulate(scenario(sim={"t_end_s": 1e6, "record_dt_s": 60}), cancel=cancel)
    assert len(asked) == 3


def test_describe_values_are_finite_numbers():
    for s in by_path(scenario()).values():
        if s.kind == "number" and s.value is not None:
            assert math.isfinite(s.value)
