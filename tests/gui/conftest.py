"""Tests of the window run without a screen. They are skipped if PySide6 isn't installed."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets", reason="needs: uv sync --extra gui", exc_type=ImportError)

from PySide6.QtCore import QCoreApplication, QEvent, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from bathsim.gui.app import make_window  # noqa: E402
from gui.waiting import settle  # noqa: E402

SHORT = """
[controller]
name = "firmware_pid"

[controller.params]
Ki = 0.00002

[setpoint]
kind = "recipe"

[[setpoint.segments]]
kind = "step"
to_C = 30
duration_h = 2

[[setpoint.segments]]
kind = "ramp"
to_C = 28
rate_C_per_h = 1

[sim]
record_dt_s = 10
"""


@pytest.fixture(scope="session")
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def prefs(tmp_path):
    return QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def warnings(monkeypatch):
    """Messages that would have opened a box and waited for a click."""
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda parent, title, text: shown.append(text))
    return shown


@pytest.fixture
def scenario_file(tmp_path):
    path = tmp_path / "short.toml"
    path.write_text(SHORT, "utf-8")
    return path


@pytest.fixture
def window(app, prefs, warnings, scenario_file):
    w = make_window(app, prefs)
    w.show()
    assert w.open_file(scenario_file)
    settle(w)
    yield w
    w.bench.saved = w.bench.session.scenario  # nothing to ask about when it closes
    w.close()
    delete(w)


def delete(window):
    """Destroy a window now. Old ones would slow down every later change of the theme."""
    window.themes.disconnect_from_app()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()
