from pathlib import Path

import pytest

LOG_DIR = Path(__file__).resolve().parents[1] / "data" / "logs"


@pytest.fixture
def log_dir() -> Path:
    return LOG_DIR
