"""The compiled half of bathsim. Use it through ``bathsim``, not directly."""

from pathlib import Path

from bathsim_engine._engine import (
    CompiledController,
    ControllerLibrary,
    Model,
    OpenLoopInput,
    RunInput,
    catalog,
    check_sensor,
    first_reading_s,
    run_closed_loop,
    run_open_loop,
)

#: Raised whenever ``bathsim`` needs a newer engine. ``bathsim.engine`` expects the same number.
VERSION = 5

#: Folder to give a compiler as ``-I``, for ``#include <bathsim/controller.hpp>``.
INCLUDE_DIR = Path(__file__).parent / "include"
#: Folder with the compiled built-in controllers.
CONTROLLER_DIR = Path(__file__).parent / "controllers"

__all__ = [
    "CONTROLLER_DIR",
    "INCLUDE_DIR",
    "VERSION",
    "CompiledController",
    "ControllerLibrary",
    "Model",
    "OpenLoopInput",
    "RunInput",
    "catalog",
    "check_sensor",
    "first_reading_s",
    "run_closed_loop",
    "run_open_loop",
]
