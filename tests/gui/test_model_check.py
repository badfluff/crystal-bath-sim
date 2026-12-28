"""The model check in the window."""

import math

import pytest

from bathsim import api
from bathsim.gui.compare import worst
from gui.waiting import settle, until


@pytest.fixture
def check(window):
    window.docks["check"].raise_()
    finished(window)
    return window.check


def finished(window):
    settle(window)
    until(lambda: window.check.watched and not window.check.running)
    assert not window.check.outdated


def table_of(window):
    return window.docks["check"].widget().table


def test_worst():
    assert worst([1, 3, 3, math.nan]) == {1, 2} and worst([1, math.inf]) == {1}
    assert worst([2, 2]) == set() and worst([]) == set()


def test_nothing_runs_until_someone_looks(window):
    assert not window.check.watched and window.check.rows == [] and not window.check.running


def test_every_model_has_scores_and_a_curve(window, check):
    names = [e.name for e in api.list_models()]
    assert sorted(r.name for r in check.rows) == names
    assert check.rows[0].name == "empirical_sopdt" and check.rows[0].run is window.bench.run
    curves = window.curves()
    assert len(curves) == len(names)
    assert len({c.color for c in curves.values()}) == len(names)
    table = table_of(window)
    column = [table.item(i, 1).text() for i in range(table.rowCount())]
    assert sum("▲" in text for text in column) >= 1 and "…" not in column
    window.docks["runs"].raise_()
    until(lambda: not check.watched)
    assert list(window.curves()) == ["current"]


def test_it_follows_the_newest_run(window, check):
    old = check.rows[1].run
    for gain in (0.06, 0.07, 0.08):
        window.bench.session.set_value("controller.params.Kp", gain)
        settle(window)
    finished(window)
    assert check.rows[1].run is not old
    assert {r.run.result.scenario.controller.params["Kp"] for r in check.rows} == {0.08}


def test_hiding_a_model_lasts(window, check):
    name = check.rows[1].name
    check.set_visible(name, False)
    assert f"model {name}" not in window.curves()
    window.bench.session.set_value("controller.params.Kp", 0.06)
    finished(window)
    assert f"model {name}" not in window.curves()


def test_a_model_that_fails_says_why(window, check, monkeypatch):
    def fake(scenario, names, on_done, cancel):
        on_done(names[0], ValueError("can't get that hot"))

    monkeypatch.setattr(api, "check_models", fake)
    window.bench.session.set_value("controller.params.Kp", 0.06)
    finished(window)
    table = table_of(window)
    assert table.item(1, 1).text() == "can't get that hot" and table.columnSpan(1, 1) > 1
    assert f"model {check.rows[1].name}" not in window.curves()
    monkeypatch.undo()
    window.bench.session.set_value("controller.params.Kp", 0.07)
    finished(window)
    assert table.columnSpan(1, 1) == 1 and "hot" not in table.item(1, 1).text()


def test_switching_to_a_model(window, check):
    table_of(window).cellWidget(1, table_of(window).columnCount() - 1).click()
    name = check.rows[1].name
    until(lambda: window.bench.session.scenario.model.name == name)
    finished(window)
    assert check.rows[0].name == name


def test_closing_while_it_runs(window, check):
    window.bench.session.set_value("controller.params.Kp", 0.06)
    settle(window)
    check._start()
    assert check.running
    check.close()
    assert not check.running
