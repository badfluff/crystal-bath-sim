"""The bar above the temperature plot that names each segment. A click zooms to one."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QToolTip, QWidget

from bathsim import api
from bathsim.gui.plots import TimeAxis, TimePlot
from bathsim.gui.theme import Theme


def describe_phase(phase: api.Phase) -> str:
    """Such as ``Ramp to 45 °C at 0.25 °C/h``."""
    if phase.kind == "step":
        return f"Step to {phase.T_end_C:.4g} °C"
    if phase.kind == "hold":
        return f"Hold at {phase.T_end_C:.4g} °C"
    return f"Ramp to {phase.T_end_C:.4g} °C at {abs(phase.rate_C_per_h):.3g} °C/h"


class SegmentBar(QWidget):
    #: The position of the segment that was clicked, or None when the whole run is shown again.
    chosen = Signal(object)

    def __init__(self, axis: TimeAxis, plot: TimePlot, theme: Theme) -> None:
        super().__init__()
        self._axis = axis
        self._plot = plot
        self._theme = theme
        self.phases: tuple[api.Phase, ...] = ()
        self.selected: int | None = None
        self.setFixedHeight(24)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        axis.range_changed.connect(self._range_changed)
        plot.view.getPlotItem().vb.sigResized.connect(lambda *_: self.update())
        self.hide()

    def set_phases(self, phases: tuple[api.Phase, ...]) -> None:
        if phases == self.phases:
            return
        self.phases = phases
        if self.selected is not None and self.selected >= len(phases):
            self.selected = None
            self.chosen.emit(None)
        elif self.selected is not None:
            self._axis.set_range(*self._span(self.selected))  # it may have become longer
        self.setVisible(len(phases) > 1)
        self.update()

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    def choose(self, i: int) -> None:
        """Zoom to a segment, or back out if it is the chosen one already."""
        if i == self.selected:
            self.selected = None
            self._axis.show_all()
        else:
            self.selected = i
            self._axis.set_range(*self._span(i))
        self.chosen.emit(self.selected)
        self.update()

    def _span(self, i: int) -> tuple[float, float]:
        p = self.phases[i]
        return p.t_start_s / 3600, p.t_end_s / 3600

    def _range_changed(self, lo: float, hi: float) -> None:
        if self.selected is not None:
            a, b = self._span(self.selected)
            near = 1e-6 * self._axis.end_h
            if abs(lo - a) > near or abs(hi - b) > near:  # zoomed or moved by hand
                self.selected = None
                self.chosen.emit(None)
        self.update()

    def boxes(self) -> list[tuple[int, QRectF]]:
        """The segments in view, and where they are."""
        area = self._plot.view.getPlotItem().vb.sceneBoundingRect()
        lo, hi = self._axis.range
        per_hour = area.width() / (hi - lo)
        out = []
        for i in range(len(self.phases)):
            a, b = self._span(i)
            left = area.left() + (max(a, lo) - lo) * per_hour
            right = area.left() + (min(b, hi) - lo) * per_hour
            if right - left > 1:
                out.append((i, QRectF(left, 2, right - left - 2, self.height() - 4)))
        return out

    def _at(self, position) -> int | None:
        return next((i for i, box in self.boxes() if box.contains(position)), None)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(self._theme.base))
        for i, box in self.boxes():
            chosen = i == self.selected
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self._theme.selection if chosen else self._theme.segment))
            painter.drawRoundedRect(box, 3, 3)
            text = f"{i + 1} · {describe_phase(self.phases[i])}"
            inside = box.adjusted(6, 0, -4, 0)
            metrics = painter.fontMetrics()
            if metrics.horizontalAdvance(text) > inside.width():
                text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, int(inside.width()))
                if len(text) < 5:
                    text = str(i + 1)
            painter.setPen(QColor(self._theme.text))
            painter.drawText(inside, Qt.AlignmentFlag.AlignVCenter, text)

    def mousePressEvent(self, event) -> None:
        i = self._at(event.position())
        if i is not None and event.button() == Qt.MouseButton.LeftButton:
            self.choose(i)

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            i = self._at(event.pos())
            if i is None:
                QToolTip.hideText()
            else:
                QToolTip.showText(event.globalPos(), str(self.phases[i]), self)
            return True
        return super().event(event)
