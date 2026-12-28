"""The settings: every value of the scenario, in sections that fold.

The rows are made from ``Session.settings``, so a new model or controller gets its sliders
without any code here. Rows are only rebuilt when the list of settings changes. Otherwise they
are updated in place, which keeps up with a slider being dragged.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from bathsim import api
from bathsim.gui import edits
from bathsim.gui.ranges import SliderRange, is_number
from bathsim.gui.recipe_table import RecipeTable
from bathsim.gui.widgets import (
    ChoiceBox,
    NumberBox,
    RangePopup,
    Slider,
    TextBox,
    number_text,
    set_flag,
)
from bathsim.gui.workbench import Workbench

#: Title, and the scenario sections it holds.
GROUPS = (
    ("Target", ("setpoint",)),
    ("Controller", ("controller",)),
    ("Model", ("model",)),
    ("Room", ("room",)),
    ("Start", ("initial",)),
    ("Heater", ("actuator",)),
    ("Sensor", ("sensor",)),
    ("Simulation", ("sim", "solver")),
)
OPEN_AT_FIRST = ("Target", "Controller")

LABELS = {
    "setpoint.kind": "Shape",
    "controller.name": "Controller",
    "model.name": "Model",
    "room.kind": "Shape",
    "sensor.name": "Sensor",
    "actuator.name": "Heater model",
    "actuator.P_rated_W": "Power",
    "actuator.period_s": "PWM period",
    "solver.name": "Solver",
    "initial.mode": "Start",
    "initial.T_room": "Room",
    "initial.T_probe": "Bath",
    "initial.u_before_start_W": "Heater before",
    "sim.t_end_s": "Length",
    "sim.record_dt_s": "Record every",
    "sim.decide_on": "Decide per",
    "sim.seed": "Noise seed",
}
#: Settings shown in another unit: path -> (unit, how many of the scenario's units it is).
OTHER_UNITS = {"sim.t_end_s": ("h", 3600.0)}
OWN_FILE = "\0file"


def label_of(setting: api.Setting) -> str:
    """``setpoint.segments[0].rate_C_per_h`` as ``Rate``: the unit is shown next to the value."""
    if setting.path in LABELS:
        return LABELS[setting.path]
    name = setting.path.rsplit(".", 1)[1]
    if name == "param_set":
        return "Saved values"
    ending = setting.unit.replace("°", "").replace("·", "_").replace("/", "_per_")
    if ending and name.endswith(f"_{ending}"):
        name = name[: -len(ending) - 1]
    name = name.replace("_", " ")
    return name[0].upper() + name[1:]


@dataclass
class Row:
    """The widgets of one setting."""

    setting: api.Setting
    #: Shows a value from the scenario.
    show: Callable[[api.Setting], None]
    label: QPushButton
    field: QWidget

    def show_problem(self, message: str | None) -> None:
        set_flag(self.field, "bad", message is not None)
        self.field.setToolTip(message or self.setting.doc)


class Section(QWidget):
    """A title that folds its rows, with a short summary on the right."""

    def __init__(self, title: str, is_open: bool, on_fold: Callable[[bool], None]) -> None:
        super().__init__()
        self.title = title
        self._on_fold = on_fold
        self.button = QToolButton(text=title, checkable=True, checked=is_open)
        self.button.setProperty("heading", True)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.toggled.connect(self._fold)
        self.summary = QLabel()
        self.summary.setProperty("dim", True)
        self.summary.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.summary.setMinimumWidth(1)
        top = QHBoxLayout()
        top.addWidget(self.button)
        top.addWidget(self.summary, 1)
        self.body = QWidget()
        inside = QVBoxLayout(self.body)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(0)
        self.grid = QGridLayout()
        inside.addLayout(self.grid)
        self.grid.setContentsMargins(6, 0, 0, 6)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(5)
        self.grid.setColumnStretch(1, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 10, 4)
        layout.setSpacing(4)
        layout.addLayout(top)
        layout.addWidget(self.body)
        self._show_fold(is_open)

    def _fold(self, is_open: bool) -> None:
        self._show_fold(is_open)
        self._on_fold(is_open)

    def _show_fold(self, is_open: bool) -> None:
        self.button.setArrowType(Qt.ArrowType.DownArrow if is_open else Qt.ArrowType.RightArrow)
        self.body.setVisible(is_open)

    def clear(self) -> None:
        while self.grid.count():
            widget = self.grid.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()


class SettingsPanel(QScrollArea):
    #: The user wants to see a file in the editor.
    open_code = Signal(object)

    def __init__(self, bench: Workbench) -> None:
        super().__init__()
        self.bench = bench
        self.rows: dict[str, Row] = {}
        self._shape: dict[str, tuple] = {}
        self._saved: dict[str, object] = {}
        self._controller_shown: str | None = None
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(330)
        inside = QWidget()
        inside.setProperty("paper", True)
        column = QVBoxLayout(inside)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.problems = QLabel()
        self.problems.setProperty("bad", True)
        self.problems.setWordWrap(True)
        self.problems.setContentsMargins(12, 8, 10, 4)
        self.problems.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        column.addWidget(self.problems)
        self.sections: dict[str, Section] = {}
        for title, _ in GROUPS:
            key = f"sections/{title}"
            is_open = bench.prefs.value(key, title in OPEN_AT_FIRST, type=bool)
            section = Section(title, is_open, lambda o, k=key: bench.prefs.setValue(k, o))
            self.sections[title] = section
            column.addWidget(section)
            line = QFrame(frameShape=QFrame.Shape.HLine)
            line.setProperty("rule", True)
            column.addWidget(line)
        self.recipe = RecipeTable()
        self.recipe.edited.connect(lambda new: self._set("setpoint.segments", new))
        self.sections["Target"].body.layout().addWidget(self.recipe)
        self.own_code = QPushButton()
        self.own_code.setProperty("link", True)
        self.own_code.setCursor(Qt.CursorShape.PointingHandCursor)
        self.own_code.clicked.connect(self._own_code)
        line = QHBoxLayout()
        line.setContentsMargins(6, 0, 0, 4)
        line.addWidget(self.own_code)
        line.addStretch(1)
        self.sections["Controller"].body.layout().addLayout(line)
        note = QLabel("Click a name to set its slider's range.\n• differs from the saved file.")
        note.setProperty("dim", True)
        note.setContentsMargins(12, 8, 10, 8)
        column.addWidget(note)
        column.addStretch(1)
        self.setWidget(inside)
        bench.file_changed.connect(self._file_changed)
        bench.scenario_changed.connect(self.refresh)
        self._file_changed()

    # ---- keeping up with the scenario ----------------------------------------------------

    def _file_changed(self) -> None:
        self._saved = {s.path: s.value for s in api.describe(self.bench.saved)}
        self.refresh()

    def refresh(self) -> None:
        settings = self.bench.session.settings
        values = {s.path: s.value for s in settings}
        file = self.bench.session.scenario.controller.file
        self.own_code.setText("Open in editor" if file else "Make a copy to edit…")
        # While your controller doesn't compile, nobody knows its settings. Keep showing the old.
        broken = bool(file) and not any(s.choices for s in settings if s.path == "controller.name")
        keep = broken and file == self._controller_shown
        if not keep:
            self._controller_shown = file
        for title, names in GROUPS:
            if keep and title == "Controller":
                continue
            self._refresh_section(title, [s for s in settings if s.section in names], values)
        target = self.bench.session.scenario.setpoint
        self.recipe.setVisible(target.name == "recipe")
        if target.name == "recipe":
            saved = self.bench.saved.setpoint.params.get("segments")
            self.recipe.show_segments(target.params.get("segments"), saved)
        self._show_problems()

    def _refresh_section(
        self, title: str, settings: list[api.Setting], values: dict[str, object]
    ) -> None:
        section = self.sections[title]
        shown = [s for s in settings if self._has_row(s)]
        shape = tuple(
            (s.path, s.kind, s.unit, s.min, s.max, s.optional, s.doc, bool(s.choices))
            for s in shown
        )
        if shape != self._shape.get(title):
            self._shape[title] = shape
            for path in [p for p, r in self.rows.items() if r.setting.section in _names(title)]:
                del self.rows[path]
            section.clear()
            for i, s in enumerate(shown):
                self.rows[s.path] = self._make_row(section.grid, i, s)
        for s in shown:
            row = self.rows[s.path]
            row.setting = s
            row.show(s)
            changed = s.path not in self._saved or self._saved[s.path] != s.value
            row.label.setText(("• " if changed else "") + label_of(s))
        section.summary.setText(summary(title, values))

    def _has_row(self, s: api.Setting) -> bool:
        if s.path == "controller.file":
            return False  # part of the controller list
        if s.path.startswith("setpoint.segments"):
            return False  # in the recipe table
        # Nothing to choose from: the only choice is the default set.
        return not (s.path.endswith(".param_set") and len(s.choices) < 2 and not s.value)

    def _show_problems(self) -> None:
        issues = [i for i in self.bench.issues if i.severity == "error"]
        by_path = {i.path: i.message for i in issues}
        if "controller.file" in by_path:  # shown at the name, and in full under Messages
            by_path.setdefault("controller.name", by_path.pop("controller.file"))
        for path, row in self.rows.items():
            row.show_problem(by_path.pop(path, None))
        self.recipe.take_problems(by_path)
        self.problems.setText("\n".join(f"{p}: {m}" if p else m for p, m in by_path.items()))
        self.problems.setVisible(bool(by_path))

    # ---- rows ----------------------------------------------------------------------------

    def _make_row(self, grid: QGridLayout, i: int, s: api.Setting) -> Row:
        label = QPushButton(text=label_of(s), toolTip=s.doc)
        label.setProperty("name", True)
        label.setFixedWidth(100)
        label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        grid.addWidget(label, i, 0)
        if s.path == "controller.name":
            field, show = self._controller_field()
        elif s.kind == "choice":
            field, show = self._choice_field(s)
        elif s.kind in ("number", "integer"):
            return self._number_row(grid, i, s, label)
        else:
            field, show = self._text_field(s)
        grid.addWidget(field, i, 1, 1, 3)
        return Row(s, show, label, field)

    def _number_row(self, grid: QGridLayout, i: int, s: api.Setting, label: QPushButton) -> Row:
        unit, factor = OTHER_UNITS.get(s.path, (s.unit, 1.0))
        box = NumberBox(whole=s.kind == "integer", optional=s.optional)
        box.setFixedWidth(76)
        if s.optional:
            box.setPlaceholderText("auto")
        box.changed.connect(lambda v: self._set(s.path, None if v is None else v * factor))
        grid.addWidget(box, i, 2)
        unit_label = QLabel(unit)
        unit_label.setProperty("dim", True)
        unit_label.setFixedWidth(52)
        grid.addWidget(unit_label, i, 3)
        slider = None
        if s.kind == "number" and s.min is not None and s.max is not None:
            slider = Slider()
            slider.setToolTip(s.doc)
            slider.grabbed.connect(self.bench.session.begin_edit)
            slider.released.connect(self.bench.session.end_edit)
            slider.moved.connect(lambda v: self._set(s.path, v))
            slider.moved.connect(lambda v: box.show_value(v / factor))  # don't wait for the run
            grid.addWidget(slider, i, 1)
            label.clicked.connect(lambda: self._ask_range(s.path))

        def show(now: api.Setting) -> None:
            box.show_value(now.value / factor if is_number(now.value) else now.value)
            if slider is not None:
                span = self.bench.ranges.get(self._range_key(now), now)
                slider.show_value(span, now.value if is_number(now.value) else span.lo)

        return Row(s, show, label, box)

    def _choice_field(self, s: api.Setting):
        box = ChoiceBox()
        box.chosen.connect(lambda value: self._choose(s.path, value))

        def show(now: api.Setting) -> None:
            options = [(c, c or "default") for c in now.choices]
            value = now.value
            if s.path == "room.kind":
                value = value or "constant"
            if value not in now.choices:  # a mistake in the file: show it as it is
                options.append((value, str(value)))
            box.show_choice(options, value)

        return box, show

    def _controller_field(self):
        box = ChoiceBox()
        box.chosen.connect(
            lambda v: self.ask_controller() if v == OWN_FILE else self._choose("controller.name", v)
        )

        def show(now: api.Setting) -> None:
            spec = self.bench.session.scenario.controller
            own = [(spec.name, f"{spec.name} ({Path(spec.file).name})")] if spec.file else []
            options = own + [(n, n) for n in builtin_controllers() if n != spec.name or not own]
            if spec.name not in dict(options):
                options.append((spec.name, spec.name))
            box.show_choice([*options, (OWN_FILE, "Your own .cpp file…")], spec.name)

        return box, show

    def _text_field(self, s: api.Setting):
        box = TextBox()

        def commit(text: str) -> None:
            if s.kind == "list":
                try:
                    self._set(s.path, [float(part) for part in text.replace(",", " ").split()])
                except ValueError:
                    set_flag(box, "bad", True)
                    box.setToolTip("These must be numbers, separated by spaces")
            else:
                self._set(s.path, text)

        def show(now: api.Setting) -> None:
            value = now.value
            if isinstance(value, list | tuple):
                value = "  ".join(number_text(v) for v in value)
            box.show_text("" if value is None else str(value))

        box.committed.connect(commit)
        return box, show

    # ---- edits ---------------------------------------------------------------------------

    def _set(self, path: str, value: object) -> None:
        self.bench.session.set_value(path, value)

    def _choose(self, path: str, value: str) -> None:
        session = self.bench.session
        scn = session.scenario
        if path == "setpoint.kind":
            session.set_values(edits.target_kind(scn, value))
        elif path == "room.kind":
            session.set_values(edits.room_kind(scn, value))
        elif path == "initial.mode":
            session.set_values(edits.start_mode(scn, value))
        elif path == "model.name":
            session.set_values(edits.model_name(scn, value))
        elif path == "controller.name":
            session.choose_controller(value)
        elif path in ("sensor.name", "actuator.name", "solver.name"):
            session.choose(path.split(".")[0], value)
        else:
            session.set_value(path, value)
        self.refresh()  # the list already shows the choice, even if nothing changed

    def ask_controller(self) -> None:
        """Pick a ``.cpp`` file, and use the controller in it."""
        self.refresh()  # the list shows the old controller until there is a new one
        path = self.bench.session.scenario.controller_path() or self.bench.path
        folder = str(path.parent if path else Path.cwd())
        name, _ = QFileDialog.getOpenFileName(self, "Your controller", folder, "C++ files (*.cpp)")
        if name:
            self.use_controller_file(Path(name))

    def use_controller_file(self, path: Path) -> None:
        try:
            found = api.load_controller_file(path)
        except ValueError as exc:
            QMessageBox.warning(self, "Can't use this controller", str(exc))
            return
        self.bench.session.choose_controller(found.name, path)

    def _own_code(self) -> None:
        path = self.bench.session.scenario.controller_path()
        if path is not None:
            self.open_code.emit(path)
        else:
            self.ask_copy()

    def ask_copy(self) -> None:
        """Copy the built-in controller to a file, use that one, and open it."""
        name = self.bench.session.scenario.controller.name
        folder = self.bench.path.parent if self.bench.path else Path.cwd()
        start = str(folder / f"my_{name}.cpp")
        chosen, _ = QFileDialog.getSaveFileName(self, "Your copy", start, "C++ files (*.cpp)")
        if not chosen:
            return
        path = Path(chosen).with_suffix(".cpp")
        try:
            self.bench.copy_controller(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Can't make a copy", str(exc))
            return
        self.open_code.emit(path)

    # ---- slider ranges -------------------------------------------------------------------

    def _range_key(self, s: api.Setting) -> str:
        """Ranges belong to a block, so that another controller's Kp has its own."""
        scn = self.bench.session.scenario
        name = s.path.rsplit(".", 1)[1]
        block = getattr(getattr(scn, s.section), "name", "")
        return "/".join(part for part in (s.section, block, name) if part)

    def _ask_range(self, path: str) -> RangePopup:
        row = self.rows[path]
        s, key = row.setting, self._range_key(row.setting)
        span = self.bench.ranges.get(key, s)
        unit, factor = OTHER_UNITS.get(path, (s.unit, 1.0))
        popup = RangePopup(
            label_of(s),
            s.doc,
            unit,
            _scaled(span, 1 / factor),
            s.min / factor,
            s.max / factor,
            self,
        )

        def apply(new: SliderRange) -> None:
            self.bench.ranges.set(key, _scaled(new, factor))
            row.show(self.rows[path].setting)

        def reset() -> None:
            self.bench.ranges.reset(key)
            row.show(self.rows[path].setting)

        popup.applied.connect(apply)
        popup.reset.connect(reset)
        popup.open_below(row.label)
        return popup


def _scaled(span: SliderRange, by: float) -> SliderRange:
    return SliderRange(span.lo * by, span.hi * by, span.step * by, span.base * by)


def _names(title: str) -> tuple[str, ...]:
    return dict(GROUPS)[title]


def builtin_controllers() -> list[str]:
    return [e.name for e in api.list_controllers() if e.meta.get("builtin")]


def summary(title: str, values: dict[str, object]) -> str:
    """A few words that say what a folded section is set to."""

    def text(path: str) -> str:
        value = values.get(path)
        return number_text(value) if is_number(value) else str(value or "")

    if title == "Room":
        kind = values.get("room.kind")
        if kind is None:
            return "constant"
        if kind == "day_night":
            half = values.get("room.swing_C")
            half = number_text(half / 2) if is_number(half) else "?"
            return f"day and night, {text('room.mean_C')} ± {half} °C"
        return str(kind)
    end = values.get("sim.t_end_s")
    hours = number_text(round(end / 3600, 2)) if is_number(end) else ""
    return {
        "Target": f"{text('setpoint.kind')}, {hours} h" if hours else text("setpoint.kind"),
        "Controller": text("controller.name"),
        "Model": text("model.name"),
        "Start": {
            "rest": "at room temperature",
            "steady": f"holding {text('initial.T_probe')} °C",
        }.get(text("initial.mode"), text("initial.mode")),
        "Heater": f"{text('actuator.P_rated_W')} W, {text('actuator.period_s')} s period",
        "Sensor": text("sensor.name"),
        "Simulation": f"records every {text('sim.record_dt_s')} s",
    }[title]
