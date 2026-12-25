"""Switching blocks: whatever is picked, the scenario stays valid and similar."""

import pytest
from conftest import EXAMPLES

from bathsim import api
from bathsim.gui import edits
from bathsim.gui.workbench import STARTER

KINDS = ("constant", "step", "ramp", "recipe", "points")


def apply(scn, changes):
    session = api.Session(scn)
    session.set_values(changes)
    assert session.issues == []
    return session.scenario


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_every_choice_stays_valid(path):
    scn = api.load_scenario(path)
    for first in KINDS:
        changed = apply(scn, edits.target_kind(scn, first))
        for second in KINDS:
            apply(changed, edits.target_kind(changed, second))
    for kind in ("day_night", "points", "constant", None):
        changed = apply(scn, edits.room_kind(scn, kind))
        assert edits.room_C(changed) == pytest.approx(edits.room_C(scn))
        for mode in ("steady", "explicit", "rest"):
            started = apply(changed, edits.start_mode(changed, mode))
            for model in api.list_models():
                apply(started, edits.model_name(started, model.name))


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
@pytest.mark.parametrize("kind", ["points", "recipe"])
def test_points_and_recipes_keep_the_curve(path, kind):
    scn = api.load_scenario(path)
    new = apply(scn, edits.target_kind(scn, kind))
    old, now = api.target_of(scn), api.target_of(new)
    end = scn.sim.t_end_s or old.end_s
    assert now.end_s == pytest.approx(end)
    for i in range(1, 100):
        # Rates are rounded to a millionth, so corners may move by less than a second.
        assert now.value(end * i / 100) == pytest.approx(old.value(end * i / 100), abs=1e-3)


def test_the_starter_is_valid():
    assert api.validate(api.Scenario.from_dict(STARTER)) == []
