"""Session: editing, undo, background runs, and what happens when things go wrong."""

import threading
import time

import numpy as np
import pytest
from helpers import ROOT, write_level

from bathsim import api
from bathsim.core.scenario import Scenario

LONG = 3e6  # seconds of bath time: far more than any test waits for


@pytest.fixture
def s():
    session = api.Session(
        Scenario.from_dict(
            {
                "controller": {"name": "firmware_pid"},
                "setpoint": {"kind": "constant", "T_C": 50},
                "sim": {"t_end_s": 120, "record_dt_s": 10},
            }
        )
    )
    session.events = []
    session.on_change(session.events.append)
    yield session
    session.cancel()
    assert session.wait(10)


def kinds(s, skip=("progress",)):
    return [e.kind for e in s.events if e.kind not in skip]


def wait_until(condition, timeout=10):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


def write(path, value=0.3, extra=""):
    return write_level(path, name="mine", value=value, extra=extra)


# ---- editing and undo --------------------------------------------------------------------


def test_edits_and_undo(s):
    first = s.scenario
    s.set_value("controller.params.Kp", 0.1)
    s.set_values({"controller.params.Ki": 0.001, "setpoint.T_C": 40})
    assert s.scenario.setpoint.params["T_C"] == 40 and s.can_undo and not s.can_redo
    assert s.undo() and s.scenario.controller.params == {"Kp": 0.1}
    assert s.undo() and s.scenario == first and not s.undo()
    assert s.redo() and s.redo() and not s.redo()
    assert s.scenario.setpoint.params["T_C"] == 40
    s.undo()
    s.set_value("sim.seed", 1)
    assert not s.can_redo
    assert kinds(s) == ["scenario"] * 8


def test_an_edit_that_changes_nothing_is_not_a_step(s):
    s.set_value("setpoint.T_C", 50)
    assert not s.can_undo and s.events == []


def test_a_drag_is_one_undo_step(s):
    first = s.scenario
    s.begin_edit()
    for Kp in (0.1, 0.2, 0.3):
        s.set_value("controller.params.Kp", Kp)
    s.end_edit()
    assert s.undo() and s.scenario == first and not s.can_undo
    s.begin_edit()
    s.set_value("controller.params.Kp", 0.5)
    assert s.can_undo and s.undo() and s.scenario == first  # undo also ends a drag
    s.begin_edit()
    s.end_edit()
    s.end_edit()
    assert not s.can_undo


def test_impossible_edits_are_refused_and_bad_values_are_kept(s):
    with pytest.raises(api.ValidationError):
        s.set_value("controler.params.Kp", 1)
    assert not s.can_undo
    s.set_value("controller.params.Kp", -1)
    assert [i.path for i in s.issues] == ["controller.params.Kp"]
    for run in (s.run, s.run_async):
        with pytest.raises(api.ValidationError):
            run()
    assert not s.running and "run_started" not in kinds(s)
    s.set_value("controller.params.Kp", 0.1)
    assert s.issues == [] and s.run() is s.result


def test_choosing_blocks_drops_the_old_values(s):
    s.set_values({"controller.params.Kp": 0.1, "model.params.theta_s": 20})
    s.choose_model("theoretical_4node")
    s.choose_controller("bang_bang")
    s.choose("sensor", "ideal", sample_period_s=2)
    s.choose("room", "day_night", mean_C=21)
    s.choose("controller", "constant_duty", duty=0.4)
    assert s.issues == []
    d = s.scenario.to_dict()
    assert d["model"] == {"name": "theoretical_4node"}
    assert d["controller"] == {"name": "constant_duty", "params": {"duty": 0.4}}
    assert d["sensor"] == {"name": "ideal", "sample_period_s": 2}
    s.choose("room", None)
    assert s.scenario.room is None
    with pytest.raises(api.ValidationError):
        s.choose("sim", "x")


def test_settings_follow_the_scenario(s):
    s.choose_controller("firmware_pid", param_set="session2_2026-07-15")
    Ki = next(x for x in s.settings if x.path == "controller.params.Ki")
    assert Ki.value == 0.001


# ---- results -----------------------------------------------------------------------------


def test_run_is_simulate(s):
    r = s.run()
    assert np.array_equal(r["T_probe"], api.simulate(s.scenario)["T_probe"])
    assert s.result is r and s.is_current and not s.running
    assert kinds(s) == ["run_started", "result"]
    s.set_value("setpoint.T_C", 45)
    assert not s.is_current
    s.undo()
    assert s.is_current


def test_pins(s):
    with pytest.raises(ValueError, match="no result"):
        s.pin("a")
    first = s.run()
    s.pin("before")
    s.set_value("setpoint.T_C", 45)
    s.run()
    assert s.pinned["before"] is first and s.result is not first
    s.pinned.clear()  # a copy
    s.unpin("before")
    assert s.pinned == {} and kinds(s).count("pins") == 2


def test_background_run(s):
    s.run_async()
    assert s.wait(10)
    assert s.is_current and kinds(s) == ["run_started", "result"]
    fractions = [e.value for e in s.events if e.kind == "progress"]
    assert fractions == sorted(fractions) and fractions[-1] == 1


def test_the_last_of_many_quick_edits_wins(s):
    s.set_value("sim.t_end_s", LONG)
    s.run_async()
    s.set_value("sim.t_end_s", 60)
    for T in np.linspace(40, 60, 100):
        s.set_value("setpoint.T_C", float(T))
        s.run_async()
    assert s.wait(20)
    assert s.is_current and s.result["setpoint"][0] == 60
    assert "cancelled" not in kinds(s)  # overtaken is not the same as cancelled


def test_a_quick_run_finishes_even_if_a_newer_one_waits(s):
    """So a plot keeps updating while a slider moves."""
    s.set_value("sim.t_end_s", 60)

    def edit_once(event):
        if event.kind == "run_started" and s.scenario.setpoint.params["T_C"] == 50:
            s.set_value("setpoint.T_C", 45)
            s.run_async()

    s.on_change(edit_once)
    s.run_async()
    wait_until(lambda: kinds(s).count("result") == 2)
    results = [e.value["setpoint"][0] for e in s.events if e.kind == "result"]
    assert results == [50, 45]


def test_cancel(s):
    s.set_value("sim.t_end_s", LONG)
    s.run_async()
    wait_until(lambda: "progress" in [e.kind for e in s.events])
    s.run_async()  # one waiting as well
    s.cancel()
    assert s.wait(10) and not s.running
    assert s.result is None and kinds(s)[-1] == "cancelled" and "result" not in kinds(s)
    s.cancel()  # nothing to do
    assert kinds(s).count("cancelled") == 1


def test_undo_during_a_run_and_run_now_replaces_the_background_run(s):
    s.set_value("sim.t_end_s", LONG)
    s.run_async()
    s.undo()
    r = s.run()
    assert r.t[-1] == 120 and s.result is r and not s.running


def test_run_can_be_cancelled_from_another_thread(s):
    s.set_value("sim.t_end_s", LONG)
    timer = threading.Timer(0.2, s.cancel)
    timer.start()
    with pytest.raises(api.SimulationCancelled):
        s.run()
    assert not s.running


def test_a_listener_may_start_a_background_run_during_run(s):
    def again(event):
        if event.kind == "result" and s.scenario.sim.seed == 0:
            s.set_value("sim.seed", 1)
            s.run_async()

    s.on_change(again)
    s.run()
    assert s.wait(10) and s.is_current and s.result.scenario.sim.seed == 1


def test_a_listener_cannot_wait_for_itself(s):
    seen = []

    def bad(event):
        if event.kind == "run_started":
            try:
                s.wait()
            except RuntimeError as exc:
                seen.append(str(exc))

    s.on_change(bad)
    s.run_async()
    assert s.wait(10) and len(seen) == 1


def test_broken_listeners_are_ignored_and_can_be_removed(s, caplog):
    stop = s.on_change(lambda event: 1 / 0)
    s.run()
    assert s.is_current and "listener failed" in caplog.text
    stop()
    stop()
    caplog.clear()
    s.run()
    assert caplog.text == ""


# ---- your own controller file ------------------------------------------------------------


def test_editing_the_controller_file(s, tmp_path, monkeypatch):
    f = write(tmp_path / "mine.cpp", extra=" + 0")
    monkeypatch.chdir(tmp_path)
    s.choose_controller("mine", file="mine.cpp")
    assert s.run()["duty"][-1] == 0.3 and s.is_current
    s.pin("old")
    write(f, value=0.6)
    assert not s.is_current
    s.events.clear()
    s.reload_controller()
    assert kinds(s) == ["scenario"]
    assert s.run()["duty"][-1] == 0.6 and s.is_current
    assert "level + 0" in s.pinned["old"].meta["controller_source"]
    f.unlink()
    assert not s.is_current and [i.path for i in s.issues] == ["controller.file"]


def test_a_failing_controller_is_reported(s, tmp_path):
    s.choose_controller("mine", file=write(tmp_path / "mine.cpp", extra=" / 0.0"))
    s.run_async()
    assert s.wait(10)
    assert s.error == "ValueError: mine returned inf at t = 0.75 s"
    assert s.events[-1] == api.Event("run_failed", s.error)
    with pytest.raises(ValueError, match="mine returned inf"):
        s.run()
    s.choose_controller("bang_bang")
    s.run_async()
    assert s.wait(10) and s.error is None and s.is_current


def test_reload_needs_a_file(s):
    with pytest.raises(ValueError, match="doesn't come from a file"):
        s.reload_controller()


def test_saving_keeps_the_controller_findable(s, tmp_path):
    s.choose_controller("mine", file=write(tmp_path / "mine.cpp", value=0.5))
    saved = api.load_scenario(s.save(tmp_path / "out" / "tuned.toml"))
    assert saved.controller_path().samefile(tmp_path / "mine.cpp") and api.validate(saved) == []
    if tmp_path.drive == ROOT.drive:  # there is no relative path to another drive on Windows
        assert saved.controller.file == "../mine.cpp"


def test_open_starts_over_but_keeps_pins(s):
    s.run()
    s.pin("before")
    s.set_value("setpoint.T_C", 40)
    other = s.scenario.with_value("setpoint.T_C", 35)
    s.open(other)
    assert s.scenario is other and s.result is None
    assert not s.can_undo and not s.can_redo and list(s.pinned) == ["before"]


def test_a_checked_run_needs_no_second_check(s):
    checked = s.check()
    assert checked.issues == s.issues == []
    s.run_async(checked.run)
    assert s.wait(10) and s.is_current
    s.set_value("setpoint.T_C", 45)
    with pytest.raises(ValueError, match="another scenario"):
        s.run_async(checked.run)
    s.set_value("setpoint.T_C", -500)
    checked = s.check()
    assert checked.run is None and checked.issues == s.issues != []
