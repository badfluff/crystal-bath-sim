"""Your own controller files: compiling, loading, reloading, and mistakes."""

import logging
import os
import subprocess
import sys

import numpy as np
import pytest
from helpers import ROOT, needs_gcc, write_level

from bathsim import api, engine
from bathsim.controllers import compiled
from bathsim.controllers.loader import ControllerFileError, load_controller_file

MY_PI = api.load_scenario(ROOT / "configs" / "scenarios" / "my_pi.toml")


@pytest.fixture(autouse=True)
def own_cache(tmp_path, monkeypatch):
    """A cache folder of its own for each test."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "my cache"))


def duty(cls, **params):
    ctx = api.ControlContext(t=0, dt=2, setpoint=50, measured=49)
    return cls(**params).update(ctx)


@needs_gcc
@pytest.mark.parametrize(
    "source",
    sorted(
        [*(ROOT / "engine" / "controllers").glob("*.cpp"), *(ROOT / "controllers").glob("*.cpp")]
    ),
    ids=lambda p: p.stem,
)
def test_compiles_the_way_the_board_would(source):
    flags = ["-DARDUINO=10800", "-fno-exceptions", "-fno-rtti", "-fsyntax-only"]
    strict = ["-std=c++17", "-Wall", "-Wextra", "-Werror", f"-I{engine.INCLUDE_DIR}"]
    subprocess.run(["g++", *strict, *flags, source], check=True)


def test_parameters_show_up_as_settings():
    settings = {s.path: s for s in api.describe(MY_PI)}
    Kp = settings["controller.params.Kp"]
    assert (Kp.min, Kp.max, Kp.unit) == (0, 1, "1/°C")
    [issue] = api.validate(MY_PI.with_value("controller.params.Kp", 5))
    assert issue.path == "controller.params.Kp"


def test_an_edited_file_replaces_the_old_version(tmp_path):
    path = write_level(tmp_path / "level.cpp")
    old = load_controller_file(path)
    assert load_controller_file(path) is old
    write_level(path, param="strength", value=0.5, extra=" / 2 + 0.5")
    new = load_controller_file(path)
    assert new.Params().to_dict() == {"strength": 0.5} and duty(new) == 0.75
    assert old.Params().to_dict() == {"level": 0.25} and duty(old) == 0.25


def test_an_edited_include_is_noticed(tmp_path):
    (tmp_path / "gain.hpp").write_text("constexpr double kGain = 2;\n")
    path = write_level(tmp_path / "level.cpp", extra=" * kGain")
    path.write_text('#include "gain.hpp"\n' + path.read_text())
    assert duty(load_controller_file(path)) == 0.5
    (tmp_path / "gain.hpp").write_text("constexpr double kGain = 3;\n")
    assert duty(load_controller_file(path)) == 0.75


def test_an_unchanged_file_is_compiled_only_once(tmp_path):
    path = write_level(tmp_path / "level.cpp")
    first = compiled.compile_file(path)
    made = first.stat().st_mtime_ns
    assert compiled.compile_file(path) == first
    assert first.stat().st_mtime_ns == made


def test_mistakes_are_reported_with_the_line(tmp_path):
    path = write_level(tmp_path / "level.cpp", extra=" + typo")
    with pytest.raises(ControllerFileError, match=r"(?s)doesn't compile.*level\.cpp[:(]8\b.*typo"):
        load_controller_file(path)
    scn = MY_PI.with_value("controller", {"name": "level", "file": str(path)})
    [issue] = api.validate(scn)
    assert issue.path == "controller.file" and "typo" in issue.message


def test_warnings_are_logged(tmp_path, caplog):
    path = write_level(tmp_path / "level.cpp", extra="; int unused = 1")
    with caplog.at_level(logging.WARNING):
        load_controller_file(path)
    assert "unused" in caplog.text


def test_other_problems(tmp_path, monkeypatch):
    bad_default = write_level(tmp_path / "bad.cpp", value=7)
    with pytest.raises(ControllerFileError, match="outside its own range"):
        load_controller_file(bad_default)

    taken = write_level(tmp_path / "taken.cpp")
    taken.write_text(taken.read_text().replace('"level", "test"', '"bang_bang", "test"'))
    with pytest.raises(ControllerFileError, match="built-in controller"):
        load_controller_file(taken)

    fresh = write_level(tmp_path / "fresh.cpp")
    with monkeypatch.context() as m:
        for name in ("PATH", "ProgramFiles(x86)"):  # where it is looked for
            m.setenv(name, str(tmp_path))
        m.delenv("CXX", raising=False)
        with pytest.raises(ControllerFileError, match="no C\\+\\+ compiler"):
            load_controller_file(fresh)
    with pytest.raises(ControllerFileError, match="written in C\\+\\+"):
        load_controller_file(tmp_path / "old.py")


def test_session_reloads_an_edited_cpp_file(tmp_path):
    path = write_level(tmp_path / "level.cpp")
    s = api.Session(MY_PI.with_value("sim.t_end_s", 600))
    s.choose_controller("level", file=path)
    assert s.run()["duty"][-1] == 0.25 and s.is_current
    write_level(path, value=0.5)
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


@needs_gcc
def test_checked_mode_stops_at_the_bad_line(tmp_path):
    path = tmp_path / "bad.cpp"
    path.write_text(OUT_OF_BOUNDS)
    code = f"""
from bathsim import api
from bathsim.controllers.loader import load_controller_file
bad = load_controller_file({str(path)!r})()
api.run_closed_loop("empirical_fopdt", bad, 50, api.InitialConditions.rest(20), 60)
"""
    env = os.environ | {"BATHSIM_CHECKED": "1"}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    assert done.returncode != 0
    assert "bad.cpp:7:" in done.stderr and "index 3 out of bounds" in done.stderr


@needs_gcc
def test_checked_mode_changes_no_results(monkeypatch):
    path = MY_PI.controller_path()
    a, normal = api.simulate(MY_PI), load_controller_file(path)
    monkeypatch.setenv("BATHSIM_CHECKED", "1")
    b, checked = api.simulate(MY_PI), load_controller_file(path)
    assert checked is not normal  # it was compiled again
    np.testing.assert_array_equal(a["T_probe"], b["T_probe"])


@pytest.mark.skipif(sys.platform != "win32", reason="Linux has the checks")
def test_checked_mode_is_refused_on_windows(tmp_path, monkeypatch):
    monkeypatch.setenv("BATHSIM_CHECKED", "1")
    with pytest.raises(ControllerFileError, match="WSL"):
        load_controller_file(write_level(tmp_path / "level.cpp"))
