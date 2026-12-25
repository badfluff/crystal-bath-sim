"""The reference scenarios run, and together they cover every block."""

from pathlib import Path

import numpy as np
import pytest

from bathsim import api
from bathsim.profiles.recipe import SEGMENTS

FOLDER = Path(__file__).resolve().parents[1] / "configs" / "reference"
SCENARIOS = {p.stem: api.load_scenario(p) for p in sorted(FOLDER.glob("*.toml"))}


def used(pick):
    return {pick(s) for s in SCENARIOS.values()} - {None}


def registered(entries):
    return {e.name for e in entries}


def test_every_block_is_covered():
    assert used(lambda s: s.model.name) == registered(api.list_models())
    assert used(lambda s: s.controller.name) == registered(api.list_controllers())
    assert used(lambda s: s.setpoint.name) == registered(api.list_setpoints())
    assert used(lambda s: s.sensor.name) == registered(api.list_sensors())
    assert used(lambda s: s.actuator.name) == registered(api.list_actuators())
    assert used(lambda s: s.room and s.room.name) == registered(api.list_rooms())
    assert used(lambda s: s.solver.name) == registered(api.list_solvers()) - {"scipy"}
    assert used(lambda s: s.initial.mode) == {"rest", "steady", "explicit"}
    assert used(lambda s: s.sim.decide_on) == {"period", "reading"}
    segments = [x for s in SCENARIOS.values() for x in s.setpoint.params.get("segments", [])]
    assert {x["kind"] for x in segments} == set(SEGMENTS)


@pytest.mark.parametrize("name", SCENARIOS)
def test_reference_runs(name):
    scn = SCENARIOS[name]
    assert api.validate(scn) == []
    r = api.simulate(scn)
    assert np.isfinite(r["T_probe"]).all()
    assert np.ptp(r["T_probe"]) > 0.1  # something happens
    assert r.meta["sensor_params"].get("noise_std_C", 0) == 0
