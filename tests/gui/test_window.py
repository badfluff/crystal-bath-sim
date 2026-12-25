"""The window as a whole: opening files, panels, the time axis and the themes."""

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from bathsim import api
from bathsim.gui.app import make_window
from bathsim.gui.plots import value_at
from bathsim.gui.theme import DARK, LIGHT
from gui.waiting import settle


def test_opening_a_file_runs_and_shows_it(window):
    run = window.bench.run
    assert np.array_equal(
        run.result["T_probe"], api.simulate(window.bench.session.scenario)["T_probe"]
    )
    x, y = window.plots["temperature"]._items["current"].getOriginalDataset()
    assert np.array_equal(x, run.result.t / 3600) and np.array_equal(y, run.result["T_probe"])
    assert window.windowTitle().startswith("short.toml –")
    assert window.axis.range == (0, pytest.approx(4))
    assert "Ran in" in window.status.text()


def test_a_broken_file_is_explained_and_changes_nothing(window, tmp_path, warnings):
    bad = tmp_path / "bad.toml"
    bad.write_text("[controller]\nnme = 3\n", "utf-8")
    before = window.bench.path
    assert not window.open_file(bad) and not window.open_file(tmp_path / "missing.toml")
    assert "controller.nme" in warnings[0] and len(warnings) == 2
    assert window.bench.path == before


def test_a_scenario_with_a_bad_value_opens_and_says_so(window, tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text(window.bench.path.read_text("utf-8").replace("0.00002", "5"), "utf-8")
    assert window.open_file(bad)
    for _ in range(5):
        QApplication.processEvents()
    assert window.bench.run is None and window.bench.status_is_bad
    assert window.plots["error"]._items == {}


def test_all_plots_share_time_even_when_detached(window):
    dock = window.docks["rate"]
    dock.setFloating(True)
    dock.resize(500, 250)
    window.axis.set_range(1.0, 2.5)
    QApplication.processEvents()
    for plot in window.plots.values():
        assert plot.view.viewRange()[0] == pytest.approx([1.0, 2.5])
    window.axis.set_cursor(1.5)
    assert all("1.50 h" in p.header.text() for p in window.plots.values())
    window.axis.set_cursor(None)
    assert not any("1.50 h" in p.header.text() for p in window.plots.values())


def test_the_time_range_stays_inside_the_run(window):
    axis = window.axis
    axis.set_range(-5, 99)
    assert axis.range == (0, axis.end_h)
    axis.set_range(3, 3)
    assert axis.range[0] == 3 and axis.range[1] > 3
    axis.set_range(9, 9)
    assert 0 <= axis.range[0] < axis.range[1] <= axis.end_h
    axis.set_range(1, 2)
    axis.set_end(3)  # a shorter run keeps a view that still fits
    assert axis.range == (1, 2)
    axis.set_end(0.5)
    assert axis.range == (0, 0.5)


def test_the_height_leaves_out_the_heat_up_unless_that_is_all_there_is(window):
    plot = window.plots["error"]
    low, _ = plot.view.viewRange()[1]
    assert low > -1  # the bath starts 10 °C too cold
    window.axis.set_range(0, 0.05)
    assert plot.view.viewRange()[1][0] < -5


def test_the_layout_is_remembered_and_can_be_reset(app, window, prefs, scenario_file):
    window.docks["duty"].close()
    window.docks["error"].setFloating(True)
    window.close()
    again = make_window(app, prefs)
    again.show()
    assert again.docks["duty"].isHidden() and again.docks["error"].isFloating()
    again.reset_layout()
    assert not again.docks["duty"].isHidden() and not again.docks["error"].isFloating()
    again.close()


def test_themes(app, window, prefs):
    window.themes.set_mode("dark")
    assert window.themes.theme is DARK
    plot = window.plots["temperature"]
    assert plot._items["current"].opts["pen"].color().name() == DARK.curves[0]
    assert app.palette().window().color().name() == DARK.window
    assert prefs.value("theme") == "dark"
    window.themes.set_mode("light")
    assert window.themes.theme is LIGHT
    assert plot._items["current"].opts["pen"].color().name() == LIGHT.curves[0]


def test_opening_another_file_right_away_shows_only_the_new_one(window, tmp_path):
    other = tmp_path / "other.toml"
    other.write_text(window.bench.path.read_text("utf-8").replace("to_C = 30", "to_C = 40"))
    window.bench.start()
    window.open_file(other)
    settle(window)
    target = window.bench.run.trace.targets["temperature"]
    assert value_at(target, 0.5) == 40
