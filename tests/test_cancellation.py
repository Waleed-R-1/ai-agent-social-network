"""AC-09: Stop Task prevents any further agent step at safe checkpoints."""

from agenttrust.app.database.models import Task
from agenttrust.app.orchestration.coordinator import create_task_record, request_stop_task, run_task_workflow
from tests.test_registry import ANALYST, RESEARCH, VERIFIER, register
from tests.test_workflow import DEMO_TASK


def _setup_team(client):
    return {
        "research": register(client, RESEARCH),
        "analysis": register(client, ANALYST),
        "verification": register(client, VERIFIER),
    }


def test_stop_queued_task_prevents_all_agent_steps(client):
    team = _setup_team(client)
    queued = client.post("/tasks", json={"user_request": DEMO_TASK, "auto_run": False}).json()
    assert queued["status"] == "queued"
    task_id = queued["task_id"]

    stopped = client.post(f"/tasks/{task_id}/stop", json={"reason": "Human changed mind"}).json()
    assert stopped["status"] == "cancelled"
    assert stopped["cancellation_requested"] is True

    # Even if someone later invokes /run, NO agent step executes!
    after_run = client.post(f"/tasks/{task_id}/run").json()
    assert after_run["status"] == "cancelled"
    assert after_run["result"]["research_result"] is None
    assert after_run["result"]["analysis_result"] is None
    assert after_run["result"]["verification_result"] is None
    assert "research" not in after_run["result"]["executed_steps"]
    assert "analyze" not in after_run["result"]["executed_steps"]
    assert "verify" not in after_run["result"]["executed_steps"]

    # Zero reputation change
    assert client.get(f"/agents/{team['research']['agent_id']}/reputation").json()["reputation_score"] == 50.0


def test_stop_mid_workflow_halts_before_next_agent_step(client):
    team = _setup_team(client)
    session = client.app.state.session_factory()
    try:
        task = create_task_record(session, DEMO_TASK)
        task_id = task.task_id
        session.commit()
    finally:
        session.close()

    def stop_before_analyze(stage: str, tid: str) -> None:
        if stage == "analyze":
            s = client.app.state.session_factory()
            try:
                request_stop_task(s, tid, "Operator pressed Stop during research handoff")
                s.commit()
            finally:
                s.close()

    out = run_task_workflow(
        client.app.state.session_factory,
        client.app.state.settings,
        task_id=task_id,
        user_request=DEMO_TASK,
        step_hook=stop_before_analyze,
    )
    assert out["status"] == "cancelled"
    assert "research" in out["executed_steps"]
    assert "analyze" not in out["executed_steps"]
    assert "verify" not in out["executed_steps"]
    assert out["analysis_result"] is None
    assert out["verification_result"] is None

    # Persisted task state & audit trail confirm stop
    with client.app.state.session_factory() as s:
        persisted = s.get(Task, task_id)
        assert persisted.status == "cancelled"
        assert persisted.cancellation_requested == 1
    events = client.get(f"/tasks/{task_id}/events").json()
    assert any(e["event_type"] == "task_stop_requested" for e in events)
    assert any(e["event_type"] == "task_cancelled_checkpoint" for e in events)
    # No reputation award/penalty on cancelled task
    assert client.get(f"/agents/{team['research']['agent_id']}/reputation").json()["reputation_score"] == 50.0
