"""The simulator's window, in PySide6. Start it with ``bathsim gui``; see ``docs/gui.md``.

It uses :mod:`bathsim.api` and nothing else from the package.
"""

from __future__ import annotations

from pathlib import Path


def main(scenario: Path | None = None) -> int:
    """Open the window and stay until it is closed."""
    from bathsim.gui.app import run

    return run(scenario)
