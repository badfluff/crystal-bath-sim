"""The plots as a picture. Always on white, whatever the window looks like."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from bathsim.gui.plots import Curve, PlotKind, Scale, TimeAxis, TimePlot, color_of, curve_note
from bathsim.gui.theme import LIGHT

WIDTH = 1100
HEIGHTS = {"temperature": 260}
OTHER_HEIGHT = 190
#: Pixels in the file for each pixel here, so that it stays sharp in a document.
SCALE = 2
#: Thicker than in the window, where that would be too slow.
LINE_WIDTH = 1.6


def picture(
    title: str,
    curves: Mapping[str, Curve],
    kinds: Sequence[PlotKind],
    axis: TimeAxis,
    scales: Mapping[str, Scale],
    shown: Mapping[str, str],
) -> QPixmap:
    """The given plots below each other, over the time range of ``axis``, with a legend.

    ``scales`` has the vertical scale of each plot by its key, and ``shown`` the line it shows.
    """
    own_axis = TimeAxis()  # the window's cursor stays out of it
    own_axis.set_end(axis.end_h)
    own_axis.set_range(*axis.range)
    heights = [HEIGHTS.get(k.key, OTHER_HEIGHT) for k in kinds]
    top, heading = 58, 26
    size = (WIDTH, top + sum(heights) + heading * len(kinds) + 8)
    pixmap = QPixmap(size[0] * SCALE, size[1] * SCALE)
    pixmap.setDevicePixelRatio(SCALE)
    pixmap.fill(QColor(LIGHT.base))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    normal = QFont(QApplication.font())
    bold = QFont(normal)
    bold.setBold(True)

    def write(x: int, y: int, text: str, color: str, font: QFont) -> int:
        """Text in a line of 20 pixels, and where the next text can start."""
        painter.setFont(font)
        painter.setPen(QColor(color))
        width = painter.fontMetrics().horizontalAdvance(text)
        painter.drawText(QRect(x, y, width + 4, 20), Qt.AlignmentFlag.AlignVCenter, text)
        return x + width + 8

    write(14, 8, title, LIGHT.text, bold)
    x = 14
    for curve in curves.values():
        painter.fillRect(QRect(x, 38, 12, 12), QColor(color_of(LIGHT, curve.color)))
        x = write(x + 18, 34, curve.label, LIGHT.text, normal) + 10
    if any(c.trace.targets for c in curves.values()):
        write(x, 34, "Dashed: target", LIGHT.dim, normal)
    y = top
    for kind, height in zip(kinds, heights, strict=True):
        line = shown[kind.key]
        parts = (kind.unit, dict(kind.choices).get(line, ""), curve_note(line, curves))
        note = ", ".join(p for p in parts if p)
        write(write(14, y + 3, kind.title, LIGHT.text, bold), y + 3, note, LIGHT.dim, normal)
        plot = TimePlot(kind, own_axis, LIGHT, LINE_WIDTH)
        plot.resize(WIDTH, height)
        plot.view.resize(WIDTH, height)
        plot.show_line(line)
        plot.set_scale(scales[kind.key])
        plot.set_curves(curves)
        plot.grab()  # lays the plot out, which it only does when it is drawn
        plot.fit_height()
        plot.render(painter, QPoint(0, y + heading))
        plot.deleteLater()
        y += heading + height
    painter.end()
    return pixmap


def save_picture(path: Path, *args) -> None:
    """Write :func:`picture` to a PNG file."""
    if not picture(*args).save(str(path), "PNG"):
        raise OSError(f"can't write {path}")
