"""Compiled controllers: loading a library and calling it from Python."""

import subprocess
from pathlib import Path

import pytest

engine = pytest.importorskip("bathsim_engine", reason="needs `uv sync --extra cpp`")

SOURCES = Path(__file__).resolve().parents[1] / "cpp" / "tests"
FLAGS = ["-std=c++17", "-Wall", "-Wextra", "-Werror", f"-I{engine.INCLUDE_DIR}"]


def build(source: Path, folder: Path):
    out = folder / f"{source.stem}.so"
    subprocess.run(["g++", *FLAGS, "-O1", "-shared", "-fPIC", source, "-o", out], check=True)
    return engine.ControllerLibrary(str(out))


@pytest.fixture(scope="module")
def everything(tmp_path_factory):
    return build(SOURCES / "everything.cpp", tmp_path_factory.mktemp("lib"))


def update(c, **changes):
    ctx = {
        "t": 5.0,
        "dt": 2.0,
        "setpoint": 50.0,
        "measured": 49.75,
        "readings": [(3.0, 3.5, 49.5), (4.0, 4.5, 49.75)],
        "setpoint_rate": -0.5,
        "setpoint_at": lambda t: 100 + t,
    }
    return c.update(**ctx | changes)


def test_library_describes_itself(everything):
    assert (everything.name, everything.doc) == ("everything", "Uses every part of the context")
    assert everything.telemetry_names == ["n_readings", "sum_T", "ahead"]
    gain, slow = everything.params
    assert gain == {
        "name": "gain", "default": 2, "min": 0, "max": 10,
        "unit": "1/°C", "doc": "Multiplies the error", "log": False,
    }  # fmt: skip
    assert slow["log"] is True


def test_every_part_of_the_context_arrives(everything):
    c = engine.CompiledController(everything, [2.0, 0.1])
    c.reset(0.5)
    assert update(c) == pytest.approx(0.5 + 2 * 0.25 + 0.1 * 2 - 0.5)
    assert c.telemetry() == pytest.approx([2, 99.25 + 100, 115])
    update(c, readings=[])
    assert c.telemetry()[:2] == [0, 0]


def test_controllers_from_one_library_are_independent(everything):
    a = engine.CompiledController(everything, [0.0, 0.1])
    b = engine.CompiledController(everything, [0.0, 0.1])
    a.reset(1.0)
    b.reset(2.0)
    assert update(b, dt=0.0, setpoint_rate=0.0) - update(a, dt=0.0, setpoint_rate=0.0) == 1.0


def test_an_error_in_setpoint_at_comes_back(everything):
    def broken(t):
        raise ZeroDivisionError("oops")

    with pytest.raises(ZeroDivisionError, match="oops"):
        update(engine.CompiledController(everything, [1.0, 0.1]), setpoint_at=broken)


def test_minimal_controller(tmp_path):
    lib = build(SOURCES / "minimal.cpp", tmp_path)
    assert lib.params == [] and lib.telemetry_names == []
    c = engine.CompiledController(lib, [])
    assert update(c) == 0.25 and c.telemetry() == []


def test_wrong_number_of_parameters(everything):
    with pytest.raises(ValueError, match="takes 2 parameters, got 1"):
        engine.CompiledController(everything, [1.0])


def test_bad_files(tmp_path):
    with pytest.raises(RuntimeError, match="can't load controller"):
        engine.ControllerLibrary(str(tmp_path / "missing.so"))
    source = tmp_path / "forgot.cpp"
    source.write_text("int x = 0;\n")
    with pytest.raises(RuntimeError, match="BATHSIM_CONTROLLER"):
        build(source, tmp_path)


@pytest.mark.parametrize("name", ["everything.cpp", "minimal.cpp"])
def test_compiles_the_way_the_board_would(name):
    flags = ["-DARDUINO=10800", "-fno-exceptions", "-fno-rtti", "-fsyntax-only"]
    subprocess.run(["g++", *FLAGS, *flags, SOURCES / name], check=True)
