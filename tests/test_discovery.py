"""AC-02 and AC-04: the coordinator selects agents from the task text."""

from agenttrust.app.database.models import Agent
from tests.test_registry import ANALYST, RESEARCH, VERIFIER, register

DEMO_TASK = (
    "Prepare a structured research brief about the benefits, limitations and risks "
    "of generative AI in education."
)


def _register_team(client):
    return {
        "research": register(client, RESEARCH),
        "analysis": register(client, ANALYST),
        "verification": register(client, VERIFIER),
    }


def test_task_text_selects_three_roles_without_agent_ids(client):
    team = _register_team(client)
    response = client.get("/agents/discover", params={"task": DEMO_TASK})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "selected"
    assert body["required_capabilities"] == ["research", "analysis", "quality_check"]
    assert body["task_brief"]["expected_output_schema"]["sections"] == [
        "benefits",
        "limitations",
        "risks",
    ]
    selected = {item["role"]: item for item in body["selected_agents"]}
    assert set(selected) == {"research", "analysis", "verification"}
    assert selected["research"]["agent_id"] == team["research"]["agent_id"]
    assert selected["analysis"]["agent_id"] == team["analysis"]["agent_id"]
    assert selected["verification"]["agent_id"] == team["verification"]["agent_id"]
    assert len({item["agent_id"] for item in body["selected_agents"]}) == 3
    assert "agent_id" not in response.request.url.query.decode()
    assert body["missing_roles"] == []
    assert "all required roles are covered" in body["explanation"]


def test_missing_role_does_not_substitute_another_agent(client):
    register(client, ANALYST)
    register(client, VERIFIER)
    body = client.get("/agents/discover", params={"task": DEMO_TASK}).json()
    assert body["outcome"] == "no_suitable_agent"
    assert body["missing_roles"] == ["research"]
    roles = {item["role"] for item in body["selected_agents"]}
    assert "research" not in roles
    assert "No unrelated agent was substituted" in body["explanation"]


def test_reputation_does_not_override_capability(client):
    weak = register(client, RESEARCH)
    decoy = register(
        client,
        {
            "name": "Popular Decoy",
            "description": "High score, wrong skill.",
            "owner_display_name": "Decoy Owner",
            "capabilities": ["analysis"],
            "permissions": ["write_report"],
        },
    )
    _set_agent(client, decoy["agent_id"], reputation_score=99)
    _set_agent(client, weak["agent_id"], reputation_score=1)

    body = client.get("/agents/discover", params={"task": DEMO_TASK}).json()
    research = next(item for item in body["selected_agents"] if item["role"] == "research")
    assert research["agent_id"] == weak["agent_id"]
    assert body["missing_roles"] == ["verification"]


def test_higher_reputation_wins_only_among_eligible_agents(client):
    low = register(client, RESEARCH)
    high = register(
        client,
        {
            "name": "Senior Research Agent",
            "description": "Also able to research.",
            "owner_display_name": "Ada Owner",
            "owner_id": low["owner_id"],
            "capabilities": ["research", "retrieval"],
            "permissions": ["read_sources"],
        },
    )
    _set_agent(client, low["agent_id"], reputation_score=10)
    _set_agent(client, high["agent_id"], reputation_score=80)

    matched = client.get(
        "/agents/discover",
        params=[("capabilities", "research"), ("permissions", "read_sources")],
    ).json()
    assert [agent["agent_id"] for agent in matched] == [high["agent_id"], low["agent_id"]]


def test_checker_cannot_be_the_worker(client):
    register(client, RESEARCH)
    combined = register(
        client,
        {
            "name": "Analyst Who Also Checks",
            "description": "Holds both worker and checker capabilities.",
            "owner_display_name": "Combined Owner",
            "capabilities": ["analysis", "quality_check"],
            "permissions": ["write_report", "submit_verification"],
        },
    )
    body = client.get("/agents/discover", params={"task": DEMO_TASK}).json()
    selected = {item["role"]: item["agent_id"] for item in body["selected_agents"]}
    assert selected["analysis"] == combined["agent_id"]
    assert "verification" not in selected
    assert "verification" in body["missing_roles"]


def test_suspended_agent_is_not_discoverable(client):
    research = register(client, RESEARCH)
    _set_agent(client, research["agent_id"], status="suspended")
    body = client.get("/agents/discover", params={"task": DEMO_TASK}).json()
    assert "research" in body["missing_roles"]


def test_discover_requires_a_task_or_a_capability(client):
    response = client.get("/agents/discover")
    assert response.status_code == 422


def test_discover_rejects_manual_agent_id_param(client):
    research = register(client, RESEARCH)
    response = client.get(
        "/agents/discover",
        params={"task": DEMO_TASK, "agent_id": research["agent_id"]},
    )
    assert response.status_code == 422
    assert "manual agent selection" in response.json()["detail"].lower()


def test_single_multi_capable_agent_cannot_hold_research_and_analysis(client):
    multi = register(
        client,
        {
            "name": "Multi Agent",
            "description": "Has both research and analysis capabilities.",
            "owner_display_name": "Multi Owner",
            "capabilities": ["research", "analysis"],
            "permissions": ["read_sources", "write_report", "sign_messages"],
        },
    )
    register(client, VERIFIER)
    body = client.get("/agents/discover", params={"task": DEMO_TASK}).json()
    selected = {item["role"]: item["agent_id"] for item in body["selected_agents"]}
    assert selected["research"] == multi["agent_id"]
    assert "analysis" not in selected
    assert "analysis" in body["missing_roles"]


def test_adding_and_suspending_agent_changes_selection(client):
    team = _register_team(client)
    first = client.get("/agents/discover", params={"task": DEMO_TASK}).json()
    first_research = next(i for i in first["selected_agents"] if i["role"] == "research")["agent_id"]
    assert first_research == team["research"]["agent_id"]

    # Add a second research agent with higher reputation — selection changes dynamically.
    backup = register(
        client,
        {
            "name": "Backup Research Agent",
            "description": "Alternate researcher.",
            "owner_display_name": "Backup Owner",
            "capabilities": ["research", "retrieval"],
            "permissions": ["read_sources", "sign_messages"],
        },
    )
    _set_agent(client, backup["agent_id"], reputation_score=75)
    second = client.get("/agents/discover", params={"task": DEMO_TASK}).json()
    second_research = next(i for i in second["selected_agents"] if i["role"] == "research")["agent_id"]
    assert second_research == backup["agent_id"]

    # Suspend the backup via API — selection shifts back to the original researcher.
    suspend = client.patch(
        f"/agents/{backup['agent_id']}/status",
        json={"status": "suspended", "reason": "Offline for test"},
    )
    assert suspend.status_code == 200
    third = client.get("/agents/discover", params={"task": DEMO_TASK}).json()
    third_research = next(i for i in third["selected_agents"] if i["role"] == "research")["agent_id"]
    assert third_research == team["research"]["agent_id"]


def test_unrelated_task_does_not_hardcode_education_sections(client):
    _register_team(client)
    body = client.get("/agents/discover", params={"task": "Summarize quarterly sales trends"}).json()
    assert body["task_brief"]["expected_output_schema"]["sections"] == [
        "summary",
        "findings",
        "evidence",
    ]


def _set_agent(client, agent_id: str, **changes) -> None:
    session = client.app.state.session_factory()
    try:
        agent = session.get(Agent, agent_id)
        for field, value in changes.items():
            setattr(agent, field, value)
        session.commit()
    finally:
        session.close()
