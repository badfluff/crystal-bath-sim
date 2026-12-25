"""The settings panel, saving, and running on every change."""

import pytest
from helpers import write_level
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QMessageBox

from bathsim import api
from bathsim.gui.settings_panel import label_of
from bathsim.gui.widgets import Slider
from gui.waiting import settle, until

KI = "controller.params.Ki"
Button = QMessageBox.StandardButton


def pump():
    """Let the window take in a change."""
    QTest.qWait(40)


def slider(window, path):
    grid = window.settings.sections["Controller"].grid
    row = grid.getItemPosition(grid.indexOf(window.settings.rows[path].label))[0]
    widget = grid.itemAtPosition(row, 1).widget()
    assert isinstance(widget, Slider)
    return widget


def type_in(window, path, text):
    field = window.settings.rows[path].field
    field.setFocus()
    field.selectAll()
    QTest.keyClick(field, Qt.Key.Key_Delete)
    QTest.keyClicks(field, text)
    QTest.keyClick(field, Qt.Key.Key_Return)
    pump()


@pytest.fixture
def answer(monkeypatch):
    """Answers the next questions, and records them."""
    asked, answers = [], []

    def question(parent, title, text, *_):
        asked.append(title)
        return answers.pop(0)

    monkeypatch.setattr(QMessageBox, "question", question)
    answers_and_questions = (answers, asked)
    return answers_and_questions


def test_every_setting_has_a_row(window):
    shown = set(window.settings.rows)
    hidden = {s.path for s in window.bench.session.settings} - shown
    hidden = {p for p in hidden if not p.startswith("setpoint.segments")}  # in their own table
    assert hidden <= {"controller.file", "controller.param_set", "model.param_set"}


def test_a_slider_drag_runs_and_is_one_undo_step(window):
    before = window.bench.run
    handle = slider(window, KI)
    handle.setSliderDown(True)
    for position in (6, 9, 12):
        handle.setValue(position)
        pump()
    handle.setSliderDown(False)
    settle(window)
    session = window.bench.session
    assert session.scenario.controller.params["Ki"] == 0.00006
    assert window.settings.rows[KI].field.text() == "0.00006"
    assert window.bench.run is not before
    assert window.settings.rows[KI].label.text().startswith("•")
    assert "(edited)" in window.windowTitle()
    window.undo_action.trigger()
    pump()
    assert session.scenario.controller.params["Ki"] == 0.00002 and not session.can_undo
    assert handle.value() == 4 and "(edited)" not in window.windowTitle()


def test_typing_outside_the_range_widens_it(window):
    type_in(window, KI, "0.001")
    assert window.bench.session.scenario.controller.params["Ki"] == 0.001
    handle = slider(window, KI)
    assert handle.value() == handle.maximum()


def test_a_bad_value_turns_red_and_stops_runs(window):
    run = window.bench.run
    type_in(window, KI, "5")
    field = window.settings.rows[KI].field
    assert field.property("bad") and window.bench.status_is_bad
    assert window.bench.run is run
    type_in(window, KI, "abc")  # not a number: nothing to put in the scenario
    assert field.property("bad") and window.bench.session.scenario.controller.params["Ki"] == 5
    type_in(window, KI, "0.00003")
    settle(window)
    assert not field.property("bad") and not window.bench.status_is_bad


def test_the_range_box(window):
    popup = window.settings._ask_range(KI)
    popup.boxes["Max"].setText("0.0004")
    popup.boxes["Max"].editingFinished.emit()
    popup.boxes["Step"].setText("0.0001")
    popup.boxes["Step"].editingFinished.emit()
    handle = slider(window, KI)
    assert handle.maximum() == 4
    popup.boxes["Max"].setText("7")
    popup.boxes["Max"].editingFinished.emit()
    assert "within" in popup.message.text() and handle.maximum() == 4
    popup._reset()
    assert handle.maximum() == 40


def test_the_length_is_shown_in_hours(window):
    window.settings.sections["Simulation"].button.click()
    assert window.settings.rows["sim.t_end_s"].field.text() == "4"
    type_in(window, "sim.t_end_s", "3")
    assert window.bench.session.scenario.sim.t_end_s == 3 * 3600
    settle(window)
    assert window.axis.end_h == pytest.approx(3)
    type_in(window, "sim.t_end_s", "")
    assert window.bench.session.scenario.sim.t_end_s is None


def test_switching_blocks_rebuilds_the_rows(window):
    panel = window.settings
    for path, value in (
        ("setpoint.kind", "constant"),
        ("controller.name", "bang_bang"),
        ("model.name", "theoretical_4node"),
        ("room.kind", "day_night"),
        ("initial.mode", "steady"),
        ("sensor.name", "ideal"),
        ("actuator.name", "slow_pwm"),
        ("solver.name", "euler"),
    ):
        panel._choose(path, value)
        pump()
        assert window.bench.session.issues == [], path
    settle(window)
    assert "setpoint.T_C" in panel.rows and KI not in panel.rows
    assert "setpoint.segments[0].to_C" not in panel.rows


def test_your_own_controller(window, tmp_path, warnings):
    window.settings.use_controller_file(write_level(tmp_path / "mine.cpp", name="mine"))
    settle(window)
    scn = window.bench.session.scenario
    assert (scn.controller.name, scn.controller.file) == ("mine", "mine.cpp")
    assert "controller.params.level" in window.settings.rows
    box = window.settings.rows["controller.name"].field
    assert box.currentText() == "mine (mine.cpp)"
    window.settings._choose("controller.name", "firmware_pid")
    settle(window)
    assert window.bench.session.scenario.controller.file == ""
    (tmp_path / "bad.cpp").write_text("int main(")
    window.settings.use_controller_file(tmp_path / "bad.cpp")
    assert "bad.cpp" in warnings[0]
    assert window.bench.session.scenario.controller.name == "firmware_pid"


def test_without_running_on_every_change(window):
    window.auto_action.setChecked(False)
    run = window.bench.run
    type_in(window, KI, "0.00003")
    assert window.bench.run is run and not window.bench.session.running
    assert "F5" in window.status.text()
    window.run_action.trigger()
    settle(window)
    assert window.bench.run is not run
    type_in(window, KI, "0.00004")
    window.auto_action.setChecked(True)
    settle(window)


def test_saving_warns_about_comments(window, answer):
    answers, asked = answer
    path = window.bench.path
    path.write_text("# my notes\n" + path.read_text("utf-8"), "utf-8")
    type_in(window, KI, "0.00003")
    answers += [Button.Cancel, Button.Yes]
    window.save_action.trigger()
    assert "my notes" in path.read_text("utf-8") and window.bench.edited
    window.save_action.trigger()
    assert "my notes" not in path.read_text("utf-8") and not window.bench.edited
    assert api.load_scenario(path).controller.params["Ki"] == 0.00003
    window.save_action.trigger()
    assert len(asked) == 2  # there are no comments left to lose


def test_saving_elsewhere_keeps_the_controller_file(window, tmp_path):
    window.settings.use_controller_file(write_level(tmp_path / "mine.cpp", name="mine"))
    settle(window)
    (tmp_path / "sub").mkdir()
    assert window.save_file(tmp_path / "sub" / "copy")
    assert window.bench.path.name == "copy.toml" and not window.bench.edited
    assert window.bench.session.scenario.controller.file == "../mine.cpp"
    assert window.bench.session.issues == []


def test_closing_asks_about_changes(window, answer):
    answers, _ = answer
    type_in(window, KI, "0.00003")
    answers += [Button.Cancel, Button.Save]
    assert not window.close() and window.isVisible()
    assert window.close()
    assert api.load_scenario(window.bench.path).controller.params["Ki"] == 0.00003


def test_new_file(window):
    window.new_action.trigger()
    settle(window)
    assert window.bench.path is None and window.windowTitle().startswith("New scenario")


def test_undo_belongs_to_the_window_once_typing_is_done(window):
    type_in(window, KI, "0.00003")
    field = window.settings.rows[KI].field
    window.activateWindow()
    field.setFocus()
    QTest.keyClick(field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    pump()
    assert window.bench.session.scenario.controller.params["Ki"] == 0.00002
    until(lambda: field.text() == "0.00002")


def test_labels_drop_the_unit():
    def named(path, unit):
        return label_of(api.Setting(path, "number", 1, "", unit))

    assert named("model.params.R_tote_room_K_per_W", "K/W") == "R tote room"
    assert named("setpoint.rate_C_per_h", "°C/h") == "Rate"
    assert named("controller.params.Kp", "1/°C") == "Kp"


def test_problems_without_a_row_are_written_out(window):
    window.bench.session.set_value("setpoint.segments", [])
    pump()
    label: QLabel = window.settings.problems
    assert not label.isHidden() and "setpoint.segments" in label.text()
