"""Shared API client pointed at a temporary SQLite file."""

import pytest
from fastapi.testclient import TestClient

from agenttrust.app.config import Settings
from agenttrust.app.main import create_app


@pytest.fixture
def client(tmp_path):
    database = tmp_path / "agenttrust.db"
    settings = Settings(
        groq_api_key="",
        groq_model="openai/gpt-oss-120b",
        agenttrust_mode="mock",
        database_url="sqlite:///" + database.resolve().as_posix(),
    )
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client
