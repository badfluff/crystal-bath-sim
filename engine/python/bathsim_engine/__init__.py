"""The compiled half of bathsim. Use it through ``bathsim``, not directly."""

import sys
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
VERSION = 7

#: Include folder to give a compiler, for ``#include <bathsim/controller.hpp>``.
INCLUDE_DIR = Path(__file__).parent / "include"
#: Folder with the compiled built-in controllers.
CONTROLLER_DIR = Path(__file__).parent / "controllers"
#: Folder with their ``.cpp`` files.
CONTROLLER_SOURCE_DIR = Path(__file__).parent / "controller_sources"
#: How the file name of a compiled controller ends.
LIBRARY_SUFFIX = ".dll" if sys.platform == "win32" else ".so"

__all__ = [
    "CONTROLLER_DIR",
    "CONTROLLER_SOURCE_DIR",
    "INCLUDE_DIR",
    "LIBRARY_SUFFIX",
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
