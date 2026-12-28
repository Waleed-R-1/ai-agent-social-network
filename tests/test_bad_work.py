"""AC-07: bad work (missing sections, malformed schema, AND wrong content passing schema)."""

import pytest

from agenttrust.app.agents.research import run_research_agent
from agenttrust.app.agents.verifier import run_verification_agent
from agenttrust.app.orchestration.discovery import parse_task_brief
from tests.test_registry import ANALYST, RESEARCH, VERIFIER, register
from tests.test_workflow import DEMO_TASK


def _setup_team(client):
    return {
        "research": register(client, RESEARCH),
        "analysis": register(client, ANALYST),
        "verification": register(client, VERIFIER),
    }


def test_missing_sections_rejected_after_bounded_revision(client):
    team = _setup_team(client)
    task = client.post(
        "/tasks",
        json={"user_request": DEMO_TASK, "simulate_bad_work": True, "bad_work_mode": "missing_sections"},
    ).json()
    assert task["status"] == "rejected"
    assert task["result"]["revision_count"] == 1  # bounded to MAX_REVISIONS=1
    codes = {i["code"] for i in task["result"]["verification_result"]["issues"]}
    assert "MISSING_SECTION" in codes

    # Analyst penalized once (-10.0), others untouched (50.0)
    assert client.get(f"/agents/{team['analysis']['agent_id']}/reputation").json()["reputation_score"] == 40.0
    assert client.get(f"/agents/{team['research']['agent_id']}/reputation").json()["reputation_score"] == 50.0
    assert client.get(f"/agents/{team['verification']['agent_id']}/reputation").json()["reputation_score"] == 50.0

    sec = client.get("/security/events", params={"attack_type": "bad_work"}).json()
    assert len(sec) == 1
    assert sec[0]["outcome"] == "blocked"


def test_malformed_output_rejected(client):
    team = _setup_team(client)
    task = client.post(
        "/tasks",
        json={"user_request": DEMO_TASK, "simulate_bad_work": True, "bad_work_mode": "malformed"},
    ).json()
    assert task["status"] == "rejected"
    codes = {i["code"] for i in task["result"]["verification_result"]["issues"]}
    assert "SCHEMA_INVALID" in codes
    assert client.get(f"/agents/{team['analysis']['agent_id']}/reputation").json()["reputation_score"] == 40.0


def test_wrong_content_passing_schema_is_caught_and_rejected(client):
    team = _setup_team(client)
    task = client.post(
        "/tasks",
        json={"user_request": DEMO_TASK, "simulate_bad_work": True, "bad_work_mode": "wrong_content"},
    ).json()
    assert task["status"] == "rejected"
    # Verify all required section keys WERE present (so schema-only checks would have passed!)
    assert set(task["result"]["analysis_result"]["sections"]) == {"benefits", "limitations", "risks"}
    codes = {i["code"] for i in task["result"]["verification_result"]["issues"]}
    assert "FABRICATED_CITATION" in codes
    assert "OFF_TOPIC_CONTENT" in codes
    assert "UNSUPPORTED_ABSOLUTE_CLAIM" in codes
    assert client.get(f"/agents/{team['analysis']['agent_id']}/reputation").json()["reputation_score"] == 40.0


def test_verifier_refuses_to_grade_itself(client):
    brief = parse_task_brief(DEMO_TASK)
    research = run_research_agent(DEMO_TASK, brief, client.app.state.settings)
    with pytest.raises(ValueError, match="Independence violation"):
        run_verification_agent(
            checker_agent_id="same-agent",
            worker_agent_id="same-agent",
            user_request=DEMO_TASK,
            brief=brief,
            research_output=research,
            analysis_raw={},
            settings=client.app.state.settings,
        )
