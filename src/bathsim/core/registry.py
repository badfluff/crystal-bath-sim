"""Named registries for swappable components (models, solvers, sensors, actuators, ...).

The engine's models, solvers, sensors and actuators are registered by :mod:`bathsim.engine`, and
controllers by :mod:`bathsim.controllers`. Setpoints and rooms are Python classes that register
themselves::

    @register_room("day_night", description="A smooth daily cycle ...")
    class DayNight(Room): ...

Front ends look components up by name (``MODELS.get("theoretical_1node")``) and list them
(``MODELS.list()``) to fill pickers.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, TypeVar

T = TypeVar("T")


class UnknownNameError(LookupError):
    """Raised when a registry has no entry with the requested name."""


@dataclass(frozen=True)
class RegistryEntry[T]:
    """One registered component."""

    name: str
    obj: T
    description: str
    meta: MappingProxyType = field(default_factory=lambda: MappingProxyType({}))


class Registry[T]:
    """A name -> component mapping with descriptions and free-form metadata."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._entries: dict[str, RegistryEntry[T]] = {}

    def register(
        self, name: str, obj: T, *, description: str, replace: bool = False, **meta: Any
    ) -> T:
        """Add a component. A name that is taken is an error, unless ``replace`` is set."""
        if not name or not name.replace("_", "").isalnum() or name != name.lower():
            raise ValueError(f"{self.kind} name {name!r} must be lower_snake_case")
        if name in self._entries and not replace:
            raise ValueError(f"{self.kind} {name!r} is already registered")
        if not description:
            raise ValueError(f"{self.kind} {name!r} needs a description")
        self._entries[name] = RegistryEntry(name, obj, description, MappingProxyType(dict(meta)))
        return obj

    def decorator(self, name: str, *, description: str, **meta: Any) -> Callable[[T], T]:
        """Return a decorator that registers the decorated object under ``name``."""

        def deco(obj: T) -> T:
            return self.register(name, obj, description=description, **meta)

        return deco

    def unregister(self, name: str) -> None:
        """Remove an entry (mainly for tests)."""
        self.entry(name)
        del self._entries[name]

    def entry(self, name: str) -> RegistryEntry[T]:
        """Full entry for ``name``."""
        try:
            return self._entries[name]
        except KeyError:
            available = ", ".join(sorted(self._entries)) or "(none)"
            raise UnknownNameError(
                f"no {self.kind} named {name!r}. Available: {available}"
            ) from None

    def get(self, name: str) -> T:
        """The registered object for ``name``."""
        return self.entry(name).obj

    def names(self) -> list[str]:
        """Sorted list of registered names."""
        return sorted(self._entries)

    def list(self) -> list[RegistryEntry[T]]:
        """All entries, sorted by name."""
        return [self._entries[n] for n in self.names()]

    def __contains__(self, name: object) -> bool:
        return name in self._entries

    def __iter__(self) -> Iterator[str]:
        return iter(self.names())

    def __len__(self) -> int:
        return len(self._entries)


#: Bath models (:class:`bathsim.engine.Model` subclasses).
MODELS: Registry[Any] = Registry("model")
#: Solvers (:class:`bathsim.engine.Solver` subclasses).
SOLVERS: Registry[Any] = Registry("solver")
#: Sensors (:class:`bathsim.engine.Sensor` subclasses).
SENSORS: Registry[Any] = Registry("sensor")
#: Actuators (:class:`bathsim.engine.Actuator` subclasses).
ACTUATORS: Registry[Any] = Registry("actuator")
#: Controllers (``Controller`` subclasses).
CONTROLLERS: Registry[Any] = Registry("controller")
#: Setpoint profiles (``Setpoint`` subclasses).
SETPOINTS: Registry[Any] = Registry("setpoint")
#: Room-temperature profiles (``Room`` subclasses).
ROOMS: Registry[Any] = Registry("room")


def register_setpoint(name: str, *, description: str, **meta: Any) -> Callable[[T], T]:
    """Class decorator registering a setpoint profile in :data:`SETPOINTS`."""
    return SETPOINTS.decorator(name, description=description, **meta)


def register_room(name: str, *, description: str, **meta: Any) -> Callable[[T], T]:
    """Class decorator registering a room-temperature profile in :data:`ROOMS`."""
    return ROOMS.decorator(name, description=description, **meta)
