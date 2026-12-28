"""Named arrays that are only worked out when somebody asks for them."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping

import numpy as np


class LazyArrays(Mapping[str, np.ndarray]):
    """A read-only dictionary of arrays. Each is made on first use and then kept.

    A long run has millions of numbers, and most of its users look at a few signals.
    """

    def __init__(self, makers: Mapping[str, Callable[[], np.ndarray]]) -> None:
        self._makers = dict(makers)
        self._made: dict[str, np.ndarray] = {}

    @classmethod
    def columns(cls, names: list[str] | tuple[str, ...], table: np.ndarray) -> LazyArrays:
        """The columns of a table. Each is its own array, which keeps later calculations fast."""
        if len(names) != table.shape[1]:
            raise ValueError(f"{len(names)} names for {table.shape[1]} columns")
        return cls({n: lambda j=j: table[:, j].copy() for j, n in enumerate(names)})

    def __getitem__(self, name: str) -> np.ndarray:
        if name not in self._made:
            # Two threads may both make it. They get equal arrays, and one of them is kept.
            self._made.setdefault(name, self._makers[name]())
        return self._made[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._makers)

    def __len__(self) -> int:
        return len(self._makers)

    def __contains__(self, name: object) -> bool:
        return name in self._makers  # without making it

    def __repr__(self) -> str:
        return f"LazyArrays({', '.join(self._makers)})"
