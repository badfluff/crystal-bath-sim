"""Compiling controller files."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from bathsim import engine

_log = logging.getLogger(__name__)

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


def flags() -> tuple[str, ...]:
    """The compiler options in effect."""
    return FLAGS + (CHECKED_FLAGS if os.environ.get("BATHSIM_CHECKED") == "1" else ())


def compile_file(path: Path) -> Path:
    """The compiled library for a ``.cpp`` file.

    Libraries are kept in a cache folder under a name that depends on the source, the files it
    includes, the compiler and its options. So every version of a file has its own library.
    """
    compiler = _compiler()
    header = engine.INCLUDE_DIR / "bathsim" / "controller.hpp"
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
            f"-I{engine.INCLUDE_DIR}",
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
