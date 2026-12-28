"""Register owners and agents. Agents cannot supply their own reputation or keys."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenttrust.app.audit.events import log_audit_event
from agenttrust.app.database.models import Agent, Owner, utcnow
from agenttrust.app.identity.keys import generate_ed25519_keypair
from agenttrust.app.schemas.agents import (
    ALLOWED_AGENT_STATUSES,
    ALLOWED_CAPABILITIES,
    ALLOWED_PERMISSIONS,
    AgentProfile,
    RegisterAgentRequest,
    RegisterAgentResponse,
)

PRIVATE_KEY_HANDLING = (
    "Returned once in this response. The server does not store it. "
    "Keep it outside the repository and out of logs."
)


class RegistrationError(ValueError):
    """Invalid registration input. The message is safe to show to the caller."""


def register_agent(session: Session, request: RegisterAgentRequest) -> RegisterAgentResponse:
    capabilities = _validate_tokens(request.capabilities, ALLOWED_CAPABILITIES, "capabilities")
    permissions = _validate_tokens(request.permissions, ALLOWED_PERMISSIONS, "permissions")
    owner = _get_or_create_owner(session, request.owner_id, request.owner_display_name.strip())
    public_key, private_key = generate_ed25519_keypair()
    now = utcnow()
    agent = Agent(
        agent_id=_new_id("agent"),
        owner_id=owner.owner_id,
        name=request.name.strip(),
        description=request.description.strip(),
        capabilities=capabilities,
        permissions=permissions,
        public_key=public_key,
        status="active",
        reputation_score=50.0,
        created_at=now,
        updated_at=now,
    )
    session.add(agent)
    session.flush()
    log_audit_event(
        session,
        actor_type="platform",
        actor_id="registry",
        event_type="agent_registered",
        action="register_agent",
        decision="accepted",
        reason=f"Registered agent '{agent.name}' under owner '{owner.owner_id}'.",
        details_summary=f"capabilities={capabilities} permissions={permissions}",
        related_agent_ids=[agent.agent_id],
        severity="info",
    )
    profile = _profile(agent, owner.display_name)
    return RegisterAgentResponse(
        **profile.model_dump(),
        private_key=private_key,
        private_key_handling=PRIVATE_KEY_HANDLING,
    )


def set_agent_status(session: Session, agent_id: str, new_status: str, reason: str) -> AgentProfile | None:
    """Update an agent's lifecycle status (pending/active/suspended/revoked) with audit log."""
    cleaned = new_status.strip().lower()
    if cleaned not in ALLOWED_AGENT_STATUSES:
        allowed_list = ", ".join(sorted(ALLOWED_AGENT_STATUSES))
        raise RegistrationError(f"Unknown status '{new_status}'. Allowed: {allowed_list}")
    agent = session.get(Agent, agent_id)
    if agent is None:
        return None
    old_status = agent.status
    agent.status = cleaned
    agent.updated_at = utcnow()
    session.flush()
    log_audit_event(
        session,
        actor_type="user",
        actor_id="operator",
        event_type="agent_status_changed",
        action="set_agent_status",
        decision=cleaned,
        reason=reason.strip() or f"Status changed from {old_status} to {cleaned}.",
        details_summary=f"old_status={old_status} new_status={cleaned}",
        related_agent_ids=[agent.agent_id],
        severity="warning" if cleaned in ("suspended", "revoked") else "info",
    )
    owner = session.get(Owner, agent.owner_id)
    return _profile(agent, owner.display_name if owner is not None else "")


def list_agents(session: Session) -> list[AgentProfile]:
    rows = session.scalars(select(Agent).order_by(Agent.created_at, Agent.agent_id)).all()
    owners = _owner_names(session, {row.owner_id for row in rows})
    return [_profile(row, owners[row.owner_id]) for row in rows]


def get_agent(session: Session, agent_id: str) -> AgentProfile | None:
    agent = session.get(Agent, agent_id)
    if agent is None:
        return None
    owner = session.get(Owner, agent.owner_id)
    display_name = owner.display_name if owner is not None else ""
    return _profile(agent, display_name)


def _get_or_create_owner(session: Session, owner_id: str | None, display_name: str) -> Owner:
    if owner_id:
        existing = session.get(Owner, owner_id)
        if existing is not None:
            return existing
        owner = Owner(owner_id=owner_id, display_name=display_name, created_at=utcnow())
        session.add(owner)
        session.flush()
        return owner
    owner = Owner(owner_id=_new_id("owner"), display_name=display_name, created_at=utcnow())
    session.add(owner)
    session.flush()
    return owner


def _validate_tokens(values: list[str], allowed: frozenset[str], label: str) -> list[str]:
    cleaned: list[str] = []
    for value in values:
        token = value.strip()
        if token not in allowed:
            allowed_list = ", ".join(sorted(allowed))
            raise RegistrationError(f"Unknown {label} value '{token}'. Allowed: {allowed_list}")
        if token not in cleaned:
            cleaned.append(token)
    return cleaned


def _owner_names(session: Session, owner_ids: set[str]) -> dict[str, str]:
    if not owner_ids:
        return {}
    rows = session.scalars(select(Owner).where(Owner.owner_id.in_(owner_ids))).all()
    return {row.owner_id: row.display_name for row in rows}


def _profile(agent: Agent, owner_display_name: str) -> AgentProfile:
    return AgentProfile(
        agent_id=agent.agent_id,
        name=agent.name,
        description=agent.description,
        owner_id=agent.owner_id,
        owner_display_name=owner_display_name,
        capabilities=list(agent.capabilities),
        permissions=list(agent.permissions),
        public_key=agent.public_key,
        status=agent.status,
        reputation_score=agent.reputation_score,
        created_at=agent.created_at,
        updated_at=agent.updated_at,
    )


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"
