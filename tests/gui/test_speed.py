"""What keeps the window quick while a slider moves."""

import time

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from bathsim import api
from bathsim.gui import plots, workbench
from gui.test_settings_panel import slider
from gui.waiting import settle, until

KI = "controller.params.Ki"


def spy(monkeypatch, owner, name):
    calls = []
    original = getattr(owner, name)

    def wrapper(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, name, wrapper)
    return calls


def show_a_new_run(window, value):
    """Change Ki, and stop waiting as soon as the plots have the new curve."""
    before = window.bench.run
    window.bench.session.set_value(KI, value)
    until(lambda: window.bench.run is not before)


def test_old_scores_stay_greyed_out_until_the_new_ones_are_ready(window, monkeypatch):
    monkeypatch.setattr(workbench.Workbench, "_score_next", lambda self: None)
    old = window.bench.scores
    show_a_new_run(window, 0.0003)
    bench, cell = window.bench, window.runs.table.item(0, 2)
    assert bench.run.scores is None and bench.scores is old and bench.scores_are_old
    assert cell.text() == api.format_score("overshoot_C", old.get(0, "overshoot_C"))
    assert cell.foreground().color() == QColor(window.themes.theme.dim)
    monkeypatch.undo()
    bench._score_next()
    settle(window)
    cell = window.runs.table.item(0, 2)
    assert not bench.scores_are_old and bench.scores is bench.run.scores is not old
    assert cell.text() == api.format_score("overshoot_C", bench.scores.get(0, "overshoot_C"))
    assert cell.foreground().color() == QColor(window.themes.theme.text)


def test_a_run_pinned_before_it_has_scores_still_gets_them(window):
    show_a_new_run(window, 0.0003)
    window.pin_action.trigger()
    pinned = window.bench.pins["Run 1"].run
    assert pinned.scores is None
    show_a_new_run(window, 0.0001)
    settle(window)
    assert pinned.scores is not None and window.bench.run.scores is not None


def test_a_drag_is_not_scored_and_checks_little(window, monkeypatch):
    scored = spy(monkeypatch, api.SimResult, "metrics")
    checked = spy(monkeypatch, api.Session, "check")
    shown = []
    window.bench.run_changed.connect(lambda: shown.append(window.bench.run))
    moves = 40
    for i in range(moves):
        window.bench.session.set_value(KI, 1e-5 * (i + 1))
        QApplication.processEvents()
        time.sleep(0.01)
    assert scored == [] and len(checked) < moves
    settle(window)
    assert len(scored) == 1 and shown[-1] is window.bench.run
    assert window.bench.run.result.scenario.controller.params["Ki"] == 1e-5 * moves


def test_the_number_beside_a_slider_does_not_wait_for_the_run(window):
    slider(window, KI).moved.emit(0.00004)
    assert window.settings.rows[KI].field.value() == 0.00004


def test_moving_the_view_draws_every_plot_once(app, prefs, scenario_file, monkeypatch):
    from bathsim.gui.app import make_window
    from gui.conftest import delete

    drawn = []
    original = plots.pg.PlotWidget.paintEvent

    def paint(self, event):
        drawn.append(self)
        original(self, event)

    monkeypatch.setattr(plots.pg.PlotWidget, "paintEvent", paint)
    window = make_window(app, prefs)
    window.show()
    window.open_file(scenario_file)
    settle(window)
    for _ in range(5):
        QApplication.processEvents()
    drawn.clear()
    window.axis.set_range(0.5, 2)
    for _ in range(5):
        QApplication.processEvents()
    assert sorted(map(id, drawn)) == sorted(id(p.view) for p in window.plots.values())
    window.close()
    delete(window)
