"""Platform-controlled reputation updates backed by immutable reputation_events."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenttrust.app.audit.events import log_audit_event
from agenttrust.app.database.models import Agent, ReputationEvent, utcnow
from agenttrust.app.trust.policies import REP_MAX, REP_MIN


def apply_reputation_event(
    session: Session,
    *,
    agent_id: str,
    delta: float,
    reason: str,
    task_id: str | None = None,
    evidence_ref: str = "",
) -> ReputationEvent | None:
    """Apply a bounded reputation delta once per (agent_id, task_id, evidence_ref)."""
    agent = session.get(Agent, agent_id)
    if agent is None:
        return None

    # Prevent double-crediting or double-penalizing the exact same incident.
    if evidence_ref:
        existing = session.scalar(
            select(ReputationEvent).where(
                ReputationEvent.agent_id == agent_id,
                ReputationEvent.task_id == task_id,
                ReputationEvent.evidence_ref == evidence_ref,
            )
        )
        if existing is not None:
            return existing

    old_score = agent.reputation_score
    new_score = max(REP_MIN, min(REP_MAX, round(old_score + delta, 2)))
    actual_delta = round(new_score - old_score, 2)

    agent.reputation_score = new_score
    agent.updated_at = utcnow()

    event = ReputationEvent(
        event_id=f"rep-{uuid.uuid4().hex[:12]}",
        agent_id=agent_id,
        task_id=task_id,
        delta=actual_delta,
        reason=reason,
        evidence_ref=evidence_ref,
        created_at=utcnow(),
    )
    session.add(event)
    session.flush()

    log_audit_event(
        session,
        actor_type="platform",
        actor_id="reputation_service",
        event_type="reputation_updated",
        action="apply_reputation_event",
        decision=f"{actual_delta:+.2f}",
        reason=reason,
        details_summary=f"agent={agent_id} old={old_score:.2f} new={new_score:.2f} ref={evidence_ref}",
        task_id=task_id,
        related_agent_ids=[agent_id],
        severity="warning" if actual_delta < 0 else "info",
    )
    return event


def get_reputation_summary(session: Session, agent_id: str) -> dict | None:
    agent = session.get(Agent, agent_id)
    if agent is None:
        return None
    events = session.scalars(
        select(ReputationEvent)
        .where(ReputationEvent.agent_id == agent_id)
        .order_by(ReputationEvent.created_at, ReputationEvent.event_id)
    ).all()
    return {
        "agent_id": agent.agent_id,
        "name": agent.name,
        "status": agent.status,
        "reputation_score": agent.reputation_score,
        "events": [
            {
                "event_id": ev.event_id,
                "task_id": ev.task_id,
                "delta": ev.delta,
                "reason": ev.reason,
                "evidence_ref": ev.evidence_ref,
                "created_at": ev.created_at.isoformat(),
            }
            for ev in events
        ],
    }
