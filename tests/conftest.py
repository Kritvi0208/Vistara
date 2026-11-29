import os
import tempfile
from pathlib import Path

import pytest

# Isolated database for the whole test session (never touches data/vistara.db).
_tmp = tempfile.mkdtemp(prefix="vistara_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{(Path(_tmp) / 'test_vistara.db').as_posix()}"
os.environ["GEMINI_API_KEY"] = ""  # tests never call a real model

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def fresh(client):
    """Reset the mutable workspace before and after a test."""
    client.post("/api/reset")
    yield client
    client.post("/api/reset")
