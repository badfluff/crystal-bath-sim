"""Your own controller file: rerun on save, compiler errors, copies, and the editor."""

import shutil
import sys
import time
from pathlib import Path

import pytest
from helpers import write_level
from PySide6.QtWidgets import QFileDialog

from bathsim import api
from bathsim.gui import editor
from bathsim.gui.messages import messages_of
from gui.waiting import settle, until


@pytest.fixture
def opened(monkeypatch):
    """Files that would have been opened in an editor."""
    calls = []
    monkeypatch.setattr(editor, "open_file", lambda prefs, path, line=1: calls.append((path, line)))
    return calls


@pytest.fixture
def own(window, tmp_path):
    """The window with a controller from a file."""
    path = write_level(tmp_path / "mine.cpp", name="mine", value=0.25)
    window.settings.use_controller_file(path)
    settle(window)
    return path


def duty_of(window):
    return window.bench.run.result["duty"][-1]


def test_saving_the_file_runs_again(window, own):
    assert duty_of(window) == 0.25
    write_level(own, name="mine", value=0.5)
    until(lambda: window.bench.run and duty_of(window) == 0.5)
    settle(window)
    assert window.messages.messages == []


def test_a_mistake_shows_its_line_and_opens_there(window, own, opened):
    run = window.bench.run
    write_level(own, name="mine", extra=" + typo")
    until(lambda: window.messages.messages)
    first = window.messages.messages[0]
    assert "typo" in first.text and first.line == 8 and first.where == "mine.cpp, line 8"
    assert window.bench.status_is_bad and "mine.cpp, line 8" in window.bench.status
    assert window.docks["messages"].windowTitle().startswith("Messages (")
    assert not window.docks["messages"].visibleRegion().isEmpty()  # in front of the other tabs
    assert window.bench.run is run  # still on the plots
    assert "controller.params.level" in window.settings.rows  # and its sliders are still there
    assert window.settings.rows["controller.name"].field.property("bad")
    window.messages.table.cellClicked.emit(0, 1)
    assert opened == [(own, 8)] or opened == [(own.resolve(), 8)]
    write_level(own, name="mine", value=0.75)
    until(lambda: duty_of(window) == 0.75)
    settle(window)
    assert window.messages.messages == [] and not window.bench.status_is_bad


def test_a_parameter_that_is_gone_does_not_block_runs(window, own):
    window.bench.session.set_value("controller.params.level", 0.4)
    settle(window)
    write_level(own, name="mine", param="strength", value=0.6)
    until(lambda: duty_of(window) == 0.6)
    settle(window)
    assert window.bench.session.issues == []
    assert "controller.params.strength" in window.settings.rows


def test_a_new_name_in_the_file_is_followed(window, own):
    write_level(own, name="renamed", value=0.6)
    until(lambda: duty_of(window) == 0.6)
    assert window.bench.session.scenario.controller.name == "renamed"


def test_only_the_current_file_is_watched(window, own):
    assert [f.name for f in window.bench.watch.files] == ["mine.cpp"]
    window.settings._choose("controller.name", "firmware_pid")
    settle(window)
    assert window.bench.watch.files == ()


def test_a_copy_behaves_the_same(window, tmp_path, monkeypatch, opened):
    before = window.bench.run.result
    target = tmp_path / "my pid.cpp"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(target), ""))
    window.settings.own_code.click()
    settle(window)
    scn = window.bench.session.scenario
    assert (scn.controller.name, scn.controller.file) == ("my_pid", "my pid.cpp")
    assert scn.controller.params["Ki"] == 0.00002
    assert (window.bench.run.result["T_probe"] == before["T_probe"]).all()
    assert opened == [(target, 1)] and window.settings.own_code.text() == "Open in editor"
    window.undo_action.trigger()  # one step
    settle(window)
    assert window.bench.session.scenario.controller.name == "firmware_pid"


def test_a_copy_needs_its_own_name(window, tmp_path, monkeypatch, warnings):
    target = tmp_path / "bang_bang.cpp"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(target), ""))
    window.settings.ask_copy()
    assert "another file name" in warnings[0] and not target.exists()


def test_every_builtin_can_be_copied(tmp_path):
    for entry in api.list_controllers():
        if entry.meta.get("builtin"):
            path = api.copy_controller(entry.name, tmp_path / f"copy_{entry.name}.cpp")
            assert api.load_controller_file(path).name == f"copy_{entry.name}"
    with pytest.raises(ValueError, match="no built-in"):
        api.copy_controller("nope", tmp_path / "x.cpp")


@pytest.mark.parametrize(
    ("line", "where", "text"),
    [
        ("my.cpp:27:16: error: 'x' was not declared", "my.cpp, line 27", "'x' was not declared"),
        ("my.cpp(27): error C2065: 'x': undeclared", "my.cpp, line 27", "'x': undeclared"),
        ("my.cpp(3,5): fatal error C1083: no file", "my.cpp, line 3", "no file"),
        ("my.cpp:1:10: fatal error: a.hpp: No such file", "my.cpp, line 1", "a.hpp: No such file"),
        (r"C:\a b\gain.hpp(4): error C2143: bad", "gain.hpp, line 4", "bad"),
    ],
)
def test_reading_compiler_errors(line, where, text):
    if "\\" in line and sys.platform != "win32":
        where = where.replace("gain.hpp", r"C:\a b\gain.hpp")  # not a path here
    issue = api.Issue(
        "error", "controller.file", f"my.cpp doesn't compile:\n{line}\n... and 2 more"
    )
    first, more = messages_of([issue], Path("/x/my.cpp"))
    assert (first.where, first.text) == (where, text) and more.text == "... and 2 more"


def test_other_messages():
    missing = api.Issue("error", "controller.file", "can't read /x/my.cpp: No such file")
    [m] = messages_of([missing], Path("/x/my.cpp"))
    assert m.text == missing.message and m.where == "my.cpp"
    assert messages_of([], None, "it broke")[0].text == "it broke"
    assert messages_of([], None) == []


def test_editor_commands(monkeypatch, tmp_path, prefs):
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "nope" else f"/bin/{name}")
    file = tmp_path / "a b.cpp"
    assert editor.command_for("", file, 7) == ["/bin/code", "--goto", f"{file}:7"]
    assert editor.command_for("np -n{line} {file}", file, 7) == ["/bin/np", "-n7", str(file)]
    assert editor.command_for('"vim"', file) == ["/bin/vim", str(file)]
    assert editor.command_for("nope", file) is None
    prefs.setValue("editor", "nope {file}")
    assert "'nope'" in editor.open_file(prefs, file)


def test_a_file_that_failed_is_not_compiled_again(tmp_path, monkeypatch):
    path = write_level(tmp_path / "bad.cpp", extra=" + typo")
    for _ in range(2):
        with pytest.raises(ValueError, match="typo"):
            api.load_controller_file(path)
        monkeypatch.setattr("bathsim.controllers.compiled.compile_file", None)


def test_a_file_that_is_not_text(tmp_path):
    path = tmp_path / "bad.cpp"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ValueError, match="UTF-8"):
        api.load_controller_file(path)


def test_the_window_stays_usable_while_compiling(window, own, monkeypatch):
    real = api.load_controller_file
    monkeypatch.setattr(api, "load_controller_file", lambda p: (time.sleep(0.5), real(p))[1])
    write_level(own, name="mine", value=0.5)
    until(lambda: "Compiling" in window.bench.status)
    start = time.monotonic()
    window.axis.set_cursor(1.0)
    until(lambda: duty_of(window) == 0.5)
    assert time.monotonic() - start > 0.3
