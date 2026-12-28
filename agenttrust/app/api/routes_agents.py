"""Agent registration, lookup, and discovery."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from agenttrust.app.api.deps import get_session
from agenttrust.app.identity.message_validation import validate_and_record_message
from agenttrust.app.identity.registry import (
    RegistrationError,
    get_agent,
    list_agents,
    register_agent,
    set_agent_status,
)
from agenttrust.app.orchestration.discovery import discover_for_task, find_eligible
from agenttrust.app.schemas.agents import (
    AgentProfile,
    RegisterAgentRequest,
    RegisterAgentResponse,
    TaskDiscoveryResponse,
    UpdateAgentStatusRequest,
)
from agenttrust.app.schemas.messages import MessageValidationResult, SignedMessage

_FORBIDDEN_DISCOVERY_PARAMS = ("agent_id", "agent_ids", "selected_agents")

router = APIRouter(prefix="/agents", tags=["agents"])


@router.post("/register", response_model=RegisterAgentResponse)
def register(body: RegisterAgentRequest, session: Session = Depends(get_session)) -> RegisterAgentResponse:
    try:
        return register_agent(session, body)
    except RegistrationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/messages/validate", response_model=MessageValidationResult)
def validate_message(
    body: SignedMessage,
    enforce_task_membership: bool = Query(default=True),
    session: Session = Depends(get_session),
) -> MessageValidationResult:
    """Verify a signed agent message. Forged messages never harm the claimed sender's reputation."""
    return validate_and_record_message(
        session,
        body,
        enforce_task_membership=enforce_task_membership,
    )


@router.get("/discover")
def discover(
    request: Request,
    task: str | None = None,
    capabilities: list[str] | None = Query(default=None),
    permissions: list[str] | None = Query(default=None),
    session: Session = Depends(get_session),
) -> TaskDiscoveryResponse | list[AgentProfile]:
    """Select a team for a task, or list active agents that have the requested capabilities.

    The task path does not accept agent ids. Callers send the task text only.
    """
    forbidden = [name for name in _FORBIDDEN_DISCOVERY_PARAMS if name in request.query_params]
    if forbidden:
        raise HTTPException(
            status_code=422,
            detail=f"Discovery does not accept manual agent selection parameters: {', '.join(forbidden)}.",
        )
    if task is not None:
        return discover_for_task(session, task)
    if capabilities:
        matched = find_eligible(session, capabilities, permissions or [])
        profiles: list[AgentProfile] = []
        for agent in matched:
            profile = get_agent(session, agent.agent_id)
            if profile is not None:
                profiles.append(profile)
        return profiles
    raise HTTPException(
        status_code=422,
        detail="Provide a task or at least one capability. Agent ids are not accepted.",
    )


@router.get("", response_model=list[AgentProfile])
def list_registered_agents(session: Session = Depends(get_session)) -> list[AgentProfile]:
    return list_agents(session)


@router.get("/{agent_id}", response_model=AgentProfile)
def read_agent(agent_id: str, session: Session = Depends(get_session)) -> AgentProfile:
    profile = get_agent(session, agent_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return profile


@router.patch("/{agent_id}/status", response_model=AgentProfile)
def update_status(
    agent_id: str,
    body: UpdateAgentStatusRequest,
    session: Session = Depends(get_session),
) -> AgentProfile:
    try:
        profile = set_agent_status(session, agent_id, body.status, body.reason)
    except RegistrationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if profile is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return profile
