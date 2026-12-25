"""The main window: toolbar, menus, and panels that can be moved, detached and closed."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSizePolicy,
    QTabWidget,
    QToolBar,
    QToolButton,
    QWidget,
)

from bathsim.gui import editor
from bathsim.gui.messages_panel import MessagesPanel
from bathsim.gui.model_check import ModelCheck
from bathsim.gui.model_check_panel import ModelCheckPanel
from bathsim.gui.plots import KINDS, Curve, TimeAxis, TimePlot
from bathsim.gui.runs_panel import RunsPanel
from bathsim.gui.scores_panel import ScoresPanel
from bathsim.gui.segment_bar import SegmentBar
from bathsim.gui.settings_panel import SettingsPanel
from bathsim.gui.theme import MODES, ThemeSwitch
from bathsim.gui.workbench import Workbench

#: Raise this when panels are added or renamed, so that older saved layouts are ignored.
LAYOUT_VERSION = 5

#: The panels below the plots, as tabs.
BELOW = ("runs", "scores", "check", "messages")

Area = Qt.DockWidgetArea


class PanelTitle(QWidget):
    """A panel's title bar: name, unit, an optional line of its own, and two buttons.

    Qt moves the panel when this is dragged, and detaches it on a double-click, as long as the
    mouse events reach the panel. Labels let them through.
    """

    def __init__(self, dock: QDockWidget, note: str = "", extra: QWidget | None = None) -> None:
        super().__init__(dock)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 3, 4, 3)
        row.setSpacing(6)
        name = QLabel(dock.windowTitle())
        name.setStyleSheet("font-weight: 600;")
        row.addWidget(name)
        if note:
            unit = QLabel(note)
            unit.setProperty("dim", True)
            unit.setMinimumWidth(1)
            row.addWidget(unit)
        if extra is None:
            row.addStretch(1)
        else:
            row.addWidget(extra, 1)
        for sign, tip, slot in (
            ("❐", "Detach, or put back", lambda: dock.setFloating(not dock.isFloating())),
            ("✕", "Close (the View menu brings it back)", dock.close),
        ):
            button = QToolButton(text=sign, toolTip=tip)
            button.setProperty("plain", True)
            button.clicked.connect(lambda _=False, s=slot: s())
            row.addWidget(button)


class MainWindow(QMainWindow):
    def __init__(self, bench: Workbench, themes: ThemeSwitch) -> None:
        super().__init__()
        self.bench = bench
        self.themes = themes
        self.docks: dict[str, QDockWidget] = {}
        self.setDockNestingEnabled(True)
        self.setTabPosition(Area.AllDockWidgetAreas, QTabWidget.TabPosition.North)
        self.setCorner(Qt.Corner.BottomLeftCorner, Area.LeftDockWidgetArea)

        self.settings = SettingsPanel(bench)
        self._add_panel("settings", "Settings", self.settings, Area.LeftDockWidgetArea)
        self.axis = TimeAxis()
        self.plots = {k.key: TimePlot(k, self.axis, themes.theme) for k in KINDS}
        top = self.plots["temperature"]
        self.segments = SegmentBar(self.axis, top, themes.theme)
        top.layout().insertWidget(0, self.segments)
        for kind in KINDS:
            plot = self.plots[kind.key]
            self._add_panel(
                kind.key, kind.title, plot, Area.RightDockWidgetArea, kind.unit, plot.header
            )
        self.runs = RunsPanel(bench, themes)
        self._add_panel("runs", "Runs", self.runs, Area.BottomDockWidgetArea)
        self.scores = ScoresPanel(bench, themes)
        self._add_panel("scores", "All scores", self.scores, Area.BottomDockWidgetArea)
        self.check = ModelCheck(bench, len(themes.theme.curves))
        self._add_panel(
            "check", "Model check", ModelCheckPanel(self.check, themes), Area.BottomDockWidgetArea
        )
        self.check.changed.connect(self._show_curves)
        # A tab behind another counts as visible to Qt, except for this signal.
        self.docks["check"].visibilityChanged.connect(self.check.watch)
        self.docks["scores"].visibilityChanged.connect(self.scores.set_on_screen)
        self.messages = MessagesPanel(bench, themes)
        self._add_panel("messages", "Messages", self.messages, Area.BottomDockWidgetArea)
        self.messages.counted.connect(self._show_count)
        self.messages.asked_for.connect(self.edit_code)
        self.settings.open_code.connect(self.edit_code)
        bench.compile_failed.connect(self.docks["messages"].raise_)
        self.segments.chosen.connect(self.scores.set_segment)
        self._make_actions()
        self.resize(1360, 900)
        self._arrange()
        self._default_layout = self.saveState(LAYOUT_VERSION)

        bench.file_changed.connect(self._show_file)
        bench.scenario_changed.connect(self._show_file)
        bench.run_changed.connect(self._show_curves)
        bench.pins_changed.connect(self._show_curves)
        bench.status_changed.connect(self._show_status)
        themes.changed.connect(self._show_theme)
        self._show_file()
        self._restore()

    # ---- panels --------------------------------------------------------------------------

    def _add_panel(
        self,
        key: str,
        title: str,
        widget: QWidget,
        area: Area,
        note: str = "",
        extra: QWidget | None = None,
    ) -> None:
        dock = QDockWidget(title, self)
        dock.setObjectName(key)  # saved layouts refer to this
        dock.setWidget(widget)
        dock.setTitleBarWidget(PanelTitle(dock, note, extra))
        self.addDockWidget(area, dock)
        self.docks[key] = dock

    def _arrange(self) -> None:
        """The layout a new user sees."""
        for dock in self.docks.values():
            dock.setFloating(False)
            dock.show()
        stack = [self.docks[k.key] for k in KINDS]
        for above, below in zip(stack, stack[1:], strict=False):
            self.splitDockWidget(above, below, Qt.Orientation.Vertical)
        below = [self.docks[k] for k in BELOW]
        for dock in below[1:]:
            self.tabifyDockWidget(below[0], dock)
        below[0].raise_()
        self.resizeDocks([*stack, below[0]], [190, 135, 135, 115, 255], Qt.Orientation.Vertical)
        self.resizeDocks([self.docks["settings"], stack[0]], [380, 980], Qt.Orientation.Horizontal)

    def reset_layout(self) -> None:
        self.restoreState(self._default_layout, LAYOUT_VERSION)

    def _restore(self) -> None:
        prefs = self.bench.prefs
        geometry, layout = prefs.value("geometry"), prefs.value("layout")
        if isinstance(geometry, QByteArray):
            self.restoreGeometry(geometry)
        if isinstance(layout, QByteArray):
            self.restoreState(layout, LAYOUT_VERSION)

    # ---- menus and toolbar ---------------------------------------------------------------

    def _make_actions(self) -> None:
        self.open_action = self._action("&Open…", self.ask_open, QKeySequence.StandardKey.Open)
        self.new_action = self._action("&New", self.new_file, QKeySequence.StandardKey.New)
        self.save_action = self._action("&Save", self.save, QKeySequence.StandardKey.Save)
        save_as = self._action("Save &as…", self.ask_save, QKeySequence.StandardKey.SaveAs)
        self.undo_action = self._action(
            "&Undo", self.bench.session.undo, QKeySequence.StandardKey.Undo
        )
        self.redo_action = self._action(
            "&Redo", self.bench.session.redo, QKeySequence.StandardKey.Redo
        )
        self.auto_action = QAction("Run on every &change", self, checkable=True)
        self.auto_action.setIconText("Run on every change")
        self.auto_action.setChecked(self.bench.auto)
        self.auto_action.toggled.connect(self.bench.set_auto)
        self.pin_action = self._action("&Pin run", self.pin, "Ctrl+P")
        self.run_action = self._action("&Run", self.bench.start, "F5")
        self.zoom_action = self._action("Show &whole run", self.axis.show_all, "Home")
        quit_action = self._action("&Quit", self.close, QKeySequence.StandardKey.Quit)

        file_menu = self.menuBar().addMenu("&File")
        file_menu.addActions([self.new_action, self.open_action, self.save_action, save_as])
        file_menu.addSeparator()
        file_menu.addAction(quit_action)

        edit_menu = self.menuBar().addMenu("&Edit")
        edit_menu.addActions([self.undo_action, self.redo_action])
        edit_menu.addSeparator()
        edit_menu.addActions([self.run_action, self.auto_action, self.pin_action])
        edit_menu.addSeparator()
        edit_menu.addAction(self._action("&Editor…", self.ask_editor))

        view_menu = self.menuBar().addMenu("&View")
        view_menu.addAction(self.zoom_action)
        view_menu.addSeparator()
        for dock in self.docks.values():
            view_menu.addAction(dock.toggleViewAction())
        view_menu.addAction(self._action("&Reset layout", self.reset_layout))
        view_menu.addSeparator()
        theme_menu = view_menu.addMenu("&Theme")
        group = QActionGroup(self)
        for mode in MODES:
            title = "Same as the system" if mode == "system" else mode.capitalize()
            action = QAction(title, self, checkable=True, checked=mode == self.themes.mode)
            action.triggered.connect(lambda _=False, m=mode: self.themes.set_mode(m))
            group.addAction(action)
            theme_menu.addAction(action)

        bar = QToolBar("Toolbar", self)
        bar.setObjectName("toolbar")
        bar.setMovable(False)
        bar.toggleViewAction().setEnabled(False)  # or it could be hidden and never found again
        self.toolbar = bar
        self.addToolBar(bar)
        bar.addActions([self.open_action, self.save_action])
        bar.addSeparator()
        bar.addActions([self.undo_action, self.redo_action])
        bar.addSeparator()
        bar.addActions([self.run_action, self.auto_action, self.pin_action, self.zoom_action])
        gap = QWidget()
        gap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(gap)
        self.status = QLabel()
        self.status.setContentsMargins(0, 0, 10, 0)
        bar.addWidget(self.status)

    def _action(self, title: str, slot, shortcut=None) -> QAction:
        action = QAction(title, self)
        action.setIconText(title.replace("&", "").rstrip("…"))
        action.triggered.connect(lambda _=False: slot())
        if shortcut is not None:
            action.setShortcut(shortcut)
        return action

    def pin(self) -> None:
        try:
            self.bench.pin()
        except ValueError as exc:
            QMessageBox.warning(self, "Can't pin", str(exc))

    def edit_code(self, path: Path, line: int = 1) -> None:
        """Open a file in the user's editor."""
        problem = editor.open_file(self.bench.prefs, path, line)
        if problem:
            QMessageBox.warning(self, "Can't open the editor", problem)

    def ask_editor(self) -> None:
        text, ok = QInputDialog.getText(
            self,
            "Editor",
            "The command that opens your .cpp files. Leave it empty for VS Code.\n"
            "Example: notepad++ -n{line} {file}",
            text=str(self.bench.prefs.value("editor", "") or ""),
        )
        if ok:
            self.bench.prefs.setValue("editor", text.strip())

    def _show_count(self, count: int) -> None:
        self.docks["messages"].setWindowTitle(f"Messages ({count})" if count else "Messages")

    # ---- files ---------------------------------------------------------------------------

    def ask_open(self) -> None:
        folder = str(self.bench.path.parent if self.bench.path else Path.cwd())
        name, _ = QFileDialog.getOpenFileName(
            self, "Open a scenario", folder, "Scenarios (*.toml);;All files (*)"
        )
        if name and self.may_leave():
            self.open_file(Path(name))

    def new_file(self) -> None:
        if self.may_leave():
            self.bench.new()

    def save(self) -> bool:
        """Save to the open file. Returns False if that didn't happen."""
        path = self.bench.path
        if path is None:
            return self.ask_save()
        if self.bench.saving_loses_comments(path):
            Button = QMessageBox.StandardButton
            answer = QMessageBox.question(
                self,
                "This file has comments",
                f"Saving over {path.name} removes the comments in it. Save anyway?\n\n"
                "Choose No to save under another name.",
                Button.Yes | Button.No | Button.Cancel,
                Button.No,
            )
            if answer != Button.Yes:
                return answer == Button.No and self.ask_save()
        return self.save_file(path)

    def ask_save(self) -> bool:
        start = self.bench.path or Path.cwd() / "scenario.toml"
        name, _ = QFileDialog.getSaveFileName(
            self, "Save the scenario", str(start), "Scenarios (*.toml)"
        )
        return bool(name) and self.save_file(Path(name))

    def save_file(self, path: Path) -> bool:
        path = path if path.suffix else path.with_suffix(".toml")
        try:
            self.bench.save(path)
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.warning(self, "Can't save", str(exc))
            return False
        return True

    def may_leave(self) -> bool:
        """Offer to save changes. Returns False if the user would rather stay."""
        if not self.bench.edited:
            return True
        Button = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self,
            "Save your changes?",
            f"{self.bench.name} has changes that aren't saved.",
            Button.Save | Button.Discard | Button.Cancel,
            Button.Save,
        )
        return answer == Button.Discard or (answer == Button.Save and self.save())

    def open_file(self, path: Path) -> bool:
        """Open a scenario, or explain why not."""
        try:
            self.bench.open(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Can't open this file", str(exc))
            return False
        return True

    def closeEvent(self, event) -> None:
        if not self.may_leave():
            event.ignore()
            return
        self.bench.prefs.setValue("geometry", self.saveGeometry())
        self.bench.prefs.setValue("layout", self.saveState(LAYOUT_VERSION))
        self.check.close()
        self.bench.close()
        super().closeEvent(event)

    # ---- showing -------------------------------------------------------------------------

    def _show_file(self) -> None:
        self.undo_action.setEnabled(self.bench.session.can_undo)
        self.redo_action.setEnabled(self.bench.session.can_redo)
        edited = " (edited)" if self.bench.edited else ""
        self.setWindowTitle(f"{self.bench.name}{edited} – Crystal bath simulator")

    def _show_status(self) -> None:
        self.status.setText(self.bench.status)
        self.status.setProperty("bad", self.bench.status_is_bad)
        self.status.style().polish(self.status)

    def curves(self) -> dict[str, Curve]:
        """What the plots should show, with the current run first."""
        bench = self.bench
        out = {}
        if self.check.watched and self.check.rows:
            for row in self.check.rows:
                if row.run is not None and row.visible and row.color is not None:
                    out[f"model {row.name}"] = Curve(row.name, row.color, row.run.trace)
            return out
        if bench.run is not None and bench.current_visible:
            out["current"] = Curve("Current", 0, bench.run.trace)
        for name, pin in bench.pins.items():
            if pin.visible:
                out[f"pin {name}"] = Curve(name, pin.color, pin.run.trace)
        return out

    def _show_curves(self) -> None:
        curves = self.curves()
        if curves:
            self.axis.set_end(max(c.trace.end_h for c in curves.values()))
        for plot in self.plots.values():
            plot.set_curves(curves)
        first = next(iter(curves.values()), None)
        self.segments.set_phases(first.trace.phases if first else ())

    def _show_theme(self) -> None:
        for plot in self.plots.values():
            plot.set_theme(self.themes.theme)
        self.segments.set_theme(self.themes.theme)
