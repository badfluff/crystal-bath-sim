"""What is wrong with the scenario, line by line. No Qt in here."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from bathsim import api

#: ``mine.cpp:27:16: error: ...`` from g++, and ``mine.cpp(27): error C2065: ...`` from Microsoft.
_PLACE = re.compile(
    r"^(?P<file>.+?)(?::(?P<line>\d+)(?::\d+)?|\((?P<line2>\d+)(?:,\d+)?\))\s*:\s*"
    r"(?:fatal )?(?:runtime )?error(?: [A-Z]+\d+)?\s*:\s*(?P<text>.*)$"
)


@dataclass(frozen=True)
class Message:
    text: str
    #: Where it is, as shown: a file and line, or a setting.
    where: str = ""
    file: Path | None = None
    line: int = 1


def messages_of(
    issues: Iterable[api.Issue], controller: Path | None, failure: str | None = None
) -> list[Message]:
    """Everything to show. ``failure`` is why the last run stopped, if it did."""
    out = []
    for issue in issues:
        if issue.path == "controller.file" and controller is not None:
            out += _compiler_messages(issue.message, controller)
        elif issue.severity == "error":
            out.append(Message(issue.message, issue.path))
    for issue in issues:
        if issue.severity != "error":
            out.append(Message(issue.message, f"{issue.path} (warning)"))
    if failure and not out:
        out.append(Message(failure, "The run stopped"))
    return out


def _compiler_messages(text: str, controller: Path) -> list[Message]:
    out = []
    for line in text.splitlines():
        found = _PLACE.match(line.strip())
        if found:
            name = found["file"]
            number = int(found["line"] or found["line2"])
            where = f"{Path(name).name}, line {number}"
            out.append(Message(found["text"], where, controller.parent / name, number))
        elif line.strip().startswith("..."):
            out.append(Message(line.strip()))
    # Not from the compiler: a missing file or compiler, for example.
    return out or [Message(text, controller.name, controller)]
