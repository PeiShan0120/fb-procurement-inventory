"""
Shared pytest fixtures.

TestClient wraps the FastAPI app. The lifespan context manager normally inits
SQLite; here we patch db.init_db() and db.load_all() so tests run in-memory
without hitting the filesystem.
"""
import os
import pytest
from unittest.mock import patch
from fastapi.testclient import TestClient


@pytest.fixture(scope="session")
def client():
    empty_db = {"orders": {}, "lots": {}, "exceptions": {}, "ai_logs": []}
    with (
        patch("database.init_db"),
        patch("database.load_all", return_value=empty_db),
        patch("database.max_counters", return_value=(0, 0)),
        patch("database.persist_lot"),
        patch("database.persist_order"),
        patch("database.persist_exception"),
    ):
        from main import app
        with TestClient(app) as c:
            yield c


API_KEY = os.getenv("API_KEY", "agrisync2026")


def auth(extra: dict | None = None) -> dict:
    headers = {"X-API-Key": API_KEY}
    if extra:
        headers.update(extra)
    return headers
