"""Load controllers from your own ``.cpp`` files.

Loading compiles the file and later runs it, so only load files you trust.
"""

from __future__ import annotations

import re
import threading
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
#: Files that didn't load: their stamp, and why. So that asking again costs nothing.
_failed: dict[Path, tuple[object, str]] = {}
#: One file at a time, since a front end may load in the background.
_lock = threading.RLock()


class ControllerFileError(ValueError):
    """The file is missing, doesn't compile, or has no controller."""


def load_controller_file(path: str | Path) -> type[Controller]:
    """Compile ``path`` and return its controller class, which is also put in the registry.

    An unchanged file is not compiled again. An edited one is, and its new version replaces the
    old. Two files may use the same controller name: each call returns that file's own class, and
    the registry keeps the most recently loaded one. Built-in names can't be reused.
    """
    with _lock:
        return _load_or_reuse(Path(path).resolve())


def _load_or_reuse(path: Path) -> type[Controller]:
    if path.suffix != ".cpp":
        raise ControllerFileError(f"{path.name}: controllers are written in C++, in a .cpp file")
    try:
        text = path.read_text(encoding="utf-8")
        # The result also depends on what the file includes and how it is compiled.
        stamp = (compiled.source_text(path), compiled.flags())
    except OSError as exc:
        raise ControllerFileError(f"can't read {path}: {exc.strerror or exc}") from None
    except UnicodeDecodeError:
        raise ControllerFileError(f"{path.name} isn't a text file in UTF-8") from None
    except compiled.CompileError as exc:
        raise ControllerFileError(str(exc)) from None
    if path not in _loaded or _loaded[path].stamp != stamp:
        if path in _failed and _failed[path][0] == stamp:
            raise ControllerFileError(_failed[path][1])
        try:
            _loaded[path] = _Loaded(text, stamp, _load(path))
        except ControllerFileError as exc:
            if not isinstance(exc.__cause__, compiled.NoCompilerError):
                _failed[path] = (stamp, str(exc))
            raise
        _failed.pop(path, None)
    cls = _loaded[path].controller
    CONTROLLERS.register(cls.name, cls, description=cls.library.doc, replace=True)
    return cls


def loaded_source(path: str | Path) -> str:
    """The text of the version that :func:`load_controller_file` loaded last."""
    return _loaded[Path(path).resolve()].text


def controller_files(path: str | Path) -> list[Path]:
    """A controller's file and the files it includes. When one changes, so does the controller."""
    try:
        return list(compiled.source_files(Path(path))) or [Path(path)]
    except (OSError, UnicodeDecodeError):
        return [Path(path)]


def copy_controller(name: str, path: str | Path) -> Path:
    """Write a built-in controller's source to ``path``, as a starting point for your own.

    The copy is named after its file, because a built-in name can't be used twice.
    """
    path = Path(path)
    new = re.sub(r"\W", "_", path.stem).lower()
    if new in CONTROLLERS and CONTROLLERS.entry(new).meta.get("builtin"):
        raise ValueError(f"{new!r} is the name of a built-in controller. Choose another file name")
    for source in sorted(engine.CONTROLLER_SOURCE_DIR.glob("*.cpp")):
        text = source.read_text(encoding="utf-8")
        text, found = re.subn(
            rf'(BATHSIM_CONTROLLER\(\s*\w+\s*,\s*)"{re.escape(name)}"', rf'\g<1>"{new}"', text
        )
        if found:
            path.write_text(text, encoding="utf-8")
            return path
    raise ValueError(f"there is no built-in controller {name!r}")


def _load(path: Path) -> type[Controller]:
    try:
        cls = controller_class(engine.ControllerLibrary(str(compiled.compile_file(path))))
    except compiled.CompileError as exc:
        raise ControllerFileError(str(exc)) from exc
    except (RuntimeError, ValueError) as exc:
        raise ControllerFileError(f"{path.name}: {exc}") from None
    from_files = {loaded.controller for loaded in _loaded.values()}
    if cls.name in CONTROLLERS and CONTROLLERS.get(cls.name) not in from_files:
        raise ControllerFileError(f"{path.name}: {cls.name!r} is the name of a built-in controller")
    return cls
