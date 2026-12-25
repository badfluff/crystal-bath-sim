"""Recipes, points, room temperatures, and how scenarios use them."""

from pathlib import Path

import numpy as np
import pytest

from bathsim import api
from bathsim.core.issues import ValidationError
from bathsim.core.model import Env
from bathsim.core.scenario import Scenario
from bathsim.core.signals import PiecewiseConstant
from bathsim.profiles.recipe import HoldSegment, RampSegment, Recipe, StepSegment
from bathsim.profiles.rooms import ConstantRoom, DayNight
from bathsim.profiles.setpoints import Constant, Ramp, Step

H = 3600.0
LOGS = Path(__file__).resolve().parents[1] / "data" / "logs"
SEGMENTS = [
    {"kind": "step", "to_C": 55, "duration_h": 3},
    {"kind": "ramp", "to_C": 35, "rate_C_per_h": 0.5},
    {"kind": "hold", "duration_h": 6},
    {"kind": "ramp", "to_C": 36, "rate_C_per_h": 2},
]


def scenario(setpoint, base_dir=None, **sections):
    data = {"controller": {"name": "firmware_pid"}, "setpoint": setpoint, **sections}
    return Scenario.from_dict(data, base_dir)


def recipe(*segments, **sections):
    return scenario({"kind": "recipe", "segments": list(segments or SEGMENTS)}, **sections)


def paths(scn):
    return {i.path for i in api.validate(scn)}


# ---- targets -----------------------------------------------------------------------------


def test_recipe_values_and_slopes_at_every_corner():
    r = Recipe([StepSegment(55, 3), RampSegment(35, 0.5), HoldSegment(6), RampSegment(36, 2)])
    e = 1e-3
    corners = {0: (55, 0), 3: (55, -0.5), 43: (35, 0), 49: (35, 2), 49.5: (36, 0)}
    for h, (T, rate) in corners.items():
        assert r.value(h * H) == pytest.approx(T, abs=1e-9)
        assert r.rate(h * H) == rate
        assert r.value(h * H + e) == pytest.approx(T, abs=1e-5)
        if h:
            assert r.value(h * H - e) == pytest.approx(T, abs=1e-5)
    assert r.value(23 * H) == pytest.approx(45)
    assert r.end_s == 49.5 * H and r.value(1e9) == 36
    assert len(r.pieces()) == 5  # one per segment, then the final target


def test_a_later_step_jumps():
    r = Recipe([StepSegment(50, 1), StepSegment(40, 1)])
    assert r.value(H - 1e-6) == 50 and r.value(H) == 40


def test_flat_ramp_takes_no_time():
    r = Recipe([StepSegment(50, 1), RampSegment(50, 0.5), HoldSegment(1)])
    assert r.end_s == 2 * H and r.rate(1.5 * H) == 0 and r.value(1.5 * H) == 50


def test_recipe_agrees_with_the_plain_ramp():
    a = Ramp(from_C=50, to_C=46, rate_C_per_h=0.5, start_s=H)
    b = Recipe([StepSegment(50, 1), RampSegment(46, 0.5)])
    t = np.linspace(0, 12 * H, 1001)
    assert [a.value(x) for x in t] == pytest.approx([b.value(x) for x in t], abs=1e-12)
    assert a.end_s == b.end_s == 9 * H


def test_ends_and_slopes_of_simple_targets():
    assert Constant().end_s is None and Step().end_s is None
    assert Step(at_s=0).value(0) == Step().p.to_C
    heating = Ramp(from_C=30, to_C=40, rate_C_per_h=5, start_s=60)
    assert [heating.rate(t) for t in (0, 60, 1e9)] == [0, 5, 0]


def test_recipe_from_python_checks_its_segments():
    with pytest.raises(ValidationError, match=r"segments\[1\].rate_C_per_h"):
        Recipe([StepSegment(50, 1), RampSegment(40, -1)])
    with pytest.raises(ValidationError, match="first segment must be a step"):
        Recipe([HoldSegment(1)])


# ---- recipes in a scenario ---------------------------------------------------------------


def test_run_lasts_as_long_as_the_recipe_and_the_controller_sees_the_slope():
    scn = recipe(
        {"kind": "step", "to_C": 50, "duration_h": 0.1},
        {"kind": "ramp", "to_C": 49, "rate_C_per_h": 10},
        initial={"mode": "steady", "T_probe": 50, "T_room": 21},
    )
    assert api.validate(scn) == []
    r = api.simulate(scn)
    assert r.t[-1] == pytest.approx(0.2 * H)
    assert r["setpoint"][0] == 50 and r["setpoint"][-1] == pytest.approx(49)
    assert api.simulate(scn.with_value("sim.t_end_s", 60)).t[-1] == 60


def test_context_carries_the_slope():
    class Spy(api.Controller):
        Params = api.CONTROLLERS.get("constant_duty").Params

        def reset(self, initial_duty=0.0):
            self.rates = []

        def update(self, ctx):
            self.rates.append((ctx.t, ctx.setpoint_rate))
            return 0.1

    spy = Spy()
    ramp = Ramp(from_C=50, to_C=49, rate_C_per_h=6, start_s=100)
    api.run_closed_loop("empirical_fopdt", spy, ramp, api.InitialConditions.rest(20), 200)
    assert all(rate == (-6 if t >= 100 else 0) for t, rate in spy.rates)


def test_segment_values_can_be_changed_by_path():
    scn = recipe()
    new = scn.with_value("setpoint.segments[1].rate_C_per_h", 1.0)
    assert new.setpoint.params["segments"][1]["rate_C_per_h"] == 1.0
    assert scn.setpoint.params["segments"][1]["rate_C_per_h"] == 0.5
    assert len(scn.with_value("setpoint.segments[2]", None).setpoint.params["segments"]) == 3
    whole = scn.with_value("setpoint", {"kind": "constant", "T_C": 40})
    assert whole.setpoint.name == "constant"


@pytest.mark.parametrize(
    "path, message",
    [
        ("setpoint.segments[9].to_C", "has 4 entries"),
        ("setpoint.segments.to_C", "not a table"),
        ("setpoint.kind[0]", "not a list"),
        ("setpoint.segments[x].to_C", "expected a path"),
        ("setpoint.segments[-1].to_C", "expected a path"),
        ("sim", "expected section.setting"),
        ("", "expected a path"),
    ],
)
def test_bad_paths(path, message):
    with pytest.raises(ValidationError, match=message):
        recipe().with_value(path, 1)


def test_recipe_survives_a_round_trip(tmp_path):
    scn = recipe(room={"kind": "day_night", "mean_C": 21})
    assert api.load_scenario(api.save_scenario(scn, tmp_path / "r.toml")) == scn


def test_recipe_mistakes_are_all_reported():
    scn = recipe(
        {"kind": "hold", "duration_h": -1},
        {"kind": "ramp", "to_C": "hot"},
        {"kind": "wait"},
        {"to_C": 5},
        {"kind": "step", "to_C": 50, "duration_h": 1, "typo": 1},
    )
    assert paths(scn) == {
        "setpoint.segments[0].kind", "setpoint.segments[0].duration_h",
        "setpoint.segments[1].to_C", "setpoint.segments[1].rate_C_per_h",
        "setpoint.segments[2].kind", "setpoint.segments[3].kind", "setpoint.segments[4].typo",
    }  # fmt: skip


@pytest.mark.parametrize("segments", [[], "step", [1], None])
def test_recipe_needs_a_list_of_segments(segments):
    assert paths(scenario({"kind": "recipe", "segments": segments})) == {"setpoint.segments"}


def test_a_target_without_an_end_needs_a_run_length():
    assert paths(scenario({"kind": "constant"})) == {"sim.t_end_s"}


# ---- points ------------------------------------------------------------------------------


def built(setpoint, base_dir=None):
    sp, issues = api.SETPOINTS.get("points").from_spec(setpoint, base_dir)
    assert issues == []
    return sp


def test_points_are_joined_and_repeated_times_jump():
    sp = built({"t_h": [1, 3, 3, 5], "T_C": [50, 40, 60, 60]})
    assert [sp.value(h * H) for h in (0, 1, 2, 3, 4, 9)] == [50, 50, 45, 60, 60, 60]
    assert sp.rate(2 * H) == pytest.approx(-5) and sp.rate(0) == 0 and sp.end_s == 5 * H
    assert built({"t_h": [0], "T_C": [42]}).value(99) == 42


def test_points_from_files(tmp_path):
    (tmp_path / "a.csv").write_text("t_h,T_C,other\n0,50,1\n1,,2\n2,40,3\n")
    assert built({"file": "a.csv"}, tmp_path).value(H) == 45
    assert built({"file": "a.csv", "column": "other"}, tmp_path).value(H) == 2
    log = built({"file": str(LOGS / "session_2.csv"), "column": "target"})
    run = api.load_log(LOGS / "session_2.csv")
    assert log.value(run.t_s[500]) == run.target_C[500]


def test_file_paths_survive_saving_elsewhere(tmp_path):
    (tmp_path / "a.csv").write_text("t_s,T_C\n0,30\n600,31\n")
    points = {"kind": "points", "file": "a.csv"}
    scn = scenario(points, tmp_path, room=points)
    moved = api.load_scenario(api.save_scenario(scn, tmp_path / "sub" / "s.toml"))
    assert moved.setpoint.params["file"] == moved.room.params["file"] == "../a.csv"
    assert api.validate(moved) == []


@pytest.mark.parametrize(
    "spec, where",
    [
        ({}, {"t_h", "T_C"}),
        ({"t_h": [0, 1], "T_C": [50]}, {"T_C"}),
        ({"t_h": [1, 0], "T_C": [50, 50]}, {"t_h"}),
        ({"t_h": [0, 1], "T_C": [50, 500]}, {"T_C"}),
        ({"t_h": [0, "x"], "T_C": [50, 50]}, {"t_h"}),
        ({"t_h": [], "T_C": []}, {"t_h", "T_C"}),
        ({"file": "none.csv"}, {"file"}),
        ({"file": 3}, {"file"}),
        ({"file": str(LOGS / "session_2.csv"), "column": "nope"}, {"file"}),
        ({"file": "a.csv", "t_h": [0]}, {"file"}),
        ({"column": "T_C"}, {"file"}),
        ({"t_h": [0], "T_C": [50], "typo": 1}, {"typo"}),
    ],
)
def test_points_mistakes(spec, where):
    found = paths(scenario({"kind": "points", **spec}, sim={"t_end_s": 60}))
    assert found == {f"setpoint.{w}" for w in where}


# ---- room temperature --------------------------------------------------------------------


def test_day_night_cycle():
    room = DayNight(mean_C=21, swing_C=4, warmest_at_h=16)
    assert room.value(16 * H) == pytest.approx(23) and room.value(4 * H) == pytest.approx(19)
    assert room.value(40 * H) == pytest.approx(23)


def test_one_minute_room_steps_are_fine_enough():
    room, init = DayNight(mean_C=20.6, swing_C=6), api.InitialConditions.rest(20.6)
    t = np.arange(0, 8 * H, 10.0)
    fine = PiecewiseConstant(t, [Env(room.value(x + 5)) for x in t.tolist()])
    a, b = (
        api.run_open_loop("theoretical_4node", init, 25.0, 8 * H, env=env, record_dt=60)
        for env in (room.signal(8 * H), fine)
    )
    assert np.abs(a["T_probe"] - b["T_probe"]).max() < 1e-4


def test_room_section_drives_the_plant_and_the_start():
    room = {"kind": "points", "t_h": [0, 0.5], "T_C": [18, 28]}
    scn = scenario({"kind": "constant"}, room=room, sim={"t_end_s": 1800, "record_dt_s": 60})
    r = api.simulate(scn)
    assert r["T_probe"][0] == r["T_room"][0] == pytest.approx(18, abs=0.2)
    assert r["T_room"] == pytest.approx(18 + 10 * r.t / 1800, abs=0.2)
    flat = scn.with_value("room", {"kind": "constant", "T_C": 21})
    plain = scn.with_value("room", None).with_value("initial.T_room", 21)
    assert np.array_equal(api.simulate(flat)["T_probe"], api.simulate(plain)["T_probe"])


def test_room_temperature_is_given_only_once():
    both = scenario(
        {"kind": "constant"}, room={"kind": "constant"}, initial={"T_room": 20}, sim={"t_end_s": 60}
    )
    assert paths(both) == {"initial.T_room"}
    assert paths(both.with_value("room.kind", "zigzag")) == {"room.kind", "initial.T_room"}
    assert paths(both.with_value("initial", None).with_value("room.T_C", 999)) == {"room.T_C"}


def test_rooms_are_listed():
    assert [e.name for e in api.list_rooms()] == ["constant", "day_night", "points"]
    assert ConstantRoom(T_C=19).value(5) == 19
