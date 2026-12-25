"""Editing recipes: the list operations, the table, and the segment bar."""

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from bathsim import api
from bathsim.gui import segments as seg
from gui.waiting import pump, settle

STEP = {"kind": "step", "to_C": 55, "duration_h": 4}
RAMP = {"kind": "ramp", "to_C": 45, "rate_C_per_h": 0.25}
HOLD = {"kind": "hold", "duration_h": 3}
RECIPE = [STEP, RAMP, HOLD]


def valid(segments):
    scn = api.Scenario.from_dict(
        {
            "controller": {"name": "firmware_pid"},
            "setpoint": {"kind": "recipe", "segments": segments},
        }
    )
    return api.validate(scn) == []


def test_rows_work_out_what_is_missing():
    rows = seg.rows_of([*RECIPE, {**RAMP, "to_C": 55, "rate_C_per_h": 2}])
    assert [r.hours for r in rows] == [4, 40, 3, 5]
    assert [r.to_C for r in rows] == [55, 45, 45, 55]


@pytest.mark.parametrize(
    "broken", [None, "x", [1], [{}], [{**STEP, "to_C": "hot"}, RAMP], [STEP, {"kind": "ramp"}]]
)
def test_rows_survive_mistakes(broken):
    seg.rows_of(broken)


def test_every_change_of_kind_is_valid():
    for i in (1, 2):
        for kind in seg.KINDS:
            assert valid(seg.with_kind(RECIPE, i, kind)), (i, kind)
    assert seg.with_kind(RECIPE, 1, "hold")[1] == {"kind": "hold", "duration_h": 40}


def test_adding_moving_and_removing():
    for i in range(4):
        assert valid(seg.added(RECIPE, i))
    assert valid(seg.added([], 0))
    assert seg.moved(RECIPE, 1, 2) == [STEP, HOLD, RAMP]
    assert seg.moved(RECIPE, 2, 3) is None and seg.moved(RECIPE, 0, -1) is None
    assert seg.moved(RECIPE, 1, 0) is None and seg.removed(RECIPE, 0) is None
    assert seg.removed(RECIPE, 2) == [STEP, RAMP] and seg.removed([STEP], 0) is None


def test_the_table_edits_the_scenario(window):
    table = window.settings.recipe
    assert [r.boxes["duration_h"].text() for r in table.rows] == ["2", "2"]
    assert table.rows[1].boxes["duration_h"].isReadOnly()
    box = table.rows[1].boxes["to_C"]
    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, "27")
    QTest.keyClick(box, Qt.Key.Key_Return)
    settle(window)
    assert window.bench.session.scenario.setpoint.params["segments"][1]["to_C"] == 27
    assert table.rows[1].boxes["duration_h"].text() == "3"
    assert table.rows[1].number.text() == "•2" and table.rows[0].number.text() == "1"
    table.add_button.click()
    settle(window)
    assert len(table.rows) == 3 and window.axis.end_h == pytest.approx(9)
    enabled = {a.text(): a.isEnabled() for a in table.menu(0).actions()}
    assert enabled == {
        "Insert above": True,
        "Insert below": True,
        "Move up": False,
        "Move down": False,
        "Remove": False,
    }
    next(a for a in table.menu(2).actions() if a.text() == "Remove").trigger()
    settle(window)
    assert len(table.rows) == 2


def test_a_bad_value_in_the_table_turns_red(window):
    table = window.settings.recipe
    table.edit_value(1, "rate_C_per_h", -1)
    pump(window)
    assert table.rows[1].boxes["rate_C_per_h"].property("bad")
    assert window.settings.problems.isHidden()
    window.undo_action.trigger()
    settle(window)
    assert not table.rows[1].boxes["rate_C_per_h"].property("bad")


def test_the_table_is_only_there_for_recipes(window):
    window.settings._choose("setpoint.kind", "constant")
    settle(window)
    assert window.settings.recipe.isHidden() and window.segments.isHidden()
    window.settings._choose("setpoint.kind", "recipe")
    settle(window)
    assert not window.settings.recipe.isHidden()


def test_clicking_the_bar_zooms_to_a_segment(window):
    bar = window.segments
    chosen = []
    bar.chosen.connect(chosen.append)

    def click(i):
        box = dict(bar.boxes())[i]
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=box.center().toPoint())

    click(1)
    assert window.axis.range == pytest.approx((2, 4)) and bar.selected == 1
    assert [i for i, _ in bar.boxes()] == [1]
    click(1)
    assert window.axis.is_whole and bar.selected is None
    click(0)
    window.axis.set_range(0.5, 1)  # moved by hand
    assert chosen == [1, None, 0, None]
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=QPoint(2, 5))  # beside the bar
    assert bar.selected is None


def test_a_chosen_segment_stays_in_view_when_it_changes(window):
    window.segments.choose(1)
    window.settings.recipe.edit_value(1, "to_C", 27)
    settle(window)
    assert window.segments.selected == 1 and window.axis.range == pytest.approx((2, 5))
