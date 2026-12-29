"""The four plots. Each is a panel of its own, and they share one time axis and one cursor."""

from __future__ import annotations

import bisect
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QGraphicsRectItem,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from bathsim.gui.theme import Theme
from bathsim.gui.traces import Line, Trace
from bathsim.gui.widgets import ChoiceBox

#: Pixels. Qt fills the outline of anything wider, which takes about 20 times as long.
LINE_WIDTH = 1
#: Pixels. A drag shorter than this is a click.
LEAST_DRAG = 5
#: Pixels. A drag this far in both directions selects a box. Otherwise only the longer one counts.
LEAST_BOX = 20


@dataclass(frozen=True)
class PlotKind:
    """What one of the plots shows."""

    key: str
    title: str
    unit: str
    digits: int
    #: The automatic scaling never zooms in further than this.
    least_span: float
    #: The checkbox in the title bar, if it has one, and the values it keeps in view.
    option: str = ""
    option_values: tuple[float, ...] = ()
    #: The curves to choose from in the title bar, each with its name. Empty if there is only one,
    #: which then has the plot's own key.
    choices: tuple[tuple[str, str], ...] = ()


KINDS = (
    PlotKind("temperature", "Temperature", "°C", 2, 1.0),
    PlotKind("error", "Error", "°C, bath minus target", 3, 0.1, "Keep zero in view", (0.0,)),
    PlotKind("rate", "Cooling rate", "°C/h", 3, 0.2),
    PlotKind(
        "duty",
        "Heater duty",
        "%",
        1,
        5.0,
        "0 to 100 %",
        (0.0, 100.0),
        (("duty", "Controller output"), ("relay", "Heater on/off")),
    ),
)


@dataclass(frozen=True)
class Scale:
    """How a plot chooses its vertical range. By default, it fits everything in view."""

    ignore_heat_up: bool = False
    #: Whether the plot's own checkbox is ticked. See :attr:`PlotKind.option`.
    option: bool = False
    #: Lowest and highest value, set with the mouse. Everything else is ignored then.
    by_hand: tuple[float, float] | None = None


@dataclass(frozen=True)
class Curve:
    """A run as the plots show it."""

    label: str
    color: int  # position in the theme's list of curve colors
    trace: Trace


@dataclass(frozen=True)
class Selection:
    """The area being dragged over in one plot. None means that this direction doesn't change."""

    plot: TimePlot
    time: tuple[float, float] | None
    height: tuple[float, float] | None


class TimeAxis(QObject):
    """The time range and cursor that all plots share.

    pyqtgraph can link axes too, but it lines plots up on the screen, so plots in windows of
    different width would show slightly different times.
    """

    range_changed = Signal(float, float)
    #: Hours, or None when the mouse isn't over a plot.
    cursor_changed = Signal(object)
    #: The :class:`Selection` that is being dragged, or None.
    selection_changed = Signal(object)
    #: Whether there is a zoom to go back from.
    can_go_back = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        #: What the time range was before each zoom, None for the whole run, and what else to undo.
        self._earlier: list[tuple[tuple[float, float] | None, Callable[[], None]]] = []
        self.end_h = 1.0
        self.range = (0.0, 1.0)
        self.cursor: float | None = None

    def set_end(self, end_h: float) -> None:
        """A run of another length has arrived. A view of everything keeps showing everything."""
        whole = self.is_whole
        changed = end_h != self.end_h
        self.end_h = end_h
        lo, hi = self.range
        if changed and (whole or lo >= end_h):
            self.show_all()
        elif hi > end_h:
            self.set_range(lo, end_h)

    @property
    def is_whole(self) -> bool:
        lo, hi = self.range
        return lo <= 0 and hi >= self.end_h

    def show_all(self) -> None:
        self._earlier.clear()
        self.can_go_back.emit(False)
        self.set_range(0.0, self.end_h)

    def remember(self, undo: Callable[[], None]) -> None:
        """Call this before a zoom. ``undo`` puts back what isn't time."""
        self._earlier.append((None if self.is_whole else self.range, undo))
        self.can_go_back.emit(True)

    def go_back(self) -> None:
        """Undo the last zoom."""
        if not self._earlier:
            return
        span, undo = self._earlier.pop()
        self.can_go_back.emit(bool(self._earlier))
        undo()
        self.set_range(*(span or (0.0, self.end_h)))

    def set_range(self, lo: float, hi: float) -> None:
        least = self.end_h * 1e-4
        lo, hi = max(lo, 0.0), min(hi, self.end_h)
        if hi - lo < least:
            lo = min(max(lo, 0.0), self.end_h - least)
            hi = lo + least
        if (lo, hi) != self.range:
            self.range = (lo, hi)
            self.range_changed.emit(lo, hi)

    def set_cursor(self, t_h: float | None) -> None:
        if t_h is not None and not 0 <= t_h <= self.end_h:
            t_h = None
        if t_h != self.cursor:
            self.cursor = t_h
            self.cursor_changed.emit(t_h)


class HoursAxis(pg.AxisItem):
    """Time labels at round numbers of hours, such as every 12 h in a run of days."""

    STEPS = (0.01, 0.02, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 6, 12, 24, 48, 96, 240, 480, 960)

    def __init__(self) -> None:
        super().__init__("bottom")
        self.enableAutoSIPrefix(False)

    def tickSpacing(self, minVal, maxVal, size):
        wanted = (maxVal - minVal) * 80 / max(size, 1)  # at least 80 pixels per label
        step = next((s for s in self.STEPS if s >= wanted), self.STEPS[-1])
        return [(step, 0)]

    def tickStrings(self, values, scale, spacing):
        return [f"{v:.10g} h" for v in np.round(values, 6)]


class _ValueAxis(pg.AxisItem):
    """The vertical axis. pyqtgraph hands its wheel and drag events to the plot area."""

    double_clicked = Signal()

    def __init__(self) -> None:
        super().__init__("left")
        self.enableAutoSIPrefix(False)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setToolTip("Scroll to zoom, drag to move, double-click to fit the curves")

    def mouseDoubleClickEvent(self, event) -> None:
        self.double_clicked.emit()
        event.accept()


class _TimeView(pg.ViewBox):
    """A plot area where the mouse zooms and moves.

    Dragging selects an area. With the right button or Shift, it moves through time instead, as it
    does over the time labels. Over the vertical axis, it moves through values.
    """

    #: The lowest and highest value the user wants to see.
    height_wanted = Signal(float, float)
    #: The time range and the heights dragged over so far, each of them or None. Then the same
    #: when the button is released.
    selecting = Signal(object, object)
    selected = Signal(object, object)
    double_clicked = Signal()

    def __init__(self, axis: TimeAxis) -> None:
        super().__init__(enableMenu=False)
        self._axis = axis
        self.setMouseEnabled(x=True, y=False)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._moving = False
        self._cancelled = False

    def wheelEvent(self, event, axis=None) -> None:
        factor = 0.999 ** event.delta()
        if axis == 1:
            at = self.mapSceneToView(event.scenePos()).y()
            lo, hi = self.viewRange()[1]
            self.height_wanted.emit(at - (at - lo) * factor, at + (hi - at) * factor)
            event.accept()
            return
        at = self.mapSceneToView(event.scenePos()).x()
        lo, hi = self._axis.range
        self._axis.set_range(at - (at - lo) * factor, at + (hi - at) * factor)
        event.accept()

    def mouseDragEvent(self, event, axis=None) -> None:
        right = event.button() == Qt.MouseButton.RightButton
        if not right and event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        event.accept()
        if event.isStart():
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self._moving = right or shift or axis is not None
            self._cancelled = False
        if not self._moving:
            self._select(event)
            return
        if axis == 1:
            at, before = (self.mapSceneToView(p) for p in (event.scenePos(), event.lastScenePos()))
            lo, hi = self.viewRange()[1]
            self.height_wanted.emit(lo + before.y() - at.y(), hi + before.y() - at.y())
            return
        moved = self.mapToView(event.lastPos()).x() - self.mapToView(event.pos()).x()
        lo, hi = self._axis.range
        moved = min(max(moved, -lo), self._axis.end_h - hi)  # stop at the ends, don't squeeze
        self._axis.set_range(lo + moved, hi + moved)

    def _select(self, event) -> None:
        if self._cancelled:
            return
        area = self.sceneBoundingRect()
        (x0, y0), (x1, y1) = (
            (min(max(p.x(), area.left()), area.right()), min(max(p.y(), area.top()), area.bottom()))
            for p in (event.buttonDownScenePos(), event.scenePos())
        )
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        box = min(dx, dy) >= LEAST_BOX
        a, b = self.mapSceneToView(QPointF(x0, y0)), self.mapSceneToView(QPointF(x1, y1))
        time = tuple(sorted((a.x(), b.x()))) if box or dx >= max(dy, LEAST_DRAG) else None
        height = tuple(sorted((a.y(), b.y()))) if box or dy >= max(dx + 1, LEAST_DRAG) else None
        if event.isFinish():
            self.selecting.emit(None, None)
            self.selected.emit(time, height)
        else:
            self.selecting.emit(time, height)

    def cancel(self) -> None:
        """Forget the area that is being dragged. The rest of the drag does nothing."""
        self._cancelled = True
        self.selecting.emit(None, None)

    def mouseDoubleClickEvent(self, event) -> None:
        self.double_clicked.emit()
        event.accept()


class TimePlot(QWidget):
    """One plot. Its :attr:`bar` is for the panel's title bar.

    The bar has the plot's choice of curves, its checkbox, the values at the cursor, and a button
    that undoes a height set by hand.
    """

    scale_changed = Signal(object)
    #: The user chose another curve, see :attr:`PlotKind.choices`.
    chosen = Signal(str)

    def __init__(
        self, kind: PlotKind, axis: TimeAxis, theme: Theme, line_width: float = LINE_WIDTH
    ) -> None:
        super().__init__()
        self._line_width = line_width
        self.scale = Scale()
        self.kind = kind
        #: Which line of a trace this plot shows.
        self.shown = kind.key
        self._axis = axis
        self._theme = theme
        self._curves: dict[str, Curve] = {}
        self._items: dict[str, pg.PlotDataItem] = {}
        self._shades: list[pg.LinearRegionItem] = []
        self._phases: tuple = ()

        self.header = QLabel()
        self.header.setProperty("dim", True)
        self.header.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.header.setMinimumWidth(1)  # a long line must not keep the panel from shrinking

        self.choice = ChoiceBox()
        self.choice.show_choice(list(kind.choices), self.shown)
        self.choice.setSizeAdjustPolicy(ChoiceBox.SizeAdjustPolicy.AdjustToContents)
        self.choice.setVisible(bool(kind.choices))
        self.choice.chosen.connect(self._choose)
        self.option = QCheckBox(kind.option)
        self.option.setVisible(bool(kind.option))
        self.option.toggled.connect(lambda on: self._change(option=on, by_hand=None))
        self.fit_button = QToolButton(text="Fit", toolTip="Fit the height to the curves again")
        self.fit_button.setProperty("plain", True)
        self.fit_button.clicked.connect(lambda: self._change(by_hand=None))
        self.fit_button.hide()
        self.bar = QWidget()
        row = QHBoxLayout(self.bar)
        row.setContentsMargins(6, 0, 0, 0)
        row.addWidget(self.choice)
        row.addWidget(self.option)
        row.addWidget(self.header, 1)
        row.addWidget(self.fit_button)

        box, values = _TimeView(axis), _ValueAxis()
        box.height_wanted.connect(self._set_by_hand)
        box.selecting.connect(self._select)
        box.selected.connect(self.zoom_to)
        box.double_clicked.connect(self._show_all)
        values.double_clicked.connect(lambda: self._change(by_hand=None))
        self.view = pg.PlotWidget(viewBox=box, axisItems={"bottom": HoursAxis(), "left": values})
        item = self.view.getPlotItem()
        item.hideButtons()
        # Lowest and highest value per pixel: looks the same as every point, and draws much faster.
        # (Set on the plot, because it overrides what its curves ask for.)
        item.setDownsampling(auto=True, mode="peak")
        item.setClipToView(True)
        item.getAxis("left").setWidth(56)  # the same everywhere, so stacked plots line up
        item.layout.setContentsMargins(0, 4, 14, 2)
        self.view.setMinimumHeight(50)
        self._target = pg.PlotDataItem()
        # A bath that keeps up hides its target, but a rate swings around it.
        self._target.setZValue(5 if kind.key == "rate" else -1)
        self._zero = pg.InfiniteLine(0, angle=0)
        self._zero.setZValue(-5)
        self._cursor = pg.InfiniteLine(0, angle=90)
        self._cursor.setZValue(10)
        self._cursor.hide()
        self._selection = QGraphicsRectItem()
        self._selection.setZValue(9)
        self._selection.hide()
        for thing in (self._zero, self._target, self._cursor, self._selection):
            self.view.addItem(thing, ignoreBounds=True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.view)

        self.view.scene().sigMouseMoved.connect(self._mouse_moved)
        self.view.viewport().installEventFilter(self)
        self.view.installEventFilter(self)
        axis.selection_changed.connect(self._show_selection)
        axis.range_changed.connect(self._show_range)
        axis.cursor_changed.connect(self._show_cursor)
        self.set_theme(theme)
        self._show_range(*axis.range)

    # ---- what is shown -------------------------------------------------------------------

    def set_curves(self, curves: Mapping[str, Curve]) -> None:
        """Show these curves. The target and the shading are those of the first."""
        for key in [k for k in self._items if k not in curves]:
            self.view.removeItem(self._items.pop(key))
        self._curves = dict(curves)
        # The first curve is the current run. It is drawn last, on top.
        for z, (key, curve) in enumerate(reversed(curves.items())):
            if key not in self._items:
                item = pg.PlotDataItem(connect="finite", autoDownsampleFactor=1)
                self._items[key] = item
                self.view.addItem(item, ignoreBounds=True)
            line = curve.trace.line(self.shown)
            self._items[key].setData(line.t_h, line.y)
            self._items[key].setPen(self._pen(curve))
            self._items[key].setZValue(z / 100)
        first = next(iter(curves.values()), None)
        target = first.trace.targets.get(self.kind.key) if first else None
        self._target.setVisible(target is not None)
        if target is not None:
            self._target.setData(target.t_h, target.y)
        self._set_phases(first.trace.phases if first else ())
        self.fit_height()
        self._show_cursor(self._axis.cursor)

    def _set_phases(self, phases: tuple) -> None:
        if phases == self._phases:
            return
        self._phases = phases
        for shade in self._shades:
            self.view.removeItem(shade)
        self._shades = []
        for phase in phases[::2] if len(phases) > 1 else ():
            span = (phase.t_start_s / 3600, phase.t_end_s / 3600)
            shade = pg.LinearRegionItem(span, movable=False, pen=pg.mkPen(None))
            shade.setZValue(-10)
            self._shades.append(shade)
            self.view.addItem(shade, ignoreBounds=True)
        self._color_shades()

    def set_scale(self, scale: Scale) -> None:
        if scale == self.scale:
            return
        self.scale = scale
        self.option.blockSignals(True)
        self.option.setChecked(scale.option)
        self.option.blockSignals(False)
        self.fit_button.setVisible(scale.by_hand is not None)
        self.fit_height()
        self.scale_changed.emit(scale)

    def show_line(self, key: str) -> None:
        """Show another one of the plot's choices."""
        if key == self.shown or key not in dict(self.kind.choices):
            return
        self.shown = key
        self.choice.show_choice(list(self.kind.choices), key)
        self.set_curves(self._curves)

    def _choose(self, key: str) -> None:
        self.show_line(key)
        self._change(by_hand=None)
        self.chosen.emit(key)

    def _change(self, **what) -> None:
        self.set_scale(replace(self.scale, **what))

    def _set_by_hand(self, lo: float, hi: float) -> None:
        if 1e-3 * self.kind.least_span <= hi - lo <= 1e5:
            self._change(by_hand=(lo, hi))

    def fit_height(self) -> None:
        """Set the vertical range. The rule is the same for every plot, see :class:`Scale`."""
        wanted = self.scale.by_hand or self._fitting()
        if wanted is None:
            return
        self.view.setYRange(*wanted, padding=0)
        # pyqtgraph moves the curves only while it draws, which makes Qt draw a second time.
        self.view.scene().prepareForPaint()

    def _fitting(self) -> tuple[float, float] | None:
        """Every curve and target in view, with a small margin."""
        key = self.kind.key
        # The target is only drawn for the first curve.
        lines = [c.trace.line(self.shown) for c in self._curves.values()]
        lines += [
            c.trace.targets[key] for c in list(self._curves.values())[:1] if key in c.trace.targets
        ]
        ranges = self._extents(lines, self.scale.ignore_heat_up) or self._extents(lines, False)
        if not ranges:
            return None
        always = self.kind.option_values if self.scale.option else ()
        lo = min(*(r[0] for r in ranges), *always, np.inf)
        hi = max(*(r[1] for r in ranges), *always, -np.inf)
        margin = 0.06 * (hi - lo) + max(self.kind.least_span - (hi - lo), 0.0) / 2
        return lo - margin, hi + margin

    def _extents(self, lines: list[Line], ignore_heat_up: bool) -> list[tuple[float, float]]:
        found = (_extent(line, *self._axis.range, ignore_heat_up) for line in lines)
        return [r for r in found if r]

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.view.setBackground(theme.base)
        for name in ("left", "bottom"):
            axis = self.view.getPlotItem().getAxis(name)
            axis.setPen(theme.line)
            axis.setTextPen(theme.dim)
        self.view.showGrid(x=False, y=True, alpha=0.25)
        self._zero.setPen(pg.mkPen(theme.grid))
        self._cursor.setPen(pg.mkPen(theme.dim))
        self._selection.setPen(pg.mkPen(theme.accent))
        fill = QColor(theme.accent)
        fill.setAlpha(45)
        self._selection.setBrush(fill)
        self._target.setPen(pg.mkPen(theme.dim, width=self._line_width, style=Qt.PenStyle.DashLine))
        for key, curve in self._curves.items():
            self._items[key].setPen(self._pen(curve))
        self._color_shades()
        self._show_cursor(self._axis.cursor)

    def _color_shades(self) -> None:
        for shade in self._shades:
            shade.setBrush(QColor(self._theme.shade))

    def _pen(self, curve: Curve):
        return pg.mkPen(color_of(self._theme, curve.color), width=self._line_width)

    # ---- zoom ----------------------------------------------------------------------------

    def zoom_to(self, time: tuple[float, float] | None, height: tuple[float, float] | None) -> None:
        """Show a time range in all plots, and a height in this one. None leaves one as it is."""
        if time is None and height is None:
            return
        before = self.scale.by_hand
        self._axis.remember(
            (lambda: None) if height is None else (lambda: self._change(by_hand=before))
        )
        if height is not None:
            self._set_by_hand(*height)
        if time is not None:
            self._axis.set_range(*time)

    def _show_all(self) -> None:
        self._change(by_hand=None)
        self._axis.show_all()

    def _select(self, time, height) -> None:
        nothing = time is None and height is None
        self._axis.selection_changed.emit(None if nothing else Selection(self, time, height))

    def _show_selection(self, selection: Selection | None) -> None:
        """Shade the area. Other plots only show its time range."""
        height = selection.height if selection and selection.plot is self else None
        time = selection.time if selection else None
        self._selection.setVisible(time is not None or height is not None)
        if self._selection.isVisible():
            (x0, x1), (y0, y1) = self.view.viewRange()
            x0, x1 = time or (x0, x1)
            y0, y1 = height or (y0, y1)
            self._selection.setRect(QRectF(x0, y0, x1 - x0, y1 - y0))

    # ---- time and cursor -----------------------------------------------------------------

    def _show_range(self, lo: float, hi: float) -> None:
        self.view.setXRange(lo, hi, padding=0)
        self.fit_height()

    def _mouse_moved(self, position) -> None:
        box = self.view.getPlotItem().vb
        inside = box.sceneBoundingRect().contains(position)
        self._axis.set_cursor(box.mapSceneToView(position).x() if inside else None)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Leave:
            self._axis.set_cursor(None)
        elif event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            if self._selection.isVisible():
                self.view.getPlotItem().vb.cancel()
                return True
        return super().eventFilter(watched, event)

    def _show_cursor(self, t_h: float | None) -> None:
        self._cursor.setVisible(t_h is not None)
        if t_h is None:
            self.header.setText(self._note())
            return
        self._cursor.setValue(t_h)
        parts = [f"{t_h:.2f} h"]
        first = next(iter(self._curves.values()), None)
        target = first.trace.targets.get(self.kind.key) if first else None
        if target is not None:
            parts.append(f"target {self._number(value_at(target, t_h, step=True))}")
        for curve in self._curves.values():
            y = value_at(curve.trace.line(self.shown), t_h)
            color = color_of(self._theme, curve.color)
            mark = f'<span style="color:{color}">■</span>'
            parts.append(f'{mark} <span style="color:{self._theme.text}">{self._number(y)}</span>')
        self.header.setText("&nbsp;&nbsp;".join(parts))

    def _note(self) -> str:
        dashed = {"temperature": "dashed: target", "rate": "dashed: target rate"}
        parts = [curve_note(self.shown, self._curves), dashed.get(self.kind.key, "")]
        return ", ".join(p for p in parts if p)

    def _number(self, y: float) -> str:
        return f"{y:.{self.kind.digits}f}" if np.isfinite(y) else "–"


def curve_note(shown: str, curves: Mapping[str, Curve]) -> str:
    """What to know about these curves: how a rate is measured, or how a relay is simulated."""
    traces = [c.trace for c in curves.values()]
    if shown == "relay":
        return "; ".join(dict.fromkeys(t.relay_note for t in traces if t.relay_note))
    if shown == "rate" and traces:
        # A real log and a simulated run differ.
        minutes = dict.fromkeys(f"{t.rate_window_min:g}" for t in traces)
        return f"slope over {' and '.join(minutes)} min"
    return ""


def color_of(theme: Theme, slot: int) -> str:
    return theme.curves[slot % len(theme.curves)]


def value_at(line: Line, t_h: float, step: bool = False) -> float:
    """The curve's value at a time, or NaN outside it."""
    if len(line.t_h) == 0 or not line.t_h[0] <= t_h <= line.t_h[-1]:
        return float("nan")
    i = bisect.bisect_right(line.t_h, t_h) - 1
    if i + 1 >= len(line.t_h):
        return float(line.y[-1])
    a, b = line.t_h[i], line.t_h[i + 1]
    part = (t_h - a) / (b - a) if b > a else 0.0
    # Across a jump in the target, the value before it counts until the jump.
    if step and b - a < 1e-2 and abs(line.y[i + 1] - line.y[i]) > 1:
        part = 0.0
    return float(line.y[i] + part * (line.y[i + 1] - line.y[i]))


def _extent(line: Line, lo: float, hi: float, ignore_heat_up: bool) -> tuple[float, float] | None:
    """Lowest and highest value between two times."""
    use = (line.t_h >= lo) & (line.t_h <= hi) & np.isfinite(line.y)
    if ignore_heat_up:
        use &= line.after_heat_up
    y = line.y[use]
    # Also where the line enters and leaves the view. A target may have no points in between.
    for t in (lo, hi):
        i = bisect.bisect_right(line.t_h, t) - 1
        if i >= 0 and (line.after_heat_up[i] or not ignore_heat_up):
            y = np.append(y, value_at(line, t))
    y = y[np.isfinite(y)]
    return (float(y.min()), float(y.max())) if len(y) else None
