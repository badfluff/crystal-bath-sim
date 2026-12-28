"""Compiling controller files, with g++ on Linux and Microsoft's compiler on Windows."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from bathsim import engine
from bathsim.controllers import msvc

_log = logging.getLogger(__name__)

WINDOWS = sys.platform == "win32"

#: Options for g++. The last two keep versions of an edited file apart: without them, Linux lets
#: a newly loaded library share data with an older one that has a class of the same name.
FLAGS = (
    "-std=c++17", "-O2", "-ffp-contract=off", "-Wall", "-Wextra", "-shared", "-fPIC",
    "-fvisibility=hidden", "-fno-gnu-unique",
)  # fmt: skip


#: Added when the environment variable ``BATHSIM_CHECKED`` is ``1``: stop with a message at the
#: first bad array index, division by zero of whole numbers, and similar mistakes. Only with g++.
CHECKED_FLAGS = (
    "-g", "-D_GLIBCXX_ASSERTIONS", "-fsanitize=undefined", "-fsanitize=bounds-strict",
    "-fno-sanitize-recover=all",
)  # fmt: skip


class CompileError(ValueError):
    """The C++ file has mistakes, or there is nothing to compile it with."""


class NoCompilerError(CompileError):
    """There is nothing to compile it with. That can change without the file changing."""


def flags() -> tuple[str, ...]:
    """The compiler options in effect."""
    checked = os.environ.get("BATHSIM_CHECKED") == "1"
    if WINDOWS:
        if checked:
            raise CompileError(
                "BATHSIM_CHECKED=1 doesn't work on Windows, because Microsoft's compiler has no "
                "such checks. Run it in WSL, or unset BATHSIM_CHECKED"
            )
        return msvc.FLAGS
    return FLAGS + (CHECKED_FLAGS if checked else ())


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
    out = folder / f"{path.stem}-{key.hexdigest()[:16]}{engine.LIBRARY_SUFFIX}"
    if out.exists():
        return out
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        fresh = Path(tmp) / out.name
        if WINDOWS:
            command = msvc.command(compiler, path, engine.INCLUDE_DIR, fresh)
            env = msvc.environment(compiler)
        else:
            command = [compiler, *flags(), f"-I{engine.INCLUDE_DIR}", str(path), "-o", str(fresh)]
            env = None
        done = subprocess.run(command, capture_output=True, text=True, errors="replace", env=env)
        messages = _messages(done).replace(str(path), path.name)
        if done.returncode != 0:
            raise CompileError(f"{path.name} doesn't compile:\n{_errors_only(messages)}")
        if messages:
            _log.warning("%s compiled with warnings:\n%s", path.name, messages)
        try:
            fresh.replace(out)  # in one step, so that no one sees half a file
        except PermissionError:  # Windows: another program made the same library and is using it
            if not out.exists():
                raise
    return out


def cache_dir() -> Path:
    """Where compiled controllers are kept. Deleting the folder is always safe."""
    local = os.environ.get("LOCALAPPDATA") if WINDOWS else None
    base = os.environ.get("XDG_CACHE_HOME") or local or Path.home() / ".cache"
    return Path(base) / "bathsim" / "controllers"


def source_text(path: Path) -> str:
    """The file and every file it includes, one after another."""
    return "\0".join(source_files(path).values())


def source_files(path: Path) -> dict[Path, str]:
    """The file and every file it includes with ``#include "..."``, with their text."""
    seen: dict[Path, str] = {}

    def add(file: Path) -> None:
        file = file.resolve()
        if file in seen or not file.is_file():
            return
        seen[file] = file.read_text(encoding="utf-8")
        for name in re.findall(r'^\s*#\s*include\s*"([^"]+)"', seen[file], re.MULTILINE):
            add(file.parent / name)

    add(path)
    return seen


def _compiler() -> str:
    if WINDOWS:
        cl = msvc.find()
        if cl is None:
            raise NoCompilerError(msvc.INSTALL_HINT)
        return str(cl)
    for name in (os.environ.get("CXX"), "g++"):
        found = shutil.which(name) if name else None
        if found:
            return found
    raise NoCompilerError("no C++ compiler found. Install one with: sudo apt install g++")


def _messages(done: subprocess.CompletedProcess[str]) -> str:
    """The compiler's errors and warnings."""
    if not WINDOWS:
        return done.stderr.strip()
    # Microsoft's compiler prints them between lines about the files it reads and writes.
    lines = (done.stdout + done.stderr).splitlines()
    wanted = [line.strip() for line in lines if re.search(r"\b(error|warning) [A-Z]+\d+", line)]
    return "\n".join(wanted) if wanted or done.returncode == 0 else "\n".join(lines)


def _errors_only(messages: str, most: int = 5) -> str:
    """The first few lines that say what is wrong and where."""
    lines = [line for line in messages.splitlines() if "error" in line]
    if not lines:
        return messages
    more = [f"... and {len(lines) - most} more"] if len(lines) > most else []
    return "\n".join([*lines[:most], *more])
