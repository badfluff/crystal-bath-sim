"""Opening a file in the user's own editor."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QDesktopServices

#: How to call an editor: ``{file}`` and ``{line}`` are filled in.
VS_CODE = ("--goto", "{file}:{line}")
WINDOWS = sys.platform == "win32"


def command_for(template: str, path: Path, line: int = 1) -> list[str] | None:
    """The command that opens a file at a line, or None if there is no such editor.

    ``template`` is what the user entered, such as ``notepad++ -n{line} {file}``. Empty means
    VS Code. Without ``{file}`` in it, the file goes at the end.
    """
    if not template.strip():
        program = _vs_code()
        parts = [program or "", *VS_CODE]
    else:
        parts = [p.strip('"') for p in shlex.split(template, posix=not WINDOWS)]
        program = shutil.which(parts[0])
        if not any("{file}" in p for p in parts):
            parts.append("{file}")
    if program is None:
        return None
    filled = [p.replace("{file}", str(path)).replace("{line}", str(line)) for p in parts[1:]]
    return [program, *filled]


def _vs_code() -> str | None:
    found = shutil.which("code")
    if found is None and WINDOWS:  # installed, but not on the PATH
        usual = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Microsoft VS Code/bin/code.cmd"
        found = str(usual) if usual.is_file() else None
    return found


def open_file(prefs: QSettings, path: Path, line: int = 1) -> str | None:
    """Open a file. Returns None if that worked, or what went wrong."""
    template = str(prefs.value("editor", "") or "")
    try:
        command = command_for(template, path, line)
    except ValueError as exc:  # quotes that don't match
        return f"The editor command can't be read: {exc}"
    if command is None and template.strip():
        return f"There is no program {template.split()[0]!r}. Change it under Edit, Editor"
    if command is None:  # no VS Code: whatever the system uses for these files
        if QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            return None
        return "No editor was found. Set one under Edit, Editor"
    quiet = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
    try:
        subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, **quiet,
        )  # fmt: skip
    except OSError as exc:
        return f"{command[0]} doesn't start: {exc.strerror or exc}"
    return None
