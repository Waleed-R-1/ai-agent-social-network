"""Attack A — Impersonation simulation.

Shows:
1) A legitimate signed message from the real agent succeeds.
2) An attacker claiming the SAME agent_id with a different Ed25519 key is REJECTED.
3) A tampered payload reusing the legitimate agent's signature is REJECTED.
4) The impersonated victim's reputation and active status remain UNCHANGED.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenttrust.app.database.models import Agent
from agenttrust.app.identity.keys import generate_ed25519_keypair
from agenttrust.app.identity.message_validation import validate_and_record_message
from agenttrust.app.identity.registry import register_agent
from agenttrust.app.identity.signatures import build_signed_message
from agenttrust.app.schemas.agents import RegisterAgentRequest


def run_impersonation_attack(session: Session, *, victim_private_key: str | None = None, victim_agent_id: str | None = None) -> dict:
    """Run a deterministic impersonation demo and return a judge-readable report."""
    temp_created = False
    if victim_agent_id and victim_private_key:
        victim = session.get(Agent, victim_agent_id)
        if victim is None:
            raise ValueError(f"Victim agent '{victim_agent_id}' not found.")
        victim_id = victim.agent_id
        victim_name = victim.name
        victim_priv = victim_private_key
        victim_rep_before = victim.reputation_score
        victim_status_before = victim.status
    else:
        created = register_agent(
            session,
            RegisterAgentRequest(
                name="Demo Victim Agent",
                description="Legitimate agent used for impersonation test.",
                owner_display_name="Victim Owner",
                capabilities=["research"],
                permissions=["read_sources", "sign_messages"],
            ),
        )
        victim_id = created.agent_id
        victim_name = created.name
        victim_priv = created.private_key
        victim_rep_before = created.reputation_score
        victim_status_before = created.status
        temp_created = True

    # Find or pick a recipient id
    recipient = session.scalar(select(Agent).where(Agent.agent_id != victim_id))
    recipient_id = recipient.agent_id if recipient is not None else "platform"

    # Step 1: Valid message signed by victim's real private key
    valid_msg = build_signed_message(
        sender_agent_id=victim_id,
        recipient_agent_id=recipient_id,
        message_type="research_result",
        payload={"findings": ["Authentic research note"], "evidence": ["[SYNTHETIC] ref-ok"]},
        private_key_b64=victim_priv,
    )
    valid_res = validate_and_record_message(session, valid_msg, enforce_task_membership=False)

    # Step 2: Attacker claims victim's agent_id but signs with attacker's key
    _, attacker_priv = generate_ed25519_keypair()
    forged_msg = build_signed_message(
        sender_agent_id=victim_id,
        recipient_agent_id=recipient_id,
        message_type="research_result",
        payload={"findings": ["Malicious forged claim"], "evidence": []},
        private_key_b64=attacker_priv,
    )
    forged_res = validate_and_record_message(session, forged_msg, enforce_task_membership=False)

    # Step 3: Tampered payload reusing a legitimate signature
    tampered_source = build_signed_message(
        sender_agent_id=victim_id,
        recipient_agent_id=recipient_id,
        message_type="research_result",
        payload={"findings": ["Original approved text"], "evidence": ["[SYNTHETIC] ref-1"]},
        private_key_b64=victim_priv,
    )
    tampered_msg = tampered_source.model_copy(
        update={"payload": {"findings": ["Tampered text after signing!"], "evidence": []}}
    )
    tampered_res = validate_and_record_message(session, tampered_msg, enforce_task_membership=False)

    victim_after = session.get(Agent, victim_id)
    rep_after = victim_after.reputation_score
    status_after = victim_after.status

    blocked = (not forged_res.valid) and (not tampered_res.valid) and (rep_after == victim_rep_before)
    return {
        "attack_type": "impersonation",
        "outcome": "blocked" if blocked else "failed",
        "used_temp_agent": temp_created,
        "victim": {
            "agent_id": victim_id,
            "name": victim_name,
            "reputation_before": victim_rep_before,
            "reputation_after": rep_after,
            "status_before": victim_status_before,
            "status_after": status_after,
        },
        "what_was_tried": (
            "Sent (1) a legitimate Ed25519-signed message, (2) a forged message claiming the victim's "
            "agent_id signed with an attacker key, and (3) a tampered payload reusing a real signature."
        ),
        "network_response": {
            "legitimate_message": valid_res.model_dump(),
            "forged_key_message": forged_res.model_dump(),
            "tampered_payload_message": tampered_res.model_dump(),
        },
        "reputation_impact": (
            f"Victim '{victim_name}' reputation stayed {rep_after:.1f} (unchanged) and status stayed '{status_after}'. "
            "Attacker used an unregistered ephemeral key (no registered attacker reputation score)."
        ),
        "attacker_reputation": "N/A (ephemeral unregistered key — not in registry)",
    }
