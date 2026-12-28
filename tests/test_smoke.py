"""Skeleton checks: the app starts, SQLite is created, and a row survives a new session."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from agenttrust.app.config import Settings
from agenttrust.app.database.models import EXPECTED_TABLES, Owner
from agenttrust.app.database.session import make_engine
from agenttrust.app.main import create_app


def _settings(tmp_path) -> Settings:
    database = tmp_path / "agenttrust.db"
    return Settings(
        groq_api_key="",
        groq_model="openai/gpt-oss-120b",
        agenttrust_mode="mock",
        database_url="sqlite:///" + database.resolve().as_posix(),
    )


def test_health_creates_schema(tmp_path):
    settings = _settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        response = client.get("/health")
        with Session(app.state.engine) as session:
            session.add(Owner(owner_id="owner-smoke", display_name="Smoke Owner"))
            session.commit()

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["mode"] == "mock"
    assert body["database"] == "ok"
    assert body["missing_tables"] == []
    assert set(EXPECTED_TABLES).issubset(body["tables"])

    engine = make_engine(settings.database_url)
    try:
        with Session(engine) as session:
            owner = session.scalar(select(Owner).where(Owner.owner_id == "owner-smoke"))
        assert owner is not None
        assert owner.display_name == "Smoke Owner"
    finally:
        engine.dispose()


def test_live_mode_without_key_stays_reported_as_live(tmp_path):
    settings = _settings(tmp_path)
    settings.agenttrust_mode = "live"
    app = create_app(settings)
    with TestClient(app) as client:
        body = client.get("/health").json()
    assert body["mode"] == "live"
