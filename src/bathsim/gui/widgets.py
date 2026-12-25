"""Input fields for the settings panel."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from bathsim.gui.ranges import SliderRange, checked, is_number


def number_text(value: float | None) -> str:
    """``2e-05`` as ``0.00002``, and without rounding errors."""
    if value is None:
        return ""
    if not is_number(value):
        return str(value)
    if value != 0 and not 1e-9 <= abs(value) < 1e9:
        return f"{value:.6g}"
    return np.format_float_positional(float(f"{value:.9g}"), trim="-")


def set_flag(widget: QWidget, name: str, value: bool) -> None:
    """Change a property that the style sheet looks at."""
    if bool(widget.property(name)) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class TextBox(QLineEdit):
    """A text field that reports a finished edit once, and leaves undo to the window."""

    committed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._shown = ""
        self.editingFinished.connect(self._finish)

    def show_text(self, text: str) -> None:
        """Show a value from outside, unless the user is busy typing."""
        if self.hasFocus() and self.isModified():
            return
        self._shown = text
        if self.text() != text:
            self.setText(text)
            self.setCursorPosition(0)

    def _finish(self) -> None:
        text = self.text().strip()
        self.setModified(False)
        if text != self._shown:
            self._shown = text
            self.committed.emit(text)

    def event(self, event) -> bool:
        # Ctrl+Z undoes typing only while there is some. After that it belongs to the window.
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and not self.isModified()
            and (
                event.matches(QKeySequence.StandardKey.Undo)
                or event.matches(QKeySequence.StandardKey.Redo)
            )
        ):
            event.ignore()
            return False
        return super().event(event)


class NumberBox(TextBox):
    """A field for one number. Something else turns red and is not passed on."""

    changed = Signal(object)  # float, int, or None for an empty optional field

    def __init__(self, whole: bool = False, optional: bool = False) -> None:
        super().__init__()
        self._whole = whole
        self._optional = optional
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.committed.connect(self._parse)

    def show_value(self, value: object) -> None:
        self.show_text(number_text(value))

    def value(self) -> float | int | None:
        """The number in the field. Raises ``ValueError`` if it isn't one."""
        text = self.text().strip().replace(",", ".")
        if not text and self._optional:
            return None
        number = int(text) if self._whole else float(text)
        if not math.isfinite(number):
            raise ValueError("not a finite number")
        return number

    def _parse(self) -> None:
        try:
            value = self.value()
        except ValueError:
            set_flag(self, "bad", True)
            self.setToolTip(
                "This must be a whole number" if self._whole else "This must be a number"
            )
            return
        self.changed.emit(value)


class ChoiceBox(QComboBox):
    """A drop-down list that ignores the mouse wheel, so that scrolling past can't change it."""

    chosen = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumContentsLength(6)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.activated.connect(lambda i: self.chosen.emit(self.itemData(i)))

    def show_choice(self, options: list[tuple[str, str]], value: str) -> None:
        """``options`` are pairs of a value and its label."""
        if [(self.itemData(i), self.itemText(i)) for i in range(self.count())] != options:
            self.clear()
            for key, label in options:
                self.addItem(label, key)
        self.setCurrentIndex(self.findData(value))

    def wheelEvent(self, event) -> None:
        event.ignore()


class Slider(QSlider):
    """A slider over a :class:`SliderRange`. A drag from press to release is one edit."""

    moved = Signal(float)
    grabbed = Signal()
    released = Signal()

    def __init__(self) -> None:
        super().__init__(Qt.Orientation.Horizontal)
        self._range = SliderRange(0, 1, 0.1)
        self.setMinimumWidth(60)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.valueChanged.connect(lambda i: self.moved.emit(self._range.value(i)))
        self.sliderPressed.connect(self.grabbed)
        self.sliderReleased.connect(self.released)

    def show_value(self, span: SliderRange, value: float) -> None:
        self._range = span
        if self.isSliderDown():
            return  # the user is ahead of us
        self.blockSignals(True)
        self.setRange(0, span.last)
        self.setPageStep(max(span.last // 10, 1))
        self.setValue(span.position(value))
        self.blockSignals(False)

    def wheelEvent(self, event) -> None:
        event.ignore()


class RangePopup(QFrame):
    """The box that sets a slider's lowest value, highest value and step."""

    applied = Signal(object)
    reset = Signal()

    def __init__(
        self,
        name: str,
        doc: str,
        unit: str,
        span: SliderRange,
        lowest: float,
        highest: float,
        parent,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._limits = (lowest, highest)
        layout = QVBoxLayout(self)
        title = QLabel(f"<b>{name}</b>{f' ({unit})' if unit else ''}")
        about = QLabel(doc)
        about.setProperty("dim", True)
        about.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(about)
        grid = QGridLayout()
        self.boxes = {}
        for column, (key, value) in enumerate(
            (("Min", span.lo), ("Max", span.hi), ("Step", span.step))
        ):
            grid.addWidget(QLabel(key), 0, column)
            box = NumberBox()
            box.setFixedWidth(84)
            box.show_value(value)
            box.changed.connect(self._apply)
            grid.addWidget(box, 1, column)
            self.boxes[key] = box
        layout.addLayout(grid)
        self.message = QLabel()
        self.message.setWordWrap(True)
        button = QPushButton("Automatic range")
        button.clicked.connect(self._reset)
        layout.addWidget(self.message)
        layout.addWidget(button)
        self._say(None)

    def open_below(self, widget: QWidget) -> None:
        self.adjustSize()
        self.move(widget.mapToGlobal(QPoint(0, widget.height())))
        self.show()
        self.boxes["Min"].setFocus()

    def _apply(self) -> None:
        try:
            lo, hi, step = (box.value() for box in self.boxes.values())
            span = checked(lo, hi, step, *self._limits)
        except ValueError as exc:
            self._say(str(exc))
            return
        for box in self.boxes.values():
            set_flag(box, "bad", False)
        self._say(None)
        self.applied.emit(span)

    def _reset(self) -> None:
        self.reset.emit()
        self.close()

    def _say(self, problem: str | None) -> None:
        lowest, highest = map(number_text, self._limits)
        self.message.setText(problem or f"Allowed: {lowest} to {highest}")
        set_flag(self.message, "bad", problem is not None)
        set_flag(self.message, "dim", problem is None)
