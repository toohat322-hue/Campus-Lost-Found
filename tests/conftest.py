"""Shared pytest fixtures."""
import pytest

from app import create_app


@pytest.fixture
def app(tmp_path):
    # Each test gets its own empty SQLite file in a temporary folder.
    return create_app({"TESTING": True, "DB_PATH": str(tmp_path / "test.db"), "SEED_DEMO": False})


@pytest.fixture
def client(app):
    return app.test_client()
