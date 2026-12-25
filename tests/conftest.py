from importlib.util import find_spec
from pathlib import Path

import pytest

from bathsim import api  # noqa: F401  (registers the built-in controllers)
from bathsim.core.registry import CONTROLLERS

ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = ROOT / "data" / "logs"

#: The example scenarios. Those with a C++ controller need the C++ engine to compile it.
EXAMPLES = [
    path
    for path in sorted((ROOT / "configs" / "scenarios").glob("*.toml"))
    if find_spec("bathsim_engine") or not path.stem.endswith("_cpp")
]


@pytest.fixture
def log_dir() -> Path:
    return LOG_DIR


@pytest.fixture(autouse=True)
def clean_registry():
    """Forget controllers that a test loaded from files, so that the order of tests is free."""
    before = set(CONTROLLERS.names())
    yield
    for name in set(CONTROLLERS.names()) - before:
        CONTROLLERS.unregister(name)
