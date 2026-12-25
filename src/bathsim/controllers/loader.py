"""Load controllers from your own ``.cpp`` files.

Loading compiles the file and later runs it, so only load files you trust.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from bathsim import engine
from bathsim.controllers import compiled
from bathsim.core.controller import Controller, controller_class
from bathsim.core.registry import CONTROLLERS


@dataclass(frozen=True)
class _Loaded:
    """A file as it was when it was loaded."""

    text: str
    #: Changes whenever the file has to be compiled again.
    stamp: object
    controller: type[Controller]


_loaded: dict[Path, _Loaded] = {}


class ControllerFileError(ValueError):
    """The file is missing, doesn't compile, or has no controller."""


def load_controller_file(path: str | Path) -> type[Controller]:
    """Compile ``path`` and return its controller class, which is also put in the registry.

    An unchanged file is not compiled again. An edited one is, and its new version replaces the
    old. Two files may use the same controller name: each call returns that file's own class, and
    the registry keeps the most recently loaded one. Built-in names can't be reused.
    """
    path = Path(path).resolve()
    if path.suffix != ".cpp":
        raise ControllerFileError(f"{path.name}: controllers are written in C++, in a .cpp file")
    try:
        text = path.read_text(encoding="utf-8")
        # The result also depends on what the file includes and how it is compiled.
        stamp = (compiled.source_text(path), compiled.flags())
    except OSError as exc:
        raise ControllerFileError(f"can't read {path}: {exc.strerror or exc}") from None
    except compiled.CompileError as exc:
        raise ControllerFileError(str(exc)) from None
    if path not in _loaded or _loaded[path].stamp != stamp:
        _loaded[path] = _Loaded(text, stamp, _load(path))
    cls = _loaded[path].controller
    if cls.name in CONTROLLERS:
        CONTROLLERS.unregister(cls.name)
    CONTROLLERS.register(cls.name, cls, description=cls.library.doc)
    return cls


def loaded_source(path: str | Path) -> str:
    """The text of the version that :func:`load_controller_file` loaded last."""
    return _loaded[Path(path).resolve()].text


def _load(path: Path) -> type[Controller]:
    try:
        cls = controller_class(engine.ControllerLibrary(str(compiled.compile_file(path))))
    except compiled.CompileError as exc:
        raise ControllerFileError(str(exc)) from None
    except (RuntimeError, ValueError) as exc:
        raise ControllerFileError(f"{path.name}: {exc}") from None
    from_files = {loaded.controller for loaded in _loaded.values()}
    if cls.name in CONTROLLERS and CONTROLLERS.get(cls.name) not in from_files:
        raise ControllerFileError(f"{path.name}: {cls.name!r} is the name of a built-in controller")
    return cls
