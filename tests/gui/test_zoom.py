"""Zooming in by dragging over a plot, and going back."""

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bathsim.gui.plots import Scale

LEFT, RIGHT = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
NO_KEY, SHIFT = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier


def at(plot, x, y):
    """A point in the plot, as parts of its width and height from the top left."""
    box = plot.view.getPlotItem().vb.sceneBoundingRect()
    return plot.view.mapFromScene(
        QPointF(box.left() + x * box.width(), box.top() + y * box.height())
    )


class Drag:
    """A drag that is still going on. It ends with :meth:`release`."""

    def __init__(self, plot, start, end, button=LEFT, key=NO_KEY):
        self.view, self.end, self.button, self.key = plot.view.viewport(), end, button, key
        QTest.mouseMove(self.view, start)
        QTest.mousePress(self.view, button, key, start)
        for part in range(1, 6):
            self.move(start + (end - start) * part / 5)

    def move(self, to):
        # QTest.mouseMove doesn't say which button is down.
        QTest.qWait(12)  # pyqtgraph skips faster moves
        where = QPointF(self.view.mapToGlobal(to))
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(to),
            where,
            Qt.MouseButton.NoButton,
            self.button,
            self.key,
        )
        QApplication.sendEvent(self.view, event)

    def release(self):
        QTest.mouseRelease(self.view, self.button, self.key, self.end)


def drag(plot, x0, y0, x1, y1, **how):
    Drag(plot, at(plot, x0, y0), at(plot, x1, y1), **how).release()


def height(plot):
    return plot.view.viewRange()[1]


def test_a_sideways_drag_zooms_all_plots_to_a_time(window):
    error = window.plots["error"]
    drag(error, 0.75, 0.5, 0.25, 0.55)  # from right to left works too
    assert window.axis.range == pytest.approx((1, 3), abs=0.03)
    assert all(p.scale == Scale() for p in window.plots.values())
    assert height(error)[0] > -1  # fitted to what is in view now


def test_an_upright_drag_changes_the_height_of_that_plot_only(window):
    plot = window.plots["temperature"]
    lo, hi = height(plot)
    drag(plot, 0.5, 0.25, 0.505, 0.75)
    span = (lo + 0.25 * (hi - lo), lo + 0.75 * (hi - lo))
    assert height(plot) == pytest.approx(span, abs=0.03 * (hi - lo))
    assert window.axis.is_whole and window.plots["error"].scale == Scale()


def test_a_box_changes_both_and_zoom_back_undoes_one_at_a_time(window):
    plot, back = window.plots["temperature"], window.back_action
    assert not back.isEnabled()
    drag(plot, 0.25, 0.2, 0.75, 0.8)
    first = window.axis.range, height(plot)
    assert first[0] == pytest.approx((1, 3), abs=0.03) and plot.scale.by_hand
    assert window.plots["error"].scale == Scale()
    drag(plot, 0.25, 0.2, 0.75, 0.8)
    assert window.axis.range == pytest.approx((1.5, 2.5), abs=0.03)
    back.trigger()
    assert (window.axis.range, height(plot)) == first
    back.trigger()
    assert window.axis.is_whole and plot.scale == Scale() and not back.isEnabled()


def test_the_area_is_shaded_in_all_plots_and_escape_cancels(window):
    plot, other = window.plots["error"], window.plots["duty"]
    going = Drag(plot, at(plot, 0.25, 0.2), at(plot, 0.75, 0.8))
    own, their = plot._selection.rect(), other._selection.rect()
    assert plot._selection.isVisible() and other._selection.isVisible()
    assert own.left() == their.left() == pytest.approx(1, abs=0.03)
    assert own.height() < 0.7 * (height(plot)[1] - height(plot)[0])
    assert their.height() == pytest.approx(height(other)[1] - height(other)[0])
    QTest.keyClick(plot.view, Qt.Key.Key_Escape)
    assert not plot._selection.isVisible() and not other._selection.isVisible()
    going.move(at(plot, 0.9, 0.9))
    assert not plot._selection.isVisible()
    going.release()
    assert window.axis.is_whole and plot.scale == Scale() and not window.back_action.isEnabled()
    drag(plot, 0.25, 0.5, 0.75, 0.5)  # the next one works again
    assert not window.axis.is_whole and not plot._selection.isVisible()


def test_a_click_or_a_tiny_drag_does_nothing(window):
    plot = window.plots["error"]
    start = at(plot, 0.5, 0.5)
    QTest.mouseClick(plot.view.viewport(), LEFT, pos=start)
    Drag(plot, start, start + QPoint(3, 2)).release()
    assert window.axis.is_whole and plot.scale == Scale() and not window.back_action.isEnabled()


@pytest.mark.parametrize("how", [{"button": RIGHT}, {"key": SHIFT}])
def test_the_right_button_or_shift_moves_through_time(window, how):
    window.axis.set_range(1, 2)
    drag(window.plots["rate"], 0.75, 0.5, 0.25, 0.5, **how)
    assert window.axis.range == pytest.approx((1.5, 2.5), abs=0.03)
    assert not window.back_action.isEnabled()


def test_dragging_past_the_edge_stops_there(window):
    plot = window.plots["error"]
    drag(plot, 0.5, 0.5, 1.05, 0.5)
    assert window.axis.range == pytest.approx((2, 4), abs=0.03)


def test_a_detached_plot_zooms_too(window):
    plot = window.plots["rate"]
    window.docks["rate"].setFloating(True)
    window.docks["rate"].resize(500, 250)
    QTest.qWait(50)
    drag(plot, 0.25, 0.5, 0.75, 0.5)
    assert window.axis.range == pytest.approx((1, 3), abs=0.05)
    assert window.plots["error"].view.viewRange()[0] == pytest.approx(window.axis.range)


def test_a_double_click_shows_everything_again(window):
    plot = window.plots["temperature"]
    drag(plot, 0.25, 0.2, 0.75, 0.8)
    QTest.mouseDClick(plot.view.viewport(), LEFT, pos=at(plot, 0.5, 0.5))
    assert window.axis.is_whole and plot.scale == Scale() and not window.back_action.isEnabled()
