"""Parameter metadata and the base class for model parameter dataclasses.

Every model has a ``Params`` class: a frozen dataclass that subclasses :class:`ParamsBase`.
Numeric fields are declared with :func:`param` and string choices with :func:`option`.
The metadata (unit, slider range, docs, provenance) travels with the field, so the GUI and the
config loader can be generated from the class with no extra code::

    @dataclass(frozen=True)
    class MyParams(ParamsBase):
        C_water_J_per_K: float = param(4400, unit="J/K", min=500, max=20000,
                                       doc="Heat capacity of the water")
        radiation: str = option("lumped", choices=("lumped", "explicit"),
                                doc="How radiation is modeled")

        @property
        def tau_s(self) -> float:          # derived values are properties, not fields
            ...

Conventions (see docs/models/model-implementation-guide.md, section 1):

* SI units, except temperatures in degrees C. Every numeric name ends with its unit
  (``_W``, ``_s``, ``_J_per_K``, ...); dimensionless names have no suffix.
* ``validate()`` flags values outside [min, max], non-finite values, any resistance
  (``R_``), capacity (``C_``) or time constant (``tau``) that is not positive, and a
  dead time ``theta_s`` above 600 s.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Self

from bathsim.core.issues import Issue, ValidationError, errors, prefixed

_META_KEY = "bathsim"

#: Largest dead time accepted by validate(), in seconds.
MAX_THETA_S = 600.0


@dataclass(frozen=True)
class ParamMeta:
    """Metadata for a numeric parameter."""

    unit: str
    min: float
    max: float
    doc: str
    log: bool = False
    source: str = ""


@dataclass(frozen=True)
class OptionMeta:
    """Metadata for a string option chosen from a fixed set."""

    choices: tuple[str, ...]
    doc: str


def param(
    default: float,
    *,
    unit: str,
    min: float,  # noqa: A002 - mirrors the GUI vocabulary
    max: float,  # noqa: A002
    doc: str,
    log: bool = False,
    source: str = "",
) -> Any:
    """Declare a numeric parameter field with its metadata.

    Args:
        default: Default value.
        unit: Unit string for display (for example ``"J/K"``).
        min: Lower bound (inclusive) used by validation and as the GUI slider limit.
        max: Upper bound (inclusive).
        doc: One-line description.
        log: Show on a logarithmic slider.
        source: Where the default comes from (free text).
    """
    if not min <= max:
        raise ValueError(f"param(): min ({min}) must be <= max ({max})")
    if log and min <= 0:
        raise ValueError("param(): log-scale parameters need min > 0")
    meta = ParamMeta(unit=unit, min=float(min), max=float(max), doc=doc, log=log, source=source)
    return field(default=float(default), metadata={_META_KEY: meta})


def option(default: str, *, choices: tuple[str, ...], doc: str) -> Any:
    """Declare a string option field (shown as a dropdown)."""
    choices = tuple(choices)
    if default not in choices:
        raise ValueError(f"option(): default {default!r} not in {choices}")
    return field(default=default, metadata={_META_KEY: OptionMeta(choices=choices, doc=doc)})


@dataclass(frozen=True)
class ParamInfo:
    """Description of one field, as returned by :meth:`ParamsBase.describe`."""

    name: str
    kind: Literal["param", "option"]
    value: Any
    meta: ParamMeta | OptionMeta


def _field_meta(f: dataclasses.Field) -> ParamMeta | OptionMeta:
    meta = f.metadata.get(_META_KEY)
    if meta is None:
        raise TypeError(
            f"field {f.name!r} has no bathsim metadata; declare it with param() or option()"
        )
    return meta


def _must_be_positive(name: str) -> bool:
    return name.startswith(("R_", "C_", "tau"))


@dataclass(frozen=True)
class ParamsBase:
    """Base class for model parameter dataclasses. Subclasses must also be frozen dataclasses.

    Construction does not validate, so a loader can build an object and then report all its
    problems at once. Use :meth:`replace` or :meth:`checked` when you need a valid object.
    """

    # ---- introspection -------------------------------------------------------------------
    @classmethod
    def field_names(cls) -> tuple[str, ...]:
        """Names of all declared fields, in declaration order."""
        return tuple(f.name for f in dataclasses.fields(cls))

    @classmethod
    def meta(cls, name: str) -> ParamMeta | OptionMeta:
        """Metadata of one field."""
        for f in dataclasses.fields(cls):
            if f.name == name:
                return _field_meta(f)
        raise KeyError(f"{cls.__name__} has no field {name!r}")

    def describe(self) -> list[ParamInfo]:
        """Every field with its current value and metadata."""
        out = []
        for f in dataclasses.fields(self):
            meta = _field_meta(f)
            kind: Literal["param", "option"] = "param" if isinstance(meta, ParamMeta) else "option"
            out.append(ParamInfo(name=f.name, kind=kind, value=getattr(self, f.name), meta=meta))
        return out

    # ---- validation ----------------------------------------------------------------------
    def validate(self) -> list[Issue]:
        """Check every field against its metadata and the naming rules. Returns issues."""
        issues: list[Issue] = []
        for info in self.describe():
            name, value, meta = info.name, info.value, info.meta
            if isinstance(meta, OptionMeta):
                if value not in meta.choices:
                    issues.append(
                        Issue("error", name, f"{value!r} is not one of {list(meta.choices)}")
                    )
                continue
            if isinstance(value, bool) or not isinstance(value, int | float):
                issues.append(Issue("error", name, f"must be a number, got {value!r}"))
                continue
            if not math.isfinite(value):
                issues.append(Issue("error", name, f"must be finite, got {value}"))
                continue
            if _must_be_positive(name) and value <= 0:
                issues.append(Issue("error", name, f"must be > 0, got {value}"))
            if name == "theta_s" and value > MAX_THETA_S:
                issues.append(Issue("error", name, f"must be <= {MAX_THETA_S:g} s, got {value}"))
            if not meta.min <= value <= meta.max:
                issues.append(
                    Issue(
                        "error",
                        name,
                        f"{value:g} {meta.unit} is outside [{meta.min:g}, {meta.max:g}]",
                    )
                )
        issues.extend(self.extra_validate())
        return issues

    def extra_validate(self) -> list[Issue]:
        """Override in a subclass for model-specific cross-field checks."""
        return []

    def checked(self) -> Self:
        """Return ``self`` if valid, otherwise raise :class:`ValidationError`."""
        errs = errors(self.validate())
        if errs:
            raise ValidationError(errs, type(self).__name__)
        return self

    def replace(self, *, validate: bool = True, **changes: Any) -> Self:
        """Return a copy with some fields changed (validated unless ``validate=False``)."""
        unknown = set(changes) - set(self.field_names())
        if unknown:
            raise ValidationError(
                [Issue("error", k, "unknown parameter") for k in sorted(unknown)],
                type(self).__name__,
            )
        new = dataclasses.replace(self, **_coerce(type(self), changes))
        return new.checked() if validate else new

    def with_changes(self, changes: Mapping[str, Any], path: str = "") -> tuple[Self, list[Issue]]:
        """A changed copy plus every problem with it, for callers that report instead of raise.

        Values that can't be used at all are left out of the copy. ``path`` is put in front of
        each issue's path.
        """
        found: list[Issue] = []
        new = self
        for name, value in changes.items():
            try:
                new = new.replace(validate=False, **{name: value})
            except ValidationError as exc:
                found.extend(exc.issues)
        return new, prefixed([*found, *new.validate()], path)

    def validate_at(self, path: str) -> list[Issue]:
        """:meth:`validate`, with ``path`` put in front of each issue's path."""
        return prefixed(self.validate(), path)

    # ---- (de)serialization ---------------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        """Plain dict of field values."""
        return {name: getattr(self, name) for name in self.field_names()}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *, validate: bool = True) -> Self:
        """Build from a mapping. Unknown keys are an error; missing keys take defaults."""
        unknown = set(data) - set(cls.field_names())
        if unknown:
            raise ValidationError(
                [Issue("error", k, "unknown parameter") for k in sorted(unknown)], cls.__name__
            )
        obj = cls(**_coerce(cls, dict(data)))
        return obj.checked() if validate else obj


def _coerce(cls: type[ParamsBase], values: Mapping[str, Any]) -> dict[str, Any]:
    """Convert ints to floats for numeric params; reject obviously wrong types early."""
    out: dict[str, Any] = {}
    for name, value in values.items():
        meta = cls.meta(name)
        if isinstance(meta, ParamMeta):
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValidationError(
                    [Issue("error", name, f"must be a number, got {value!r}")], cls.__name__
                )
            out[name] = float(value)
        else:
            if not isinstance(value, str):
                raise ValidationError(
                    [Issue("error", name, f"must be a string, got {value!r}")], cls.__name__
                )
            out[name] = value
    return out
