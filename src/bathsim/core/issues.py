"""Validation issues reported by ``validate()`` functions across the package."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

Severity = Literal["error", "warning"]


@dataclass(frozen=True)
class Issue:
    """One problem found while validating something.

    Attributes:
        severity: ``"error"`` means the object must not be used; ``"warning"`` is advisory.
        path: Dotted path of the offending value (for example ``"tau1_s"``), or ``""``.
        message: Human-readable explanation.
    """

    severity: Severity
    path: str
    message: str

    def __str__(self) -> str:
        where = f"{self.path}: " if self.path else ""
        return f"[{self.severity}] {where}{self.message}"


class ValidationError(ValueError):
    """Raised when an operation needs a valid object and validation found errors."""

    def __init__(self, issues: list[Issue], context: str = "") -> None:
        self.issues = list(issues)
        head = f"{context}: " if context else ""
        body = "; ".join(str(i) for i in self.issues)
        super().__init__(f"{head}{body}")


def errors(issues: list[Issue]) -> list[Issue]:
    """Return only the issues with severity ``"error"``."""
    return [i for i in issues if i.severity == "error"]


def prefixed(issues: list[Issue], path: str) -> list[Issue]:
    """The same issues, with ``path`` in front of each one's path."""
    if not path:
        return list(issues)
    return [replace(i, path=f"{path}.{i.path}" if i.path else path) for i in issues]
