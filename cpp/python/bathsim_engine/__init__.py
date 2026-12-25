"""The compiled half of bathsim. ``bathsim`` uses it by itself when it is installed."""

from pathlib import Path

from bathsim_engine._engine import CompiledController, ControllerLibrary

#: Folder to give a compiler as ``-I``, for ``#include <bathsim/controller.hpp>``.
INCLUDE_DIR = Path(__file__).parent / "include"

__all__ = ["INCLUDE_DIR", "CompiledController", "ControllerLibrary"]
