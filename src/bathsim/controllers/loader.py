"""Load controllers from your own ``.py`` and ``.cpp`` files.

A ``.py`` file is ordinary Python that uses ``@register_controller``, the same as the built-ins. A
``.cpp`` file is compiled first (see :mod:`bathsim.controllers.compiled`).
Loading runs the file, so only load files you trust.
"""

from __future__ import annotations

import importlib.util
import itertools
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bathsim.controllers import compiled
from bathsim.core.registry import CONTROLLERS, RegistryEntry


@dataclass(frozen=True)
class _Loaded:
    """A file as it was when it was loaded."""

    text: str
    #: Changes whenever the file has to be loaded again.
    stamp: object
    entries: dict[str, RegistryEntry]


_loaded: dict[Path, _Loaded] = {}
_counter = itertools.count()


class ControllerFileError(ValueError):
    """The file is missing, fails to run or compile, or registers no controller."""


def load_controller_file(path: str | Path) -> dict[str, Any]:
    """Run or compile ``path`` and return the controller classes it registers, by name.

    An unchanged file is not loaded again. An edited one is, and its new version replaces the old.
    Two files may use the same controller name: each call returns that file's own classes, and
    the registry keeps the most recently loaded one. Built-in names can't be reused.
    """
    path = Path(path).resolve()
    try:
        text = path.read_text(encoding="utf-8")
        # A C++ file also depends on what it includes and how it is compiled.
        cpp = path.suffix == ".cpp"
        stamp = (compiled.source_text(path), compiled.flags()) if cpp else text
    except OSError as exc:
        raise ControllerFileError(f"can't read {path}: {exc.strerror or exc}") from None
    if path not in _loaded or _loaded[path].stamp != stamp:
        _loaded[path] = _Loaded(text, stamp, _run(path, text))
    entries = _loaded[path].entries
    for name, entry in entries.items():
        if name in CONTROLLERS:
            CONTROLLERS.unregister(name)
        _put(entry)
    return {name: entry.obj for name, entry in entries.items()}


def loaded_source(path: str | Path) -> str:
    """The text of the version that :func:`load_controller_file` loaded last."""
    return _loaded[Path(path).resolve()].text


def _run(path: Path, text: str) -> dict[str, RegistryEntry]:
    """Load the file and collect what it registers, leaving the registry as it was."""
    from_files = {name for loaded in _loaded.values() for name in loaded.entries}
    set_aside = [CONTROLLERS.entry(n) for n in from_files if n in CONTROLLERS]
    for entry in set_aside:  # so that the file may register these names again
        CONTROLLERS.unregister(entry.name)
    before = set(CONTROLLERS.names())
    try:
        if path.suffix == ".cpp":
            cls = compiled.load(path)
            CONTROLLERS.register(cls.library.name, cls, description=cls.library.doc)
        else:
            _run_python(path, text)
        found = {n: CONTROLLERS.entry(n) for n in CONTROLLERS.names() if n not in before}
    except compiled.CompileError as exc:
        raise ControllerFileError(str(exc)) from None
    except Exception as exc:
        raise ControllerFileError(f"{path} failed to load: {type(exc).__name__}: {exc}") from exc
    finally:
        for name in set(CONTROLLERS.names()) - before:
            CONTROLLERS.unregister(name)
        for entry in set_aside:
            _put(entry)
    if not found:
        raise ControllerFileError(f"{path} doesn't register a controller; use @register_controller")
    return found


def _run_python(path: Path, text: str) -> None:
    module_name = f"_bathsim_user_controller_{next(_counter)}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ValueError("expected a .py or .cpp file")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module  # dataclasses look their module up here
    try:
        # Compile from the text rather than exec_module, which could reuse stale bytecode.
        exec(compile(text, str(path), "exec"), module.__dict__)
    except Exception:
        del sys.modules[module_name]
        raise


def _put(entry: RegistryEntry) -> None:
    CONTROLLERS.register(entry.name, entry.obj, description=entry.description, **entry.meta)
