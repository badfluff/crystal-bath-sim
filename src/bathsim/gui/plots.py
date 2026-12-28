"""The four plots. Each is a panel of its own, and they share one time axis and one cursor."""

from __future__ import annotations

import bisect
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from bathsim.gui.theme import Theme
from bathsim.gui.traces import Line, Trace

#: Pixels. Qt fills the outline of anything wider, which takes about 20 times as long.
LINE_WIDTH = 1


@dataclass(frozen=True)
class PlotKind:
    """What one of the plots shows."""

    key: str
    title: str
    unit: str
    digits: int
    #: The automatic scaling never zooms in further than this.
    least_span: float
    #: Always keep zero in view.
    zero: bool = False


KINDS = (
    PlotKind("temperature", "Temperature", "°C", 2, 1.0),
    PlotKind("error", "Error", "°C, bath minus target", 3, 0.1, zero=True),
    PlotKind("rate", "Cooling rate", "°C/h, over 10 min", 3, 0.2),
    PlotKind("duty", "Heater duty", "%", 1, 5.0, zero=True),
)


@dataclass(frozen=True)
class Curve:
    """A run as the plots show it."""

    label: str
    color: int  # position in the theme's list of curve colors
    trace: Trace


class TimeAxis(QObject):
    """The time range and cursor that all plots share.

    pyqtgraph can link axes too, but it lines plots up on the screen, so plots in windows of
    different width would show slightly different times.
    """

    range_changed = Signal(float, float)
    #: Hours, or None when the mouse isn't over a plot.
    cursor_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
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
        self.set_range(0.0, self.end_h)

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


class _TimeView(pg.ViewBox):
    """A plot area where the mouse moves through time. The height always fits the curves."""

    def __init__(self, axis: TimeAxis) -> None:
        super().__init__(enableMenu=False)
        self._axis = axis
        self.setMouseEnabled(x=True, y=False)

    def wheelEvent(self, event, axis=None) -> None:
        factor = 0.999 ** event.delta()
        at = self.mapSceneToView(event.scenePos()).x()
        lo, hi = self._axis.range
        self._axis.set_range(at - (at - lo) * factor, at + (hi - at) * factor)
        event.accept()

    def mouseDragEvent(self, event, axis=None) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        event.accept()
        moved = self.mapToView(event.lastPos()).x() - self.mapToView(event.pos()).x()
        lo, hi = self._axis.range
        moved = min(max(moved, -lo), self._axis.end_h - hi)  # stop at the ends, don't squeeze
        self._axis.set_range(lo + moved, hi + moved)

    def mouseDoubleClickEvent(self, event) -> None:
        self._axis.show_all()
        event.accept()


class TimePlot(QWidget):
    """One plot. Its :attr:`header` reads the curves at the cursor, for the panel's title bar."""

    def __init__(
        self, kind: PlotKind, axis: TimeAxis, theme: Theme, line_width: float = LINE_WIDTH
    ) -> None:
        super().__init__()
        self._line_width = line_width
        self.kind = kind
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

        self.view = pg.PlotWidget(viewBox=_TimeView(axis), axisItems={"bottom": HoursAxis()})
        item = self.view.getPlotItem()
        item.hideButtons()
        # Lowest and highest value per pixel: looks the same as every point, and draws much faster.
        # (Set on the plot, because it overrides what its curves ask for.)
        item.setDownsampling(auto=True, mode="peak")
        item.setClipToView(True)
        item.getAxis("left").setWidth(56)  # the same everywhere, so stacked plots line up
        item.getAxis("left").enableAutoSIPrefix(False)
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
        for thing in (self._zero, self._target, self._cursor):
            self.view.addItem(thing, ignoreBounds=True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.view)

        self.view.scene().sigMouseMoved.connect(self._mouse_moved)
        self.view.viewport().installEventFilter(self)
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
            line = curve.trace.lines[self.kind.key]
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

    def fit_height(self) -> None:
        """Scale to the curves in view, without the heat-up if there is anything else to see."""
        lo, hi = self._axis.range
        lines = [c.trace.lines[self.kind.key] for c in self._curves.values()]
        ranges = [r for r in (_extent(line, lo, hi, True) for line in lines) if r]
        ranges = ranges or [r for r in (_extent(line, lo, hi, False) for line in lines) if r]
        if not ranges:
            return
        if self.kind.key == "temperature":
            targets = (c.trace.targets.get("temperature") for c in self._curves.values())
            ranges += [r for r in (_extent(t, lo, hi, False) for t in targets if t) if r]
        y0, y1 = min(r[0] for r in ranges), max(r[1] for r in ranges)
        if self.kind.zero:
            y0, y1 = min(y0, 0.0), max(y1, 0.0)
        spare = max(self.kind.least_span - (y1 - y0), 0.0) / 2
        margin = 0.06 * (y1 - y0) + spare
        bottom = 0.0 if self.kind.key == "duty" else y0 - margin
        self.view.setYRange(bottom, y1 + margin, padding=0)
        # pyqtgraph moves the curves only while it draws, which makes Qt draw a second time.
        self.view.scene().prepareForPaint()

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
            y = value_at(curve.trace.lines[self.kind.key], t_h)
            color = color_of(self._theme, curve.color)
            mark = f'<span style="color:{color}">■</span>'
            parts.append(f'{mark} <span style="color:{self._theme.text}">{self._number(y)}</span>')
        self.header.setText("&nbsp;&nbsp;".join(parts))

    def _note(self) -> str:
        if self.kind.key == "duty" and self._curves:
            minutes = next(iter(self._curves.values())).trace.duty_window_min
            return f"averaged over {minutes:.2g} min"
        return {"temperature": "dashed: target", "rate": "dashed: target rate"}.get(
            self.kind.key, ""
        )

    def _number(self, y: float) -> str:
        return f"{y:.{self.kind.digits}f}" if np.isfinite(y) else "–"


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


def _extent(line: Line, lo: float, hi: float, only_what_matters: bool):
    use = (line.t_h >= lo) & (line.t_h <= hi) & np.isfinite(line.y)
    if only_what_matters:
        use &= line.matters
    y = line.y[use]
    return (float(y.min()), float(y.max())) if len(y) else None
