"""Controllers written in C++: the built-in ones, and your own files."""

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from bathsim import api, cpp_engine
from bathsim.controllers import compiled
from bathsim.controllers.loader import ControllerFileError, load_controller_file
from bathsim.core.registry import CONTROLLERS

engine = pytest.importorskip("bathsim_engine", reason="needs `uv sync --extra cpp`")

ROOT = Path(__file__).resolve().parents[1]
MY_PI = api.load_scenario(ROOT / "configs" / "scenarios" / "my_pi.toml")
MY_PI_CPP = api.load_scenario(ROOT / "configs" / "scenarios" / "my_pi_cpp.toml")

SOURCE = """
#include <bathsim/controller.hpp>
class Level {{
public:
    static constexpr bathsim::ParamInfo params[] = {{{{"{param}", {value}, 0, 1, "", "duty"}}}};
    explicit Level(const double* p) : level(p[0]) {{}}
    void reset(double) {{}}
    double update(const bathsim::Context&) {{ return level{extra}; }}
private:
    double level;
}};
BATHSIM_CONTROLLER(Level, "level", "test")
"""


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    """A cache folder for each test, and no controllers left over from files."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    before = set(CONTROLLERS.names())
    yield
    for name in set(CONTROLLERS.names()) - before:
        CONTROLLERS.unregister(name)


def write(path, param="level", value=0.25, extra=""):
    path.write_text(SOURCE.format(param=param, value=value, extra=extra), encoding="utf-8")
    return path


def duty(cls, **params):
    ctx = api.ControlContext(t=0, dt=2, setpoint=50, measured=49)
    return cls(**params).update(ctx)


# ---- the built-in ones -------------------------------------------------------------------


def test_every_builtin_controller_has_a_cpp_version():
    ours = {
        CONTROLLERS.get(n)
        for n in CONTROLLERS.names()
        if CONTROLLERS.get(n).__module__.startswith("bathsim.controllers.")
    }
    assert ours == set(compiled.BUILTIN)


@pytest.mark.parametrize(("python", "name"), compiled.BUILTIN.items())
def test_both_versions_describe_themselves_the_same(python, name):
    cpp = compiled.builtin_class(name)
    assert (cpp.library.name, cpp.library.doc) == (name, CONTROLLERS.entry(name).description)
    a, b = python.Params(), cpp.Params()
    assert a.to_dict() == b.to_dict()
    for x, y in zip(a.describe(), b.describe(), strict=True):
        m, n = x.meta, y.meta
        assert (m.unit, m.min, m.max, m.doc, m.log) == (n.unit, n.min, n.max, n.doc, n.log)
    assert list(python().telemetry()) == cpp.library.telemetry_names


@pytest.mark.parametrize(("python", "name"), compiled.BUILTIN.items())
def test_both_versions_decide_the_same(python, name, log_dir):
    """Fed with a real log: 40 minutes of noisy temperatures."""
    run = api.load_log(log_dir / "session_2.csv")
    a = api.replay_controller(python(), run)
    b = api.replay_controller(compiled.builtin_class(name)(), run)
    np.testing.assert_allclose(b.duty, a.duty, rtol=0, atol=1e-12)
    for key in a.telemetry:
        np.testing.assert_allclose(b.telemetry[key], a.telemetry[key], rtol=0, atol=1e-12)


def test_cpp_firmware_pid_matches_the_real_board(log_dir):
    run = api.load_log(log_dir / "session_2.csv")
    values = api.find_param_set("firmware_pid", "session2_2026-07-15").params.to_dict()
    out = api.replay_controller(compiled.builtin_class("firmware_pid")(**values), run)
    assert np.sqrt(np.mean((out.duty - run.duty) ** 2)) < 0.003


@pytest.mark.parametrize(
    "source",
    sorted([*(ROOT / "cpp" / "controllers").glob("*.cpp"), *(ROOT / "controllers").glob("*.cpp")]),
    ids=lambda p: p.stem,
)
def test_compiles_the_way_the_board_would(source):
    flags = ["-DARDUINO=10800", "-fno-exceptions", "-fno-rtti", "-fsyntax-only"]
    strict = ["-std=c++17", "-Wall", "-Wextra", "-Werror", f"-I{engine.INCLUDE_DIR}"]
    subprocess.run(["g++", *strict, *flags, source], check=True)


# ---- your own files ----------------------------------------------------------------------


def test_example_matches_its_python_version_on_every_combination():
    results = [
        api.simulate(scn.with_value("sim.engine", e))
        for scn in (MY_PI, MY_PI_CPP)
        for e in ("python", "cpp")
    ]
    made_by = [(r.meta["engine"], r.meta["controller_language"]) for r in results]
    assert made_by == [("python", "python"), ("cpp", "python"), ("python", "cpp"), ("cpp", "cpp")]
    for r in results[1:]:
        assert list(r.signals) == list(results[0].signals)
        for name in r.signals:
            np.testing.assert_allclose(r[name], results[0][name], rtol=0, atol=1e-9, err_msg=name)


def test_parameters_show_up_as_settings():
    settings = {s.path: s for s in api.describe(MY_PI_CPP)}
    Kp = settings["controller.params.Kp"]
    assert (Kp.min, Kp.max, Kp.unit) == (0, 1, "1/°C")
    [issue] = api.validate(MY_PI_CPP.with_value("controller.params.Kp", 5))
    assert issue.path == "controller.params.Kp"


def test_an_edited_file_replaces_the_old_version(tmp_path):
    path = write(tmp_path / "level.cpp")
    old = load_controller_file(path)["level"]
    assert load_controller_file(path)["level"] is old
    write(path, param="strength", value=0.5, extra=" / 2 + 0.5")
    new = load_controller_file(path)["level"]
    assert new.Params().to_dict() == {"strength": 0.5} and duty(new) == 0.75
    assert old.Params().to_dict() == {"level": 0.25} and duty(old) == 0.25


def test_an_edited_include_is_noticed(tmp_path):
    (tmp_path / "gain.hpp").write_text("constexpr double kGain = 2;\n")
    path = write(tmp_path / "level.cpp", extra=" * kGain")
    path.write_text('#include "gain.hpp"\n' + path.read_text())
    assert duty(load_controller_file(path)["level"]) == 0.5
    (tmp_path / "gain.hpp").write_text("constexpr double kGain = 3;\n")
    assert duty(load_controller_file(path)["level"]) == 0.75


def test_an_unchanged_file_is_compiled_only_once(tmp_path, monkeypatch):
    path = write(tmp_path / "level.cpp")
    first = compiled.compile_file(path)
    monkeypatch.setattr(subprocess, "run", None)  # would fail if called
    assert compiled.compile_file(path) == first


def test_mistakes_are_reported_with_the_line(tmp_path):
    path = write(tmp_path / "level.cpp", extra=" + typo")
    with pytest.raises(ControllerFileError, match=r"(?s)doesn't compile.*level\.cpp:8:.*typo"):
        load_controller_file(path)
    scn = MY_PI.with_value("controller", {"name": "level", "file": str(path)})
    [issue] = api.validate(scn)
    assert issue.path == "controller.file" and "typo" in issue.message


def test_warnings_are_logged(tmp_path, caplog):
    path = write(tmp_path / "level.cpp", extra="; int unused = 1")
    with caplog.at_level(logging.WARNING):
        load_controller_file(path)
    assert "unused" in caplog.text


def test_other_problems(tmp_path, monkeypatch):
    bad_default = write(tmp_path / "bad.cpp", value=7)
    with pytest.raises(ControllerFileError, match="outside its own range"):
        load_controller_file(bad_default)

    taken = write(tmp_path / "taken.cpp")
    taken.write_text(taken.read_text().replace('"level", "test"', '"bang_bang", "test"'))
    with pytest.raises(ControllerFileError, match="already registered"):
        load_controller_file(taken)

    fresh = write(tmp_path / "fresh.cpp")
    with monkeypatch.context() as m:
        m.setattr(shutil, "which", lambda name: None)
        with pytest.raises(ControllerFileError, match="no C\\+\\+ compiler"):
            load_controller_file(fresh)
    monkeypatch.setattr(cpp_engine, "problem", lambda: "it isn't installed")
    with pytest.raises(ControllerFileError, match="needs the C\\+\\+ engine, but it isn't"):
        load_controller_file(fresh)


def test_bad_duty_names_the_controller(tmp_path):
    path = write(tmp_path / "level.cpp", extra=" / 0.0")
    scn = MY_PI.with_value("controller", {"name": "level", "file": str(path)})
    for name in ("python", "cpp"):
        with pytest.raises(ValueError, match="(?i)level returned inf at t = 0.75 s"):
            api.simulate(scn.with_value("sim.engine", name))


def test_session_reloads_an_edited_cpp_file(tmp_path):
    path = write(tmp_path / "level.cpp")
    s = api.Session(MY_PI.with_value("sim.t_end_s", 600))
    s.choose_controller("level", file=path)
    assert s.run()["duty"][-1] == 0.25 and s.is_current
    write(path, value=0.5)
    assert not s.is_current
    s.reload_controller()
    assert s.run()["duty"][-1] == 0.5 and "0.5" in s.result.meta["controller_source"]


OUT_OF_BOUNDS = """
#include <bathsim/controller.hpp>
class Bad {
public:
    explicit Bad(const double*) {}
    void reset(double) { n = 0; }
    double update(const bathsim::Context& ctx) { history[n++] = ctx.measured; return 0; }
private:
    double history[3];
    int n = 0;
};
BATHSIM_CONTROLLER(Bad, "bad", "Writes past the end of its array")
"""


def test_checked_mode_stops_at_the_bad_line(tmp_path):
    path = tmp_path / "bad.cpp"
    path.write_text(OUT_OF_BOUNDS)
    code = f"""
from bathsim import api
from bathsim.controllers.loader import load_controller_file
bad = load_controller_file({str(path)!r})["bad"]()
api.run_closed_loop("empirical_fopdt", bad, 50, api.InitialConditions.rest(20), 60)
"""
    env = os.environ | {"BATHSIM_CHECKED": "1"}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    assert done.returncode != 0
    assert "bad.cpp:7:" in done.stderr and "index 3 out of bounds" in done.stderr


def test_checked_mode_changes_no_results(monkeypatch):
    path = MY_PI_CPP.controller_path()
    a, normal = api.simulate(MY_PI_CPP), load_controller_file(path)["my_pi"]
    monkeypatch.setenv("BATHSIM_CHECKED", "1")
    b, checked = api.simulate(MY_PI_CPP), load_controller_file(path)["my_pi"]
    assert checked is not normal  # it was compiled again
    np.testing.assert_array_equal(a["T_probe"], b["T_probe"])
