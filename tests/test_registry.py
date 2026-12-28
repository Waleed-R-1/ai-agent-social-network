"""AC-01: three distinct agents persist with owner, capabilities, and permissions."""

import base64

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenttrust.app.database.models import Agent, Owner
from agenttrust.app.database.session import make_engine

RESEARCH = {
    "name": "Research Agent",
    "description": "Finds evidence for the education brief.",
    "owner_display_name": "Ada Owner",
    "capabilities": ["research", "retrieval", "evidence_collection"],
    "permissions": ["read_sources", "sign_messages"],
}
ANALYST = {
    "name": "Analyst Agent",
    "description": "Writes the structured brief.",
    "owner_display_name": "Grace Owner",
    "capabilities": ["analysis", "synthesis", "report_writing"],
    "permissions": ["write_report", "sign_messages"],
}
VERIFIER = {
    "name": "Verification Agent",
    "description": "Checks completeness and evidence.",
    "owner_display_name": "Lin Owner",
    "capabilities": ["quality_check", "schema_validation", "evidence_check"],
    "permissions": ["submit_verification", "sign_messages"],
}


def register(client, payload, owner_id=None):
    body = dict(payload)
    if owner_id:
        body["owner_id"] = owner_id
    response = client.post("/agents/register", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_register_three_agents_persist(client):
    created = [register(client, payload) for payload in (RESEARCH, ANALYST, VERIFIER)]
    ids = [agent["agent_id"] for agent in created]
    assert len(set(ids)) == 3

    for agent in created:
        assert agent["status"] == "active"
        assert agent["reputation_score"] == 50.0
        assert base64.b64decode(agent["public_key"])
        assert len(base64.b64decode(agent["private_key"])) == 32
        assert "does not store it" in agent["private_key_handling"]

    listed = client.get("/agents").json()
    assert len(listed) == 3
    assert all("private_key" not in agent for agent in listed)

    one = client.get(f"/agents/{ids[0]}").json()
    assert one["name"] == "Research Agent"
    assert one["owner_display_name"] == "Ada Owner"
    assert one["capabilities"] == RESEARCH["capabilities"]
    assert one["permissions"] == RESEARCH["permissions"]
    assert "private_key" not in one

    engine = make_engine(client.app.state.settings.database_url)
    try:
        with Session(engine) as session:
            assert session.scalar(select(Agent).where(Agent.agent_id == ids[0])) is not None
            assert session.scalar(select(Owner).where(Owner.display_name == "Grace Owner")) is not None
    finally:
        engine.dispose()


def test_unknown_capability_is_rejected(client):
    payload = dict(RESEARCH)
    payload["capabilities"] = ["shell_access"]
    response = client.post("/agents/register", json=payload)
    assert response.status_code == 422
    assert client.get("/agents").json() == []


def test_same_owner_can_register_a_second_agent(client):
    first = register(client, RESEARCH)
    second = register(client, ANALYST, owner_id=first["owner_id"])
    assert second["owner_id"] == first["owner_id"]
    assert second["agent_id"] != first["agent_id"]
