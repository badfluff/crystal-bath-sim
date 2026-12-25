"""Controllers written in C++: compiling their files and using them from Python.

A compiled controller becomes an ordinary :class:`~bathsim.core.controller.Controller` class, with
a ``Params`` class made from the list in the C++ file. The Python engine calls it like any other.
The C++ engine takes the library out of it (:func:`library_of`) and leaves Python out of the loop.
"""

from __future__ import annotations

import dataclasses
import hashlib
import logging
import os
import re
import shutil
import subprocess
import tempfile
from functools import cache
from pathlib import Path
from typing import Any, ClassVar

from bathsim.controllers.basic import BangBang, ConstantDuty
from bathsim.controllers.firmware_pid import FirmwarePID
from bathsim.core.controller import Controller
from bathsim.core.params import ParamsBase, param

_log = logging.getLogger(__name__)

#: Built-in Python controllers and the name of the same one in C++.
BUILTIN = {BangBang: "bang_bang", ConstantDuty: "constant_duty", FirmwarePID: "firmware_pid"}

#: Compiler options. The last two keep versions of an edited file apart: without them, Linux lets
#: a newly loaded library share data with an older one that has a class of the same name.
FLAGS = (
    "-std=c++17", "-O2", "-ffp-contract=off", "-Wall", "-Wextra", "-shared", "-fPIC",
    "-fvisibility=hidden", "-fno-gnu-unique",
)  # fmt: skip


#: Added when the environment variable ``BATHSIM_CHECKED`` is ``1``: stop with a message at the
#: first bad array index, division by zero of whole numbers, and similar mistakes.
CHECKED_FLAGS = (
    "-g", "-D_GLIBCXX_ASSERTIONS", "-fsanitize=undefined", "-fsanitize=bounds-strict",
    "-fno-sanitize-recover=all",
)  # fmt: skip


class CompileError(ValueError):
    """The C++ file has mistakes, or there is nothing to compile it with."""


class CompiledController(Controller):
    """A controller from a C++ library. :func:`controller_class` makes a subclass for each."""

    library: ClassVar[Any]

    def reset(self, initial_duty: float = 0.0) -> None:
        import bathsim_engine

        self._cpp = bathsim_engine.CompiledController(self.library, _values(self.p))
        self._cpp.reset(initial_duty)

    def update(self, ctx):
        return self._cpp.update(
            t=ctx.t,
            dt=ctx.dt,
            setpoint=ctx.setpoint,
            measured=ctx.measured,
            readings=[(r.t_sample, r.t_ready, r.T_C) for r in ctx.readings],
            setpoint_rate=ctx.setpoint_rate,
            setpoint_at=ctx.setpoint_at,
        )

    def telemetry(self):
        return dict(zip(self.library.telemetry_names, self._cpp.telemetry(), strict=True))


def controller_class(library: Any) -> type[CompiledController]:
    """The Python class for a loaded ``ControllerLibrary``."""
    fields = []
    for info in library.params:
        name, value = info.pop("name"), info.pop("default")
        if not info["min"] <= value <= info["max"]:
            raise ValueError(f"the default of {name} is outside its own range")
        fields.append((name, float, param(value, **info)))
    title = "".join(part.capitalize() for part in library.name.split("_"))
    params_cls = dataclasses.make_dataclass(
        f"{title}Params", fields, bases=(ParamsBase,), frozen=True
    )
    body = {"Params": params_cls, "library": library, "__doc__": library.doc}
    return type(title, (CompiledController,), body)


@cache
def builtin_class(name: str) -> type[CompiledController]:
    """The C++ version of a built-in controller."""
    import bathsim_engine

    path = Path(bathsim_engine.__file__).parent / "controllers" / f"{name}.so"
    return controller_class(bathsim_engine.ControllerLibrary(str(path)))


def library_of(controller: Controller) -> tuple[Any, list[float]] | None:
    """The library and parameter values to run ``controller`` in C++, or None if it is Python."""
    if type(controller) in BUILTIN:
        return builtin_class(BUILTIN[type(controller)]).library, _values(controller.p)
    if isinstance(controller, CompiledController):
        return controller.library, _values(controller.p)
    return None


def _values(p: ParamsBase) -> list[float]:
    return [float(v) for v in p.to_dict().values()]


# ---- compiling ---------------------------------------------------------------------------


def flags() -> tuple[str, ...]:
    """The compiler options in effect."""
    return FLAGS + (CHECKED_FLAGS if os.environ.get("BATHSIM_CHECKED") == "1" else ())


def load(path: Path) -> type[CompiledController]:
    """Compile a ``.cpp`` file, unless that was done before, and return its controller class."""
    from bathsim import cpp_engine

    reason = cpp_engine.problem()
    if reason is not None:
        raise CompileError(f"{path.name} needs the C++ engine, but {reason}")
    import bathsim_engine

    return controller_class(bathsim_engine.ControllerLibrary(str(compile_file(path))))


def compile_file(path: Path) -> Path:
    """The compiled library for a ``.cpp`` file.

    Libraries are kept in a cache folder under a name that depends on the source, the files it
    includes, the compiler and its options. So every version of a file has its own library.
    """
    import bathsim_engine

    compiler = _compiler()
    header = bathsim_engine.INCLUDE_DIR / "bathsim" / "controller.hpp"
    key = hashlib.sha256()
    stamp = f"{compiler} {Path(compiler).stat().st_mtime_ns} {flags()}"
    for text in (stamp, header.read_text(encoding="utf-8"), source_text(path)):
        key.update(text.encode())
    folder = cache_dir()
    out = folder / f"{path.stem}-{key.hexdigest()[:16]}.so"
    if out.exists():
        return out
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        fresh = Path(tmp) / out.name
        command = [
            compiler,
            *flags(),
            f"-I{bathsim_engine.INCLUDE_DIR}",
            str(path),
            "-o",
            str(fresh),
        ]
        done = subprocess.run(command, capture_output=True, text=True, errors="replace")
        messages = done.stderr.replace(str(path), path.name).strip()
        if done.returncode != 0:
            raise CompileError(f"{path.name} doesn't compile:\n{_errors_only(messages)}")
        if messages:
            _log.warning("%s compiled with warnings:\n%s", path.name, messages)
        fresh.replace(out)  # in one step, so that no one sees half a file
    return out


def cache_dir() -> Path:
    """Where compiled controllers are kept. Deleting the folder is always safe."""
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "bathsim" / "controllers"


def source_text(path: Path) -> str:
    """The file and every file it includes with ``#include "..."``, one after another."""
    seen: dict[Path, str] = {}

    def add(file: Path) -> None:
        file = file.resolve()
        if file in seen or not file.is_file():
            return
        seen[file] = file.read_text(encoding="utf-8")
        for name in re.findall(r'^\s*#\s*include\s*"([^"]+)"', seen[file], re.MULTILINE):
            add(file.parent / name)

    add(path)
    return "\0".join(seen.values())


def _compiler() -> str:
    for name in (os.environ.get("CXX"), "g++"):
        found = shutil.which(name) if name else None
        if found:
            return found
    raise CompileError("no C++ compiler found. Install one with: sudo apt install g++")


def _errors_only(messages: str, most: int = 5) -> str:
    """The first few lines that say what is wrong and where."""
    lines = [line for line in messages.splitlines() if "error" in line]
    if not lines:
        return messages
    more = [f"... and {len(lines) - most} more"] if len(lines) > most else []
    return "\n".join([*lines[:most], *more])
