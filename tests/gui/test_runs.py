"""Pinned runs, the runs table, and the table of all scores."""

import math

import pytest
from PySide6.QtCore import Qt

from bathsim import api
from bathsim.gui.compare import best, columns_for, differences
from bathsim.gui.workbench import MOST_PINS
from gui.waiting import settle


def change(window, path, value):
    window.bench.session.set_value(path, value)
    settle(window)


def texts(table, row):
    return [table.item(row, i).text() for i in range(table.columnCount() - 1)]


def test_best_marks_the_lowest_unless_all_are_equal():
    assert best([2, 1, 1, math.nan]) == {1, 2}
    assert best([1, 1]) == set() and best([1, math.nan]) == set() and best([]) == set()
    assert best([math.inf, 3]) == {1}  # never settled


def test_pinning_adds_a_row_and_a_curve(window):
    window.pin_action.trigger()
    change(window, "controller.params.Kp", 0.2)
    table = window.runs.table
    assert table.rowCount() == 2
    assert texts(table, 0)[:2] == ["Current", ""]
    assert texts(table, 1)[:2] == ["Run 1", "Kp 0.05"]
    curves = window.curves()
    assert list(curves) == ["current", "pin Run 1"]
    assert [c.color for c in curves.values()] == [0, 1]
    pinned, now = window.bench.pins["Run 1"].run, window.bench.run
    assert texts(table, 1)[2] == api.format_score(
        "overshoot_C", pinned.scores.get(0, "overshoot_C")
    )
    assert pinned is not now


def test_columns_follow_the_recipe(window):
    titles = [c.title for c in columns_for(window.bench.run.scores)]
    assert titles == ["Overshoot", "Settled after", "Rate error", "Reversals"]
    window.settings.recipe.add_button.click()
    window.bench.session.set_value(
        "setpoint.segments",
        [
            *window.bench.session.scenario.setpoint.params["segments"],
            {"kind": "ramp", "to_C": 25, "rate_C_per_h": 2},
        ],
    )
    settle(window)
    titles = [c.title for c in window.runs.columns]
    assert "Rate error, seg. 2" in titles and "Rate error, seg. 4" in titles


def test_renaming_hiding_and_removing(window):
    bench, table = window.bench, window.runs.table
    bench.pin()
    bench.pin()
    table.item(1, 0).setText("Old gains")
    assert list(bench.pins) == ["Old gains", "Run 2"]
    table.item(2, 0).setText("Old gains")  # taken
    assert list(bench.pins) == ["Old gains", "Run 2"] and table.item(2, 0).text() == "Run 2"
    table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    assert list(window.curves()) == ["current", "pin Run 2"]
    table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    assert list(window.curves()) == ["pin Run 2"]
    bench.unpin("Old gains")
    assert table.rowCount() == 2 and bench.pins["Run 2"].color == 2  # keeps its color
    bench.pin()
    assert bench.pins["Run 1"].color == 1  # the free one


def test_there_is_a_limit(window, warnings):
    for _ in range(MOST_PINS):
        window.pin()
    window.pin()
    assert len(window.bench.pins) == MOST_PINS and "Remove one first" in warnings[0]


def test_restore_can_be_undone(window):
    window.pin()
    change(window, "controller.params.Kp", 0.2)
    window.bench.restore("Run 1")
    settle(window)
    assert window.bench.session.scenario.controller.params.get("Kp", 0.05) == 0.05
    window.undo_action.trigger()
    settle(window)
    assert window.bench.session.scenario.controller.params["Kp"] == 0.2


def test_runs_with_other_segments_have_no_scores(window):
    window.pin()
    window.settings.recipe.add_button.click()
    settle(window)
    table = window.runs.table
    assert set(texts(table, 1)[2:]) == {"-"}
    assert "other segments" in table.item(1, 2).toolTip()
    assert [name for name, *_ in window.scores.runs()] == ["Current"]


def test_pins_survive_another_file(window, scenario_file):
    window.pin()
    assert window.open_file(scenario_file)
    settle(window)
    assert list(window.bench.pins) == ["Run 1"]


def test_differences(window):
    window.pin()
    before = window.bench.run.result
    assert differences(before, before) == "same settings"
    change(window, "setpoint.segments[1].to_C", 26)
    change(window, "controller.params.Kp", 0.1)
    text = differences(before, window.bench.run.result)
    assert "segment 2 to" in text and "Kp 0.05" in text


def test_all_scores_follow_the_chosen_segment(window):
    window.docks["scores"].raise_()
    settle(window)
    table = window.scores.table

    def first_column():
        return [table.item(i, 0).text() for i in range(table.rowCount())]

    assert sum("·" in t for t in first_column()) == 2
    window.segments.choose(1)
    assert sum("·" in t for t in first_column()) == 1 and first_column()[0].startswith("2 · Ramp")
    values = [table.item(i, 2).text() for i in range(1, table.rowCount())]
    window.scores.source.chosen.emit("measured")
    assert values != [table.item(i, 2).text() for i in range(1, table.rowCount())]


def test_the_plots_keep_most_of_the_height(window):
    assert window.docks["temperature"].height() > 150
    assert window.docks["runs"].height() < 250


@pytest.mark.parametrize("name", ["overshoot_C", "settling_h"])
def test_scores_have_text(name):
    assert api.format_score(name, math.inf) == "not settled"
    assert api.format_score(name, None) == "-"
