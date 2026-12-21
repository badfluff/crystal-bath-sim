import subprocess
import sys

import bathsim
from bathsim.__main__ import main


def test_version():
    assert bathsim.__version__


def test_cli_runs():
    assert main([]) == 0


def test_module_help():
    out = subprocess.run(
        [sys.executable, "-m", "bathsim", "--help"], capture_output=True, text=True, check=True
    )
    assert "bathsim" in out.stdout


def test_subpackages_import():
    import importlib

    for name in [
        "core",
        "models",
        "solvers",
        "actuators",
        "sensors",
        "profiles",
        "controllers",
        "data",
        "sysid",
        "gui",
        "api",
    ]:
        importlib.import_module(f"bathsim.{name}")
