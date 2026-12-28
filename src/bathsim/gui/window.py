"""The main window: toolbar, menus, and panels that can be moved, detached and closed."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSizePolicy,
    QTabBar,
    QTabWidget,
    QToolBar,
    QToolButton,
    QWidget,
)

from bathsim.gui import editor, export
from bathsim.gui.messages_panel import MessagesPanel
from bathsim.gui.model_check import ModelCheck
from bathsim.gui.model_check_panel import ModelCheckPanel
from bathsim.gui.plots import KINDS, Curve, Scale, TimeAxis, TimePlot
from bathsim.gui.real_log import RealLog
from bathsim.gui.real_log_panel import RealLogPanel
from bathsim.gui.runs_panel import RunsPanel
from bathsim.gui.scores_panel import ScoresPanel
from bathsim.gui.segment_bar import SegmentBar
from bathsim.gui.settings_panel import SettingsPanel
from bathsim.gui.theme import MODES, ThemeSwitch
from bathsim.gui.workbench import Workbench

#: Raise this when panels are added or renamed, so that older saved layouts are ignored.
LAYOUT_VERSION = 7

#: The panels below the plots, as tabs.
BELOW = ("runs", "scores", "check", "log", "messages")

#: The height of those panels when a new user sees them.
BELOW_HEIGHT = 230
SETTINGS_WIDTH = 380
#: In proportion. The lowest one also has the time labels.
PLOT_HEIGHTS = {"temperature": 190, "error": 140, "rate": 140, "duty": 160}
#: A panel with less content than this opens to its earlier height, not to this one.
MIN_OPEN_HEIGHT = 40

Area = Qt.DockWidgetArea
#: All panels start in one dock area. In a window without a central widget, Qt lets the edge between
#: two areas move in one direction only.
AREA = Area.LeftDockWidgetArea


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
        self.buttons = row
        for sign, tip, slot in (
            ("❐", "Detach, or put back", lambda: dock.setFloating(not dock.isFloating())),
            ("✕", "Close (the View menu brings it back)", dock.close),
        ):
            button = QToolButton(text=sign, toolTip=tip)
            button.setProperty("plain", True)
            button.clicked.connect(lambda _=False, s=slot: s())
            row.addWidget(button)


class FoldButton(QToolButton):
    """Folds a docked panel down to its title and tabs, and opens it again.

    Folded only means that nothing is left of the panel's content, so dragging its edge works too.
    """

    def __init__(self, dock: QDockWidget) -> None:
        super().__init__(dock)
        self._dock = dock
        self.setProperty("plain", True)
        dock.widget().installEventFilter(self)
        dock.topLevelChanged.connect(lambda floating: self.setVisible(not floating))
        self._show_state()

    @property
    def folded(self) -> bool:
        return not self._dock.isFloating() and self._dock.widget().height() <= 4

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Resize:
            self._show_state()
        return super().eventFilter(watched, event)

    def _show_state(self) -> None:
        self.setText("▴" if self.folded else "▾")
        self.setToolTip("Open" if self.folded else "Fold away, for taller plots")


class MainWindow(QMainWindow):
    def __init__(self, bench: Workbench, themes: ThemeSwitch) -> None:
        super().__init__()
        self.bench = bench
        self.themes = themes
        self.docks: dict[str, QDockWidget] = {}
        #: The window's size when the panels were last placed, and what they should keep.
        self._sized: QSize | None = None
        self._below_height = BELOW_HEIGHT
        self._open_height = BELOW_HEIGHT
        self._settings_width = SETTINGS_WIDTH
        self._plot_heights = dict(PLOT_HEIGHTS)
        self._size_timer = QTimer(self, singleShot=True)
        self._size_timer.timeout.connect(self._remember_sizes)
        self.setDockNestingEnabled(True)
        self.setTabPosition(Area.AllDockWidgetAreas, QTabWidget.TabPosition.North)

        self.settings = SettingsPanel(bench)
        self._add_panel("settings", "Settings", self.settings, AREA)
        self.axis = TimeAxis()
        self.plots = {k.key: TimePlot(k, self.axis, themes.theme) for k in KINDS}
        top = self.plots["temperature"]
        self.segments = SegmentBar(self.axis, top, themes.theme)
        top.layout().insertWidget(0, self.segments)
        for kind in KINDS:
            plot = self.plots[kind.key]
            self._add_panel(kind.key, kind.title, plot, AREA, kind.unit, plot.bar)
        self.docks["settings"].installEventFilter(self)
        self._label_timer = QTimer(self, interval=0, singleShot=True)
        self._label_timer.timeout.connect(self._place_time_labels)
        for kind in KINDS:
            self.docks[kind.key].installEventFilter(self)
        self.runs = RunsPanel(bench, themes)
        self._add_panel("runs", "Runs", self.runs, AREA)
        self.scores = ScoresPanel(bench, themes)
        self._add_panel("scores", "All scores", self.scores, AREA)
        self.check = ModelCheck(bench, len(themes.theme.curves))
        self._add_panel("check", "Model check", ModelCheckPanel(self.check, themes), AREA)
        self.check.changed.connect(self._show_curves)
        self.log = RealLog(bench)
        log_panel = RealLogPanel(self.log, themes)
        log_panel.asked_for_file.connect(self.ask_log)
        self._add_panel("log", "Real log", log_panel, AREA)
        self.log.changed.connect(self._show_curves)
        # A tab behind another counts as visible to Qt, except for this signal.
        self.docks["check"].visibilityChanged.connect(self.check.watch)
        self.docks["log"].visibilityChanged.connect(self.log.watch)
        self.docks["scores"].visibilityChanged.connect(self.scores.set_on_screen)
        self.messages = MessagesPanel(bench, themes)
        self._add_panel("messages", "Messages", self.messages, AREA)
        self.messages.counted.connect(self._show_count)
        self.messages.asked_for.connect(self.edit_code)
        self.settings.open_code.connect(self.edit_code)
        bench.compile_failed.connect(lambda: self.show_panel("messages"))
        self.segments.chosen.connect(self.scores.set_segment)
        self.folds = {key: self._make_foldable(self.docks[key]) for key in BELOW}
        self.tabifiedDockWidgetActivated.connect(lambda dock: self._unfold(dock.objectName()))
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
        self._restore_scales()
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

    def _make_foldable(self, dock: QDockWidget) -> FoldButton:
        # Without this, the tab that needs the most height would decide how low all of them go.
        dock.widget().setMinimumHeight(1)
        dock.installEventFilter(self)
        button = FoldButton(dock)
        button.clicked.connect(
            lambda: self._unfold(dock.objectName()) if button.folded else self.fold()
        )
        title = dock.titleBarWidget().buttons
        title.insertWidget(title.count() - 2, button)
        return button

    def fold(self) -> None:
        """Leave only the title and tabs of the panels below the plots."""
        self._set_below_height(1)

    def _unfold(self, key: str) -> None:
        if key in self.folds and self.folds[key].folded:
            self._set_below_height(self._open_height)

    def _in_front(self, keys) -> list[QDockWidget]:
        """Those of the panels that are in the window and not behind another tab."""
        docks = [self.docks[key] for key in keys]
        return [
            d
            for d in docks
            if d.isVisible() and not d.isFloating() and self.rect().intersects(d.geometry())
        ]

    def _set_below_height(self, height: int) -> None:
        """Give the panels below the plots this height, and share the rest among the plots."""
        below, plots = self._in_front(BELOW)[:1], self._in_front(self.plots)
        if below:  # the user may have put panels side by side
            at = below[0].geometry().center().x()
            plots = [
                p for p in plots if p.x() <= at <= p.geometry().right() and p.y() < below[0].y()
            ]
        if not below or not plots:
            return
        room = max(sum(p.height() for p in plots) + below[0].height() - height, len(plots))
        shares = [self._plot_heights[p.objectName()] for p in plots]
        heights = [round(share * room / sum(shares)) for share in shares]
        # To Qt, the row of tabs is part of the height.
        tabs = max((bar.height() for bar in self._tab_bars() if bar.isVisible()), default=0)
        self.resizeDocks([*plots, *below], [*heights, height + tabs], Qt.Orientation.Vertical)

    def _tab_bars(self) -> list[QTabBar]:
        return self.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly)

    def resizeEvent(self, event) -> None:
        # Qt would give the new height to the panels below the plots, and width to the settings.
        super().resizeEvent(event)
        self._keep_sizes()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self, self._keep_sizes)  # Qt has only placed the panels by then

    def _keep_sizes(self) -> None:
        """Leave the panels beside and below the plots as large as the user made them."""
        if not self.isVisible():
            return
        self._set_below_height(self._below_height)
        settings, plots = self._in_front(["settings"]), self._in_front(self.plots)[:1]
        if settings and plots:
            rest = max(settings[0].width() + plots[0].width() - self._settings_width, 1)
            self.resizeDocks(
                [*settings, *plots], [self._settings_width, rest], Qt.Orientation.Horizontal
            )
        self._sized = self.size()

    def show_panel(self, key: str) -> None:
        """Bring a panel to the front, even if it was closed or folded away."""
        self.docks[key].show()
        self.docks[key].raise_()
        self._unfold(key)

    def eventFilter(self, watched, event) -> bool:
        kinds = (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show, QEvent.Type.Hide)
        if event.type() in kinds:
            self._label_timer.start()
        if event.type() == QEvent.Type.Resize and self.size() == self._sized:
            self._size_timer.start(0)
        return super().eventFilter(watched, event)

    def _remember_sizes(self) -> None:
        """The user moved the edge of a panel, or folded one."""
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            self._size_timer.start(50)  # still moving it
            return
        if self.size() != self._sized:
            return
        for dock in self._in_front(["settings"]):
            self._settings_width = dock.width()
        # A pixel is just rounding, and would add up while a window is being resized.
        below = self._in_front(BELOW)[:1]
        if below and abs(below[0].height() - self._below_height) > 2:
            self._below_height = below[0].height()
            if below[0].widget().height() > MIN_OPEN_HEIGHT:
                self._open_height = self._below_height
            self._set_below_height(self._below_height)  # Qt only resized the plot next to it
        else:
            self._plot_heights |= {
                dock.objectName(): dock.height() for dock in self._in_front(self.plots)
            }

    def _place_time_labels(self) -> None:
        """Label the time under a plot, unless another plot right below it does."""
        docked = {d.objectName(): d.geometry() for d in self._in_front(self.plots)}
        for key, plot in self.plots.items():
            box = docked.get(key)
            covered = box is not None and any(
                other.top() > box.bottom()
                and other.left() == box.left()
                and other.width() == box.width()
                for other in docked.values()
            )
            plot.set_time_labels(not covered)

    def _arrange(self) -> None:
        """The layout a new user sees."""
        for dock in self.docks.values():
            dock.setFloating(False)
            dock.show()
        stack = [self.docks[k.key] for k in KINDS]
        below = [self.docks[k] for k in BELOW]
        self.addDockWidget(AREA, self.docks["settings"])
        self.splitDockWidget(self.docks["settings"], stack[0], Qt.Orientation.Horizontal)
        column = [*stack, below[0]]
        for upper, lower in zip(column, column[1:], strict=False):
            self.splitDockWidget(upper, lower, Qt.Orientation.Vertical)
        for dock in below[1:]:
            self.tabifyDockWidget(below[0], dock)
        below[0].raise_()
        self.resizeDocks(
            [*stack, below[0]], [*PLOT_HEIGHTS.values(), BELOW_HEIGHT], Qt.Orientation.Vertical
        )
        self.resizeDocks(
            [self.docks["settings"], stack[0]], [SETTINGS_WIDTH, 980], Qt.Orientation.Horizontal
        )

    def reset_layout(self) -> None:
        self._load_layout(self._default_layout)

    def _load_layout(self, layout: QByteArray) -> bool:
        # Qt makes new tab bars for a layout and leaves the old ones on the screen.
        for bar in self._tab_bars():
            bar.hide()
        return self.restoreState(layout, LAYOUT_VERSION)

    def _restore(self) -> None:
        prefs = self.bench.prefs
        geometry, layout = prefs.value("geometry"), prefs.value("layout")
        if isinstance(geometry, QByteArray):
            self.restoreGeometry(geometry)
        if isinstance(layout, QByteArray):
            if self._load_layout(layout):
                self._below_height = prefs.value("below_height", BELOW_HEIGHT, type=int)
                self._settings_width = prefs.value("settings_width", SETTINGS_WIDTH, type=int)
                for key, height in PLOT_HEIGHTS.items():
                    self._plot_heights[key] = prefs.value(f"plot_height/{key}", height, type=int)

    # ---- vertical scales -----------------------------------------------------------------

    def set_ignore_heat_up(self, on: bool) -> None:
        """For all plots at once. Heights set by hand give way, or nothing would seem to happen."""
        self.bench.prefs.setValue("ignore_heat_up", on)
        for plot in self.plots.values():
            plot.set_scale(replace(plot.scale, ignore_heat_up=on, by_hand=None))

    def _restore_scales(self) -> None:
        prefs = self.bench.prefs
        for key, plot in self.plots.items():
            name = f"scale_option/{key}"
            plot.set_scale(Scale(option=prefs.value(name, False, type=bool)))
            plot.option.toggled.connect(partial(prefs.setValue, name))
        self.heat_up_action.setChecked(prefs.value("ignore_heat_up", False, type=bool))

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
        self.back_action = self._action("&Zoom back", self.axis.go_back, "Backspace")
        self.back_action.setToolTip("Undo the last area selected in a plot (Backspace)")
        self.back_action.setEnabled(False)
        self.axis.can_go_back.connect(self.back_action.setEnabled)
        self.zoom_action = self._action("Show &whole run", self.axis.show_all, "Home")
        self.heat_up_action = QAction("&Ignore heat-up", self, checkable=True)
        self.heat_up_action.setToolTip(
            "Fit the heights to what comes after the bath has settled within 0.25 °C of its target"
        )
        self.heat_up_action.toggled.connect(self.set_ignore_heat_up)
        quit_action = self._action("&Quit", self.close, QKeySequence.StandardKey.Quit)

        file_menu = self.menuBar().addMenu("&File")
        file_menu.addActions([self.new_action, self.open_action, self.save_action, save_as])
        file_menu.addSeparator()
        file_menu.addAction(self._action("Open a &log…", self.ask_log))
        file_menu.addSeparator()
        for title, ending, save in (
            ("Export the plots as a &picture…", ".png", self.save_picture),
            ("Export the run's &data…", ".csv", self.save_data),
        ):
            file_menu.addAction(
                self._action(
                    title, partial(self.ask_export, title.strip("…").replace("&", ""), ending, save)
                )
            )
        file_menu.addSeparator()
        file_menu.addAction(quit_action)

        edit_menu = self.menuBar().addMenu("&Edit")
        edit_menu.addActions([self.undo_action, self.redo_action])
        edit_menu.addSeparator()
        edit_menu.addActions([self.run_action, self.auto_action, self.pin_action])
        edit_menu.addSeparator()
        edit_menu.addAction(self._action("&Editor…", self.ask_editor))

        view_menu = self.menuBar().addMenu("&View")
        view_menu.addActions([self.back_action, self.zoom_action, self.heat_up_action])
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
        bar.addActions([self.run_action, self.auto_action, self.pin_action])
        bar.addSeparator()
        bar.addActions([self.back_action, self.zoom_action])
        box = QCheckBox("Ignore heat-up", toolTip=self.heat_up_action.toolTip())
        box.toggled.connect(self.heat_up_action.setChecked)
        self.heat_up_action.toggled.connect(box.setChecked)
        bar.addWidget(box)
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

    def ask_log(self) -> None:
        start = self.log.log.source_path if self.log.log else self.bench.path
        folder = str(start.parent if start else Path.cwd())
        name, _ = QFileDialog.getOpenFileName(self, "Open a log", folder, "Logs (*.csv)")
        if name:
            self.open_log(Path(name))

    def open_log(self, path: Path) -> bool:
        """Show a log of the real bath, or explain why not."""
        try:
            self.log.open(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Can't open this log", str(exc))
            return False
        self.show_panel("log")
        return True

    def ask_export(self, title: str, ending: str, save) -> None:
        """Ask for a file name, and give it to ``save``."""
        if self.bench.run is None:
            QMessageBox.warning(self, title, "There is no run yet.")
            return
        start = (self.bench.path or Path.cwd() / "run").with_suffix(ending)
        name, _ = QFileDialog.getSaveFileName(self, title, str(start), f"*{ending}")
        if not name:
            return
        try:
            save(Path(name) if Path(name).suffix else Path(name).with_suffix(ending))
        except OSError as exc:
            QMessageBox.warning(self, title, str(exc))

    def save_picture(self, path: Path) -> None:
        """The plots that aren't closed, with the curves and ranges they have now."""
        kinds = [k for k in KINDS if not self.docks[k.key].isHidden()] or list(KINDS)
        scales = {key: plot.scale for key, plot in self.plots.items()}
        export.save_picture(path, self.bench.name, self.curves(), kinds, self.axis, scales)

    def save_data(self, path: Path) -> None:
        """Every signal of the current run."""
        self.bench.run.result.to_csv(path)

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
        self.bench.prefs.setValue("below_height", self._below_height)
        self.bench.prefs.setValue("settings_width", self._settings_width)
        for key, height in self._plot_heights.items():
            self.bench.prefs.setValue(f"plot_height/{key}", height)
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
        if self.log.watched and self.log.trace is not None:
            if self.log.show_log:
                out["log"] = Curve("Measured", 1, self.log.trace)
            if self.log.show_model and self.log.replay is not None:
                out["replay"] = Curve("Model, same heater duty", 2, self.log.replay)
            if self.log.show_run and bench.run is not None:
                out["current"] = Curve("Current run", 0, bench.run.trace)
            return out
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
