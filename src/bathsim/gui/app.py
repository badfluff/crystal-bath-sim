"""Starting the window."""

from __future__ import annotations

import sys
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from bathsim.gui.theme import ThemeSwitch
from bathsim.gui.window import MainWindow
from bathsim.gui.workbench import Workbench


def make_window(app: QApplication, prefs: QSettings) -> MainWindow:
    pg.setConfigOptions(antialias=True)
    return MainWindow(Workbench(prefs), ThemeSwitch(app, prefs))


def run(scenario: Path | None = None) -> int:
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
    return app.exec()
