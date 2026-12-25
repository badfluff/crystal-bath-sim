"""Finding and calling Microsoft's C++ compiler, for controller files on Windows."""

from __future__ import annotations

import functools
import os
import subprocess
from pathlib import Path

#: Compiler options. ``/fp:precise`` never merges a multiplication and an addition into one step.
#: C4100 is about arguments that aren't used, which is normal for a controller.
FLAGS = (
    "/nologo", "/std:c++17", "/O2", "/fp:precise", "/W4", "/wd4100", "/EHsc", "/MD", "/utf-8",
)  # fmt: skip

INSTALL_HINT = (
    "no C++ compiler found. Install Visual Studio Build Tools, with the workload "
    '"Desktop development with C++"'
)


def find() -> Path | None:
    """``cl.exe`` of the newest Visual Studio or Build Tools, or None."""
    programs = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    vswhere = programs / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.is_file():
        return None
    command = [
        str(vswhere), "-latest", "-products", "*", "-utf8", "-property", "installationPath",
        "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
    ]  # fmt: skip
    found = subprocess.run(command, capture_output=True, encoding="utf-8").stdout.strip()
    if not found:
        return None
    vc = Path(found) / "VC"
    try:
        version = vc / "Auxiliary" / "Build" / "Microsoft.VCToolsVersion.default.txt"
        tools = vc / "Tools" / "MSVC" / version.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    cl = tools / "bin" / "Hostx64" / "x64" / "cl.exe"
    return cl if cl.is_file() else None


def command(cl: str, source: Path, include: Path, out: Path) -> list[str]:
    """What to run to turn ``source`` into the library ``out``."""
    return [
        cl, *FLAGS, "/LD", f"/I{include}", str(source),
        f"/Fo{out.with_suffix('.obj')}", f"/Fe{out}",
    ]  # fmt: skip


@functools.cache
def environment(cl: str) -> dict[str, str]:
    """The environment variables that ``cl.exe`` needs to find its headers and libraries.

    Microsoft's own script sets them. It takes a few seconds, so it runs once per program.
    """
    script = Path(cl).parents[6] / "Auxiliary" / "Build" / "vcvars64.bat"
    done = subprocess.run(
        f'"{script}" >nul && set', shell=True, capture_output=True, encoding="oem"
    )
    if done.returncode != 0:
        raise RuntimeError(f"{script} failed: {done.stderr.strip()}")
    env = dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)
    return env | {"VSLANG": "1033"}  # messages in English
