import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from maritime.dataset import build_processed  # noqa: E402
from maritime.repository import InMemoryRepository, load_economics  # noqa: E402


@pytest.fixture(scope="session")
def repo():
    build_processed()
    return InMemoryRepository()


@pytest.fixture(scope="session")
def econ():
    return load_economics()
