"""The vertical scales of the plots, and the room they get in the window."""

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabBar

from bathsim.gui.app import make_window, show_qt_message
from bathsim.gui.plots import Scale
from gui.conftest import delete
from gui.waiting import until


def height(plot):
    return plot.view.viewRange()[1]


def on_axis(plot, part=0.5):
    """A point on the vertical axis, ``part`` of the way down."""
    box = plot.view.getPlotItem().vb.sceneBoundingRect()
    return plot.view.mapFromScene(QPointF(box.left() - 30, box.top() + part * box.height()))


def scroll(plot, at, delta):
    view = plot.view.viewport()
    event = QWheelEvent(
        QPointF(at),
        QPointF(view.mapToGlobal(at)),
        QPoint(),
        QPoint(0, delta),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(view, event)


@pytest.mark.parametrize("span", [(0, 4), (0, 1), (1.5, 2.5), (3, 3.2)])
def test_every_plot_fits_all_that_is_in_view(window, span):
    window.axis.set_range(*span)
    trace = window.bench.run.trace
    for key, plot in window.plots.items():
        lo, hi = height(plot)
        for line in (trace.lines[key], trace.targets.get(key)):
            if line is None:
                continue
            t = np.linspace(*span, 500)
            y = np.interp(t, line.t_h, line.y, left=np.nan, right=np.nan)
            y = y[np.isfinite(y)]
            assert lo <= y.min() and y.max() <= hi, key


def test_ignoring_the_heat_up_works_for_all_plots_at_once(window, prefs):
    window.plots["duty"].set_scale(Scale(by_hand=(0, 5)))
    assert height(window.plots["error"])[0] < -5  # the bath starts 10 °C too cold
    window.heat_up_action.setChecked(True)
    assert height(window.plots["error"])[0] > -1
    assert height(window.plots["temperature"])[0] > 25
    assert height(window.plots["rate"])[1] < 10
    assert height(window.plots["duty"])[1] < 60 and window.plots["duty"].scale.by_hand is None
    window.axis.set_range(0, 0.05)  # nothing but heat-up
    assert height(window.plots["error"])[0] < -5
    assert prefs.value("ignore_heat_up", type=bool)


def test_the_plots_own_checkboxes(window):
    window.axis.set_range(3, 3.1)
    duty, error = window.plots["duty"], window.plots["error"]
    assert height(duty)[1] < 90
    duty.option.click()
    assert height(duty)[0] <= 0 and height(duty)[1] >= 100
    error.option.click()
    assert height(error)[0] <= 0 <= height(error)[1]
    assert window.plots["rate"].option.isHidden()


def test_the_mouse_on_the_axis_sets_the_height_and_a_double_click_undoes_it(window):
    plot = window.plots["temperature"]
    times, (lo, hi) = window.axis.range, height(plot)
    scroll(plot, on_axis(plot), 240)
    a, b = height(plot)
    assert lo < a < b < hi and window.axis.range == times
    assert not plot.fit_button.isHidden()

    view, start = plot.view.viewport(), on_axis(plot)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    for dy in (10, 20, 30):
        QTest.mouseMove(view, start + QPoint(0, dy), 20)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=start + QPoint(0, 30))
    c, d = height(plot)
    assert c > a and d - c == pytest.approx(b - a) and window.axis.range == times

    window.axis.set_range(1, 2)
    window.bench.start()
    until(lambda: not window.bench.busy)
    assert height(plot) == [c, d]  # a new run or another time keeps it
    QTest.mouseDClick(view, Qt.MouseButton.LeftButton, pos=start)
    assert plot.scale == Scale() and plot.fit_button.isHidden()
    assert window.axis.range == (1, 2)


def test_scrolling_in_the_plot_still_zooms_in_time(window):
    plot = window.plots["error"]
    scroll(plot, plot.view.viewport().rect().center(), 240)
    lo, hi = window.axis.range
    assert 0 < lo < hi < 4 and plot.scale == Scale()


def test_checkboxes_are_remembered(app, window, prefs):
    window.heat_up_action.setChecked(True)
    window.plots["duty"].option.click()
    window.plots["rate"].set_scale(Scale(by_hand=(0, 1)))
    window.close()
    again = make_window(app, prefs)
    assert again.plots["duty"].scale == Scale(ignore_heat_up=True, option=True)
    assert again.plots["rate"].scale == Scale(ignore_heat_up=True)
    assert again.heat_up_action.isChecked()
    again.close()
    delete(again)


# ---- controller output or relay ---------------------------------------------------------


def test_the_heater_plot_shows_the_output_or_the_relay(app, window, prefs, tmp_path):
    plot = window.plots["duty"]
    trace = window.bench.run.trace
    drawn = next(iter(plot._items.values()))
    assert plot.shown == "duty" and window.plots["error"].choice.isHidden()
    assert len(drawn.getOriginalDataset()[1]) == len(trace.line("duty").y)
    plot.set_scale(Scale(by_hand=(0, 5)))
    plot.choice.setCurrentIndex(1)
    plot.choice.activated.emit(1)
    assert plot.shown == "relay" and plot.scale.by_hand is None
    assert set(drawn.getOriginalDataset()[1]) == {0, 100}
    assert height(plot)[0] <= 0 and height(plot)[1] >= 100
    window.save_picture(tmp_path / "relay.png")
    window.close()
    again = make_window(app, prefs)
    assert again.plots["duty"].shown == "relay"
    assert again.plots["duty"].choice.currentText() == "Heater on/off"
    again.close()
    delete(again)


# ---- room --------------------------------------------------------------------------------


def test_every_plot_labels_the_time(window):
    window.docks["error"].setFloating(True)
    QTest.qWait(20)
    for key, plot in window.plots.items():
        assert plot.view.getPlotItem().getAxis("bottom").isVisible(), key


def test_the_lower_panels_fold_down_to_their_tabs(window):
    runs, plot, fold = window.docks["runs"], window.docks["error"], window.folds["runs"]
    QTest.qWait(20)
    before, tall = plot.height(), runs.height()
    fold.click()
    until(lambda: fold.folded and runs.height() < 40 and plot.height() > before)
    fold.click()
    until(lambda: abs(runs.height() - tall) < 5)
    fold.click()
    until(lambda: fold.folded)
    window.show_panel("messages")  # such as when a controller doesn't compile
    until(lambda: not window.folds["messages"].folded and window.docks["messages"].height() > 100)


def test_the_edge_below_the_plots_can_be_dragged_both_ways(window):
    """Qt can't do this between two of its dock areas, so all panels are in one."""

    def drag(by):
        edge = window.docks["duty"].geometry()
        at, handle = QPoint(edge.center().x(), edge.bottom() + 3), window.windowHandle()
        QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=at)
        for part in range(1, 6):
            QTest.mouseMove(handle, at + QPoint(0, by * part // 5))
            QTest.qWait(10)
        QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=at + QPoint(0, by))
        QTest.qWait(100)

    runs = window.docks["runs"]
    QTest.qWait(20)
    height, plots = runs.height(), {k: window.docks[k].height() for k in window.plots}
    drag(100)
    assert abs(runs.height() - (height - 100)) < 5
    assert all(window.docks[k].height() > old + 10 for k, old in plots.items())  # all of them
    drag(-100)
    assert abs(runs.height() - height) < 5


def test_a_larger_window_gives_its_room_to_the_plots(window):
    def sizes():
        QTest.qWait(20)
        plots = [window.docks[k].height() for k in window.plots]
        return window.docks["runs"].height(), window.docks["settings"].width(), plots

    window.resize(1300, 850)
    runs, settings, plots = sizes()
    for width in range(1300, 1701, 50):  # as when dragging the window's edge
        window.resize(width, 850 + (width - 1300) // 2)
        QApplication.processEvents()
    runs_now, settings_now, plots_now = sizes()
    assert abs(runs_now - runs) < 5 and abs(settings_now - settings) < 5
    assert all(b > a + 30 for a, b in zip(plots, plots_now, strict=True))


def test_resetting_the_layout_leaves_one_row_of_tabs(window):
    window.reset_layout()
    window.reset_layout()
    QApplication.processEvents()
    assert sum(b.isVisible() for b in window.findChildren(QTabBar)) == 1


def test_only_the_timer_message_of_qt_is_hidden(capsys):
    show_qt_message(
        None,
        None,
        "QEventDispatcherWin32Private::registerTimer: Failed to create a precise timer with "
        "interval 20 ms, downgrading to a coarse one...",
    )
    show_qt_message(None, None, "Something else")
    assert capsys.readouterr().err == "Something else\n"
