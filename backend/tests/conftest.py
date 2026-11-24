import os

# Keep tests off the real database file. Must run before cdeck.main is imported.
os.environ.setdefault("CDECK_DATABASE_URL", "sqlite://")

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from cdeck.config import Settings
from cdeck.main import create_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    """The real app over HTTP, on a fresh in-memory database built by the startup migrations."""
    with TestClient(create_app(Settings(database_url="sqlite://"))) as client:
        yield client
