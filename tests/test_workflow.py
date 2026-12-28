"""AC-02, AC-03, AC-04, AC-08, AC-10, AC-11: end-to-end LangGraph workflow in mock mode."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenttrust.app.config import Settings
from agenttrust.app.database.models import AgentMessage, AuditEvent, TaskAssignment
from agenttrust.app.main import create_app
from agenttrust.app.orchestration.coordinator import create_task_record, run_task_workflow
from tests.test_registry import ANALYST, RESEARCH, VERIFIER, register

DEMO_TASK = (
    "Prepare a structured research brief about the benefits, limitations and risks "
    "of generative AI in education."
)


def _setup_team(client):
    return {
        "research": register(client, RESEARCH),
        "analysis": register(client, ANALYST),
        "verification": register(client, VERIFIER),
    }


def test_full_three_agent_workflow_and_reputation_in_mock_mode(client):
    team = _setup_team(client)
    resp = client.post("/tasks", json={"user_request": DEMO_TASK})
    assert resp.status_code == 200, resp.text
    task = resp.json()
    task_id = task["task_id"]

    assert task["status"] == "completed"
    assert task["cancellation_requested"] is False
    assert len(task["assignments"]) == 3
    assert {a["role"] for a in task["assignments"]} == {"research", "analysis", "verification"}
    assert len({a["agent_id"] for a in task["assignments"]}) == 3

    result = task["result"]
    assert result["executed_steps"] == [
        "parse_task",
        "discover_agents",
        "assign_and_authorize",
        "research",
        "analyze",
        "verify",
        "record_outcome",
        "finalize",
    ]
    assert result["verification_result"]["passed"] is True
    assert result["verification_result"]["deterministic_passed"] is True
    assert set(result["analysis_result"]["sections"]) == {"benefits", "limitations", "risks"}
    assert result["research_result"]["source_mode"] == "synthetic_reference"
    assert len(result["reputation_updates"]) == 3

    # Each agent gains +8.0 (50.0 -> 58.0) via immutable reputation_events
    for role, agent in team.items():
        rep = client.get(f"/agents/{agent['agent_id']}/reputation").json()
        assert rep["reputation_score"] == 58.0
        assert len(rep["events"]) == 1
        assert rep["events"][0]["delta"] == 8.0
        assert rep["events"][0]["task_id"] == task_id

    # Audit timeline exists for the task
    events = client.get(f"/tasks/{task_id}/events").json()
    event_types = {e["event_type"] for e in events}
    assert {"task_created", "task_parsed", "agents_discovered", "research_completed", "analysis_completed", "verification_completed", "task_outcome_recorded", "task_finalized"}.issubset(event_types)


def test_workflow_signs_and_validates_messages_when_keys_present(client):
    team = _setup_team(client)
    keys = {a["agent_id"]: a["private_key"] for a in team.values()}

    session = client.app.state.session_factory()
    try:
        task = create_task_record(session, DEMO_TASK)
        task_id = task.task_id
        session.commit()
    finally:
        session.close()

    out = run_task_workflow(
        client.app.state.session_factory,
        client.app.state.settings,
        task_id=task_id,
        user_request=DEMO_TASK,
        private_keys=keys,
    )
    assert out["status"] == "completed"
    with Session(client.app.state.engine) as session:
        msgs = session.scalars(select(AgentMessage).where(AgentMessage.task_id == task_id)).all()
        assert len(msgs) == 3
        assert all(m.validation_status == "accepted" for m in msgs)


def test_missing_role_fails_safely_without_claiming_success(client):
    register(client, RESEARCH)
    register(client, ANALYST)
    # No verifier registered!
    task = client.post("/tasks", json={"user_request": DEMO_TASK}).json()
    assert task["status"] == "failed"
    assert task["result"]["errors"][0]["missing_roles"] == ["verification"]
    assert task["result"]["reputation_updates"] == []


def test_persistence_across_app_restart(tmp_path):
    from fastapi.testclient import TestClient

    db_url = "sqlite:///" + (tmp_path / "restart.db").resolve().as_posix()
    settings = Settings(groq_api_key="", agenttrust_mode="mock", database_url=db_url)

    app1 = create_app(settings)
    with TestClient(app1) as c1:
        team = _setup_team(c1)
        task_id = c1.post("/tasks", json={"user_request": DEMO_TASK}).json()["task_id"]

    # Brand new FastAPI app instance reading the same SQLite file
    app2 = create_app(settings)
    with TestClient(app2) as c2:
        assert len(c2.get("/agents").json()) == 3
        task = c2.get(f"/tasks/{task_id}").json()
        assert task["status"] == "completed"
        rep = c2.get(f"/agents/{team['research']['agent_id']}/reputation").json()
        assert rep["reputation_score"] == 58.0
        assert len(c2.get(f"/tasks/{task_id}/events").json()) >= 8
