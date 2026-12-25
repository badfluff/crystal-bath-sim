"""The recipe as a table: one row per segment."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QLabel,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from bathsim.gui import segments as seg
from bathsim.gui.widgets import ChoiceBox, NumberBox, number_text, set_flag

COLUMNS = (("to_C", "To °C"), ("rate_C_per_h", "°C/h"), ("duration_h", "Hours"))


class SegmentWidgets:
    """The widgets of one row."""

    def __init__(self, table: RecipeTable, i: int) -> None:
        self.number = QLabel(str(i + 1))
        self.number.setProperty("dim", True)
        self.kind = ChoiceBox()
        self.kind.chosen.connect(lambda k: table.edit(seg.with_kind(table.segments, i, k)))
        self.boxes: dict[str, NumberBox] = {}
        for name, title in COLUMNS:
            box = NumberBox()
            box.setMinimumWidth(48)
            box.setAccessibleName(f"{title}, segment {i + 1}")
            box.changed.connect(lambda v, n=name: table.edit_value(i, n, v))
            self.boxes[name] = box
        self.more = QToolButton(text="⋯", toolTip="Insert, move or remove")
        self.more.setProperty("plain", True)
        self.more.clicked.connect(lambda: table.menu(i).popup(self._below()))

    def _below(self):
        return self.more.mapToGlobal(self.more.rect().bottomLeft())

    def all(self) -> list[QWidget]:
        return [self.number, self.kind, *self.boxes.values(), self.more]

    def show(self, segment: Mapping[str, Any], row: seg.SegmentRow) -> None:
        options = [(k, k.capitalize()) for k in seg.KINDS]
        if row.kind not in seg.KINDS:
            options.append((row.kind, row.kind or "?"))
        self.kind.show_choice(options, row.kind)
        shown = {"to_C": row.to_C, "rate_C_per_h": row.rate_C_per_h, "duration_h": row.hours}
        fields = seg.FIELDS.get(row.kind, ())
        for name, box in self.boxes.items():
            own = name in fields
            box.setReadOnly(not own)
            box.setFocusPolicy(Qt.FocusPolicy.StrongFocus if own else Qt.FocusPolicy.NoFocus)
            set_flag(box, "computed", not own)
            value = shown[name]
            if own:
                box.show_value(segment.get(name))
            else:
                box.show_text("–" if value is None else number_text(round(value, 2)))


class RecipeTable(QWidget):
    """Shows the segments and reports changed ones. It never changes them by itself."""

    edited = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.segments: seg.Segments = []
        self.rows: list[SegmentWidgets] = []
        self._grid = QGridLayout()
        self._grid.setHorizontalSpacing(5)
        self._grid.setVerticalSpacing(4)
        self._grid.setColumnStretch(1, 5)
        for column, (_, title) in enumerate((("", "Segment"), *COLUMNS), start=1):
            label = QLabel(title)
            label.setProperty("dim", True)
            self._grid.addWidget(label, 0, column)
            if column > 1:
                self._grid.setColumnStretch(column, 4)
        add = QPushButton("Add segment")
        add.setProperty("link", True)
        add.setCursor(Qt.CursorShape.PointingHandCursor)
        add.clicked.connect(lambda: self.edit(seg.added(self.segments, len(self.segments))))
        self.add_button = add
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 2, 0, 6)
        layout.addLayout(self._grid)
        layout.addWidget(add, alignment=Qt.AlignmentFlag.AlignLeft)

    def show_segments(self, value: Any, saved: Any) -> None:
        """``saved`` is the list in the file, to mark what differs from it."""
        self.segments = seg.as_segments(value)
        old = seg.as_segments(saved)
        while len(self.rows) > len(self.segments):
            for widget in self.rows.pop().all():
                self._grid.removeWidget(widget)
                widget.hide()
                widget.deleteLater()
        while len(self.rows) < len(self.segments):
            i = len(self.rows)
            row = SegmentWidgets(self, i)
            for column, widget in enumerate(row.all()):
                self._grid.addWidget(widget, i + 1, column)
            self.rows.append(row)
        for i, (widgets, row) in enumerate(zip(self.rows, seg.rows_of(self.segments), strict=True)):
            widgets.show(self.segments[i], row)
            same = i < len(old) and old[i] == self.segments[i]
            widgets.number.setText(str(i + 1) if same else f"•{i + 1}")

    def take_problems(self, by_path: dict[str, str]) -> None:
        """Mark the fields with problems, and remove those from ``by_path``."""
        for i, row in enumerate(self.rows):
            fields = {"kind": row.kind, **row.boxes}
            for name, field in fields.items():
                message = by_path.pop(f"setpoint.segments[{i}].{name}", None)
                set_flag(field, "bad", message is not None)
                field.setToolTip(message or "")

    def edit(self, segments: seg.Segments | None) -> None:
        if segments is not None:
            self.edited.emit(segments)

    def edit_value(self, i: int, name: str, value: Any) -> None:
        new = [dict(s) for s in self.segments]
        new[i][name] = value
        self.edit(new)

    def menu(self, i: int) -> QMenu:
        """What can be done with segment ``i``. What the recipe doesn't allow is grayed out."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for title, result in (
            ("Insert above", seg.added(self.segments, i)),
            ("Insert below", seg.added(self.segments, i + 1)),
            ("Move up", seg.moved(self.segments, i, i - 1)),
            ("Move down", seg.moved(self.segments, i, i + 1)),
            ("Remove", seg.removed(self.segments, i)),
        ):
            action = menu.addAction(title)
            action.setEnabled(result is not None)
            action.triggered.connect(lambda _=False, r=result: self.edit(r))
        return menu
