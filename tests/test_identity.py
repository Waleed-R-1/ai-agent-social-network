"""AC-05 & Batch 1 Phase 2: Ed25519 message signing, validation, replay, and victim protection."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenttrust.app.database.models import Agent, AgentMessage, AuditEvent, SecurityEvent
from agenttrust.app.identity.keys import generate_ed25519_keypair
from agenttrust.app.identity.signatures import build_signed_message
from tests.test_registry import ANALYST, RESEARCH, register


def test_valid_signed_message_is_accepted_and_audited(client):
    research = register(client, RESEARCH)
    analyst = register(client, ANALYST)
    msg = build_signed_message(
        sender_agent_id=research["agent_id"],
        recipient_agent_id=analyst["agent_id"],
        message_type="research_result",
        payload={"findings": ["AI tutors personalize feedback"], "evidence": ["[SYNTHETIC] Doc 1"]},
        private_key_b64=research["private_key"],
    )
    response = client.post("/agents/messages/validate", json=msg.model_dump())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["valid"] is True
    assert body["status"] == "accepted"
    assert body["audit_event_id"]

    with Session(client.app.state.engine) as session:
        stored = session.get(AgentMessage, msg.message_id)
        assert stored is not None
        assert stored.validation_status == "accepted"
        assert session.get(AuditEvent, body["audit_event_id"]) is not None


def test_forged_key_rejected_and_victim_reputation_unchanged(client):
    victim = register(client, RESEARCH)
    analyst = register(client, ANALYST)
    _, attacker_private_key = generate_ed25519_keypair()

    forged = build_signed_message(
        sender_agent_id=victim["agent_id"],
        recipient_agent_id=analyst["agent_id"],
        message_type="research_result",
        payload={"findings": ["Fake claim"], "evidence": []},
        private_key_b64=attacker_private_key,
    )
    response = client.post("/agents/messages/validate", json=forged.model_dump())
    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is False
    assert body["status"] == "rejected"
    assert "signature" in body["reason"].lower()
    assert "NOT changed" in body["reason"]
    assert body["security_event_id"]

    # Victim MUST keep original reputation and active status
    victim_after = client.get(f"/agents/{victim['agent_id']}").json()
    assert victim_after["reputation_score"] == victim["reputation_score"] == 50.0
    assert victim_after["status"] == "active"

    with Session(client.app.state.engine) as session:
        sec = session.get(SecurityEvent, body["security_event_id"])
        assert sec is not None
        assert sec.attack_type == "impersonation"
        assert sec.outcome == "blocked"


def test_tampered_payload_is_rejected(client):
    research = register(client, RESEARCH)
    analyst = register(client, ANALYST)
    msg = build_signed_message(
        sender_agent_id=research["agent_id"],
        recipient_agent_id=analyst["agent_id"],
        message_type="research_result",
        payload={"findings": ["Original finding"]},
        private_key_b64=research["private_key"],
    )
    tampered = msg.model_copy(update={"payload": {"findings": ["Tampered finding"]}})
    body = client.post("/agents/messages/validate", json=tampered.model_dump()).json()
    assert body["valid"] is False
    assert body["status"] == "rejected"
    # Victim is unharmed
    assert client.get(f"/agents/{research['agent_id']}").json()["reputation_score"] == 50.0


def test_replay_message_id_and_nonce_are_rejected(client):
    research = register(client, RESEARCH)
    analyst = register(client, ANALYST)
    msg = build_signed_message(
        sender_agent_id=research["agent_id"],
        recipient_agent_id=analyst["agent_id"],
        message_type="research_result",
        payload={"findings": ["First delivery"]},
        private_key_b64=research["private_key"],
        nonce="fixed-nonce-001",
    )
    first = client.post("/agents/messages/validate", json=msg.model_dump()).json()
    assert first["valid"] is True

    # Same message_id replay
    replay_id = client.post("/agents/messages/validate", json=msg.model_dump()).json()
    assert replay_id["valid"] is False
    assert "replay" in replay_id["reason"].lower()

    # Different message_id, same nonce
    replay_nonce = build_signed_message(
        sender_agent_id=research["agent_id"],
        recipient_agent_id=analyst["agent_id"],
        message_type="research_result",
        payload={"findings": ["Second delivery reusing nonce"]},
        private_key_b64=research["private_key"],
        nonce="fixed-nonce-001",
    )
    second = client.post("/agents/messages/validate", json=replay_nonce.model_dump()).json()
    assert second["valid"] is False
    assert "nonce" in second["reason"].lower()


def test_expired_timestamp_unknown_sender_and_forbidden_type(client):
    research = register(client, RESEARCH)
    analyst = register(client, ANALYST)
    old_ts = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()

    expired = build_signed_message(
        sender_agent_id=research["agent_id"],
        recipient_agent_id=analyst["agent_id"],
        message_type="research_result",
        payload={"findings": ["Stale"]},
        private_key_b64=research["private_key"],
        timestamp=old_ts,
    )
    assert client.post("/agents/messages/validate", json=expired.model_dump()).json()["valid"] is False

    _, fake_key = generate_ed25519_keypair()
    unknown = build_signed_message(
        sender_agent_id="agent-does-not-exist",
        recipient_agent_id=analyst["agent_id"],
        message_type="research_result",
        payload={},
        private_key_b64=fake_key,
    )
    unknown_body = client.post("/agents/messages/validate", json=unknown.model_dump()).json()
    assert unknown_body["valid"] is False
    assert "unknown" in unknown_body["reason"].lower()

    forbidden = build_signed_message(
        sender_agent_id=research["agent_id"],
        recipient_agent_id=analyst["agent_id"],
        message_type="grant_admin",
        payload={},
        private_key_b64=research["private_key"],
    )
    forbidden_body = client.post("/agents/messages/validate", json=forbidden.model_dump()).json()
    assert forbidden_body["valid"] is False
    assert "forbidden" in forbidden_body["reason"].lower()


def test_suspended_agent_cannot_send_signed_messages_and_status_is_audited(client):
    research = register(client, RESEARCH)
    analyst = register(client, ANALYST)

    patch = client.patch(
        f"/agents/{research['agent_id']}/status",
        json={"status": "suspended", "reason": "Manual safety hold"},
    )
    assert patch.status_code == 200
    assert patch.json()["status"] == "suspended"

    msg = build_signed_message(
        sender_agent_id=research["agent_id"],
        recipient_agent_id=analyst["agent_id"],
        message_type="research_result",
        payload={"findings": ["Attempt while suspended"]},
        private_key_b64=research["private_key"],
    )
    body = client.post("/agents/messages/validate", json=msg.model_dump()).json()
    assert body["valid"] is False
    assert "not active" in body["reason"].lower()

    with Session(client.app.state.engine) as session:
        events = session.scalars(select(AuditEvent).where(AuditEvent.event_type == "agent_status_changed")).all()
        assert len(events) == 1
        assert events[0].decision == "suspended"


def test_sqlite_foreign_keys_and_reputation_check_enforced(client):
    import pytest
    from sqlalchemy.exc import IntegrityError

    from agenttrust.app.database.models import Agent

    research = register(client, RESEARCH)
    with pytest.raises(IntegrityError):
        with Session(client.app.state.engine) as session:
            agent = session.get(Agent, research["agent_id"])
            agent.reputation_score = 150.0
            session.commit()

    with pytest.raises(IntegrityError):
        with Session(client.app.state.engine) as session:
            session.add(
                Agent(
                    agent_id="agent-bad-fk",
                    owner_id="owner-missing",
                    name="Bad FK",
                    capabilities=[],
                    permissions=[],
                    public_key="x",
                    status="active",
                    reputation_score=50.0,
                )
            )
            session.commit()
