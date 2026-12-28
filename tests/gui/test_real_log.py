"""Logs of the real bath in the window, and exporting."""

import csv

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QFileDialog

from bathsim.gui.theme import DARK
from gui.waiting import pump, settle, until


@pytest.fixture
def with_log(window, log_dir):
    assert window.open_log(log_dir / "session_5.csv")
    until(lambda: window.log.watched)
    return window


def test_a_log_and_the_model(with_log):
    window = with_log
    assert list(window.curves()) == ["log", "replay"]
    assert window.axis.end_h == pytest.approx(window.log.log.duration_s / 3600)
    assert window.log.comparison.rms_C < 1 and window.segments.isHidden()
    table = window.docks["log"].widget().table
    assert table.item(1, 1).text() == f"{window.log.comparison.rms_C:.3f}"
    window.docks["runs"].raise_()
    until(lambda: not window.log.watched)
    assert list(window.curves()) == ["current"]


def test_it_follows_the_model(with_log):
    window = with_log
    before = window.log.comparison.rms_C
    window.bench.session.set_value("model.params.K_K_per_W", 0.8)
    pump(window)
    assert window.log.comparison.rms_C > before
    window.bench.session.set_value("model.params.K_K_per_W", -5)
    pump(window)
    assert window.log.comparison is None and window.log.problem
    assert list(window.curves()) == ["log"]


def test_the_checkboxes(with_log):
    window = with_log
    window.log.show("run", True)
    window.log.show("model", False)
    assert list(window.curves()) == ["log", "current"]


def test_every_log_opens(window, log_dir, warnings):
    for path in sorted(log_dir.glob("*.csv")):
        assert window.open_log(path), path.name
        assert window.log.comparison or "no heater duty" in window.log.problem
    assert warnings == []


def test_other_files_are_refused(window, tmp_path, warnings):
    (tmp_path / "x.csv").write_text("a,b\n1,2\n")
    assert not window.open_log(tmp_path / "x.csv")
    assert "timestamp" in warnings[0] and window.log.log is None


def test_a_picture_is_always_light(window, tmp_path):
    window.themes.set_mode("dark")
    window.docks["duty"].close()
    window.save_picture(tmp_path / "four.png")
    image = QImage(str(tmp_path / "four.png"))
    assert image.width() == 2200 and image.pixelColor(2, 2).name() == "#ffffff"
    window.docks["duty"].show()
    window.save_picture(tmp_path / "all.png")
    assert QImage(str(tmp_path / "all.png")).height() > image.height()
    assert window.plots["error"]._theme is DARK  # the window itself didn't change


def test_exporting_data(window, tmp_path, monkeypatch):
    settle(window)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "out"), ""))
    window.ask_export("Data", ".csv", window.save_data)
    with (tmp_path / "out.csv").open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == len(window.bench.run.result.t) and "T_probe" in rows[0]


def test_a_failed_export_says_so(window, tmp_path, monkeypatch, warnings):
    target = str(tmp_path / "nowhere" / "x.png")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (target, ""))
    window.ask_export("Picture", ".png", window.save_picture)
    assert len(warnings) == 1
