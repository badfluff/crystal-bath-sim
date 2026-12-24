"""Parameter sets: named TOML files of numbers for one model or controller.

A *model* is code (equations); a *parameter set* is data. Calibrating a model against new
measurements produces a new parameter-set file, never a code change. File layout::

    # <model>__<set>.toml
    [meta]
    model = "empirical_sopdt"
    set = "session5_2026-12-21"
    source = "fit session_5, see docs/models/model-B-rough-constants.md"
    created = 2026-12-21

    [params]
    K_K_per_W = 1.278
    tau1_s = 167.3

A controller's file is the same, with ``controller = "..."`` in place of ``model = "..."``.

Missing parameters take the dataclass defaults; unknown ones are an error.

Search locations, in order: the built-in sets shipped inside the package
(``bathsim/models/paramsets/`` and ``bathsim/controllers/paramsets/``), then
``configs/models/`` and ``configs/controllers/`` under the current directory.
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import tomli_w

from bathsim.core.issues import Issue, ValidationError
from bathsim.core.params import ParamsBase
from bathsim.core.registry import CONTROLLERS, MODELS

_PACKAGE = Path(__file__).resolve().parent.parent
#: Directories of parameter sets shipped with the package, for models and for controllers.
BUILTIN_DIR = _PACKAGE / "models" / "paramsets"
BUILTIN_CONTROLLER_DIR = _PACKAGE / "controllers" / "paramsets"

Kind = Literal["model", "controller"]

SEPARATOR = "__"


@dataclass(frozen=True)
class ParamSet:
    """A model or controller name, a set name, the values and provenance metadata."""

    #: Name of the model, or of the controller if ``kind`` is ``"controller"``.
    model: str
    name: str
    params: ParamsBase
    meta: Mapping[str, Any] = field(default_factory=dict)
    #: Parameter names whose values came from the file (the rest are dataclass defaults).
    from_file: frozenset[str] = frozenset()
    path: Path | None = None
    kind: Kind = "model"

    @property
    def label(self) -> str:
        """``"<model>__<set>"``, the file stem."""
        return f"{self.model}{SEPARATOR}{self.name}"


def default_search_dirs() -> list[Path]:
    """Built-in directories first, then ``./configs/models`` and ``./configs/controllers``."""
    configs = Path.cwd() / "configs"
    return [BUILTIN_DIR, BUILTIN_CONTROLLER_DIR, configs / "models", configs / "controllers"]


def _registry_for(kind: Kind):
    import bathsim.controllers  # noqa: F401  (registers the built-in controllers)
    import bathsim.models  # noqa: F401  (registers the built-in models)

    return CONTROLLERS if kind == "controller" else MODELS


def load_param_set(path: str | Path, params_cls: type[ParamsBase] | None = None) -> ParamSet:
    """Read a parameter-set TOML file.

    Args:
        path: File to read.
        params_cls: Params class to build. Defaults to the ``Params`` of the registered model
            or controller named in ``[meta]``.

    Raises:
        ValidationError: Missing ``[meta]`` fields, file name not matching ``<model>__<set>``,
            unknown parameter names or invalid values.
    """
    path = Path(path)
    with path.open("rb") as fh:
        doc = tomllib.load(fh)
    meta = dict(doc.get("meta", {}))
    values = dict(doc.get("params", {}))
    extra = set(doc) - {"meta", "params"}
    issues: list[Issue] = [Issue("error", k, "unknown top-level table") for k in sorted(extra)]
    kind: Kind = "controller" if "controller" in meta else "model"
    if "controller" in meta and "model" in meta:
        issues.append(Issue("error", "meta", "give either model or controller, not both"))
    for key in (kind, "set"):
        if not isinstance(meta.get(key), str) or not meta.get(key):
            issues.append(Issue("error", f"meta.{key}", "required string is missing"))
    if issues:
        raise ValidationError(issues, str(path))
    model, name = meta[kind], meta["set"]
    expected = f"{model}{SEPARATOR}{name}"
    if path.stem != expected:
        raise ValidationError(
            [Issue("error", "meta", f"file name {path.name!r} should be {expected + '.toml'!r}")],
            str(path),
        )
    cls = params_cls or _registry_for(kind).get(model).Params
    try:
        params = cls.from_dict(values)
    except ValidationError as exc:
        raise ValidationError(exc.issues, str(path)) from None
    return ParamSet(model, name, params, meta, frozenset(values), path, kind)


def save_param_set(ps: ParamSet, path: str | Path | None = None, *, directory: Path | None = None):
    """Write a parameter set as TOML and return the path written.

    Give either ``path`` or ``directory`` (the file name is then ``<model>__<set>.toml``).
    Every parameter is written, including those equal to their defaults, so the file is
    a complete record.
    """
    if path is None:
        if directory is None:
            raise ValueError("give path or directory")
        path = Path(directory) / f"{ps.label}.toml"
    path = Path(path)
    meta = {k: v for k, v in ps.meta.items() if k not in (ps.kind, "set")}
    doc = {"meta": {ps.kind: ps.model, "set": ps.name, **meta}, "params": ps.params.to_dict()}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        tomli_w.dump(doc, fh)
    return path


def list_param_sets(model: str, search_dirs: Iterable[Path] | None = None) -> list[Path]:
    """Paths of every parameter set for a model or controller, found in the search directories."""
    dirs = list(search_dirs) if search_dirs is not None else default_search_dirs()
    found: list[Path] = []
    for d in dirs:
        if d.is_dir():
            found.extend(sorted(d.glob(f"{model}{SEPARATOR}*.toml")))
    return found


def find_param_set(model: str, name: str, search_dirs: Iterable[Path] | None = None) -> ParamSet:
    """Load the set ``<model>__<name>`` from the first search directory that has it."""
    for p in list_param_sets(model, search_dirs):
        if p.stem == f"{model}{SEPARATOR}{name}":
            return load_param_set(p)
    raise FileNotFoundError(f"no parameter set {model}{SEPARATOR}{name}.toml in search path")


def default_param_set(
    model: str, search_dirs: Iterable[Path] | None = None, *, kind: Kind = "model"
) -> ParamSet:
    """The default parameter set of a model, or of a controller with ``kind="controller"``.

    Uses the registry metadata ``default_param_set`` if there is one, otherwise the
    ``Params`` dataclass defaults (set name ``"defaults"``).
    """
    entry = _registry_for(kind).entry(model)
    name = entry.meta.get("default_param_set")
    if name:
        return find_param_set(model, name, search_dirs)
    params = entry.obj.Params()
    return ParamSet(
        model, "defaults", params.checked(), {"source": "dataclass defaults"}, kind=kind
    )
