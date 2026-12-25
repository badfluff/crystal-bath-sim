"""Waiting for the window in tests."""

import time

from PySide6.QtWidgets import QApplication


def until(condition, timeout=20):
    """Let the window work until the condition holds."""
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        QApplication.processEvents()
        time.sleep(0.002)


def settle(window):
    """Wait until the window shows the result of the current scenario."""

    def done():
        s = window.bench.session
        if window.bench.busy:
            return False
        return (
            not s.running
            and s.is_current
            and window.bench.run is not None
            and (window.bench.run.result is s.result)
        )

    until(done)
    QApplication.processEvents()
