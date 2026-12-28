"""Starting the window."""

from __future__ import annotations

import sys
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import QSettings, qInstallMessageHandler
from PySide6.QtWidgets import QApplication

from bathsim.gui.theme import ThemeSwitch
from bathsim.gui.window import MainWindow
from bathsim.gui.workbench import Workbench


def make_window(app: QApplication, prefs: QSettings) -> MainWindow:
    pg.setConfigOptions(antialias=True)
    return MainWindow(Workbench(prefs), ThemeSwitch(app, prefs))


def show_qt_message(kind, context, text: str) -> None:
    """Print what Qt has to say, without one harmless message that Qt 6.12 repeats on Windows.

    It is about the timer in a drop-down list's pop-up. Qt then uses a less precise timer, which
    makes no difference there.
    """
    if "Failed to create a precise timer" not in text and sys.stderr is not None:
        print(text, file=sys.stderr)


def run(scenario: Path | None = None) -> int:
    qInstallMessageHandler(show_qt_message)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Crystal bath simulator")
    prefs = QSettings(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, "bathsim", "bathsim-gui"
    )
    window = make_window(app, prefs)
    window.show()
    last = Path(str(prefs.value("last_file", "")))
    if scenario is not None:
        window.open_file(scenario)
    elif last.is_file():
        window.open_file(last)
    if window.bench.path is None:
        window.bench.start()
    code = app.exec()
    qInstallMessageHandler(None)  # Qt may still talk while Python shuts down
    return code
