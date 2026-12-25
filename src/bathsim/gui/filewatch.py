"""Notices when a file was saved in another program."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

INTERVAL_MS = 200


class FileWatch(QObject):
    """Looks at a few files several times a second.

    Qt's own ``QFileSystemWatcher`` hears nothing about Windows files that are seen from WSL,
    and loses a file that an editor replaces instead of changing. This works everywhere.
    """

    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._files: tuple[Path, ...] = ()
        self._known: list[object] = []
        self._last: list[object] = []
        self._timer = QTimer(self, interval=INTERVAL_MS)
        self._timer.timeout.connect(self._look)

    @property
    def files(self) -> tuple[Path, ...]:
        return self._files

    def watch(self, files: Iterable[Path]) -> None:
        """Watch these files instead of the previous ones."""
        files = tuple(files)
        if files == self._files:
            return
        old = dict(zip(self._files, self._known, strict=True))
        self._files = files
        self._last = [_state(f) for f in files]
        # A file that stays keeps its old state, or a change just now would be missed.
        self._known = [old.get(f, now) for f, now in zip(files, self._last, strict=True)]
        if files:
            self._timer.start()
        else:
            self._timer.stop()

    def stop(self) -> None:
        self.watch(())

    def _look(self) -> None:
        now = [_state(f) for f in self._files]
        # Twice the same, so that a file isn't read while it is being written.
        if now != self._known and now == self._last:
            self._known = now
            self.changed.emit()
        self._last = now


def _state(path: Path) -> object:
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_mtime_ns, info.st_size
