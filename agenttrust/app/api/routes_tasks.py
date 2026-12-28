"""Task lifecycle, Stop Task, audit timeline, reviews, and reputation endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from agenttrust.app.api.deps import get_session
from agenttrust.app.database.models import AuditEvent, SecurityEvent, Task
from agenttrust.app.orchestration.coordinator import (
    create_task_record,
    request_stop_task,
    run_task_workflow,
    task_to_response,
)
from agenttrust.app.schemas.tasks import (
    AuditEventView,
    CreateTaskRequest,
    SecurityEventView,
    StopTaskRequest,
    TaskResponse,
)
from agenttrust.app.trust.reputation import get_reputation_summary
from agenttrust.app.trust.reviews import ReviewOutcome, list_reviews_for_task, submit_review

tasks_router = APIRouter(prefix="/tasks", tags=["tasks"])
audit_router = APIRouter(tags=["audit"])
reputation_router = APIRouter(tags=["trust"])


class SubmitReviewRequest(BaseModel):
    reviewer_agent_id: str = Field(min_length=1, max_length=64)
    target_agent_id: str = Field(min_length=1, max_length=64)
    result: str = Field(description="'positive' or 'negative'")
    reason: str = Field(default="", max_length=500)


@tasks_router.post("", response_model=TaskResponse)
def create_and_optionally_run_task(body: CreateTaskRequest, request: Request) -> TaskResponse:
    factory = request.app.state.session_factory
    settings = request.app.state.settings

    session = factory()
    try:
        task = create_task_record(session, body.user_request)
        task_id = task.task_id
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    if body.auto_run:
        run_task_workflow(
            factory,
            settings,
            task_id=task_id,
            user_request=body.user_request,
            simulate_bad_work=body.simulate_bad_work,
            bad_work_mode=body.bad_work_mode,
        )

    session = factory()
    try:
        task = session.get(Task, task_id)
        return task_to_response(session, task)
    finally:
        session.close()


@tasks_router.get("", response_model=list[TaskResponse])
def list_tasks(session: Session = Depends(get_session)) -> list[TaskResponse]:
    tasks = session.scalars(select(Task).order_by(Task.created_at.desc())).all()
    return [task_to_response(session, t) for t in tasks]


@tasks_router.get("/{task_id}", response_model=TaskResponse)
def read_task(task_id: str, session: Session = Depends(get_session)) -> TaskResponse:
    task = session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task_to_response(session, task)


@tasks_router.post("/{task_id}/run", response_model=TaskResponse)
def run_existing_task(
    task_id: str,
    request: Request,
    simulate_bad_work: bool = False,
    bad_work_mode: str = "missing_sections",
) -> TaskResponse:
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    session = factory()
    try:
        task = session.get(Task, task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        user_request = task.user_request
    finally:
        session.close()

    run_task_workflow(
        factory,
        settings,
        task_id=task_id,
        user_request=user_request,
        simulate_bad_work=simulate_bad_work,
        bad_work_mode=bad_work_mode,
    )

    session = factory()
    try:
        task = session.get(Task, task_id)
        return task_to_response(session, task)
    finally:
        session.close()


@tasks_router.post("/{task_id}/stop", response_model=TaskResponse)
def stop_task(
    task_id: str,
    body: StopTaskRequest | None = None,
    session: Session = Depends(get_session),
) -> TaskResponse:
    reason = body.reason if body is not None else "Stopped by human operator."
    task = request_stop_task(session, task_id, reason)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task_to_response(session, task)


@tasks_router.get("/{task_id}/events", response_model=list[AuditEventView])
def read_task_events(task_id: str, session: Session = Depends(get_session)) -> list[AuditEventView]:
    if session.get(Task, task_id) is None:
        raise HTTPException(status_code=404, detail="Task not found")
    rows = session.scalars(
        select(AuditEvent)
        .where(AuditEvent.task_id == task_id)
        .order_by(AuditEvent.created_at, AuditEvent.event_id)
    ).all()
    return [_to_audit_view(r) for r in rows]


@tasks_router.post("/{task_id}/reviews", response_model=ReviewOutcome)
def create_review(
    task_id: str,
    body: SubmitReviewRequest,
    session: Session = Depends(get_session),
) -> ReviewOutcome:
    return submit_review(
        session,
        task_id=task_id,
        reviewer_agent_id=body.reviewer_agent_id,
        target_agent_id=body.target_agent_id,
        result=body.result,
        reason=body.reason,
    )


@tasks_router.get("/{task_id}/reviews")
def get_task_reviews(task_id: str, session: Session = Depends(get_session)) -> list[dict]:
    if session.get(Task, task_id) is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return list_reviews_for_task(session, task_id)


@reputation_router.get("/agents/{agent_id}/reputation")
def read_agent_reputation(agent_id: str, session: Session = Depends(get_session)) -> dict:
    summary = get_reputation_summary(session, agent_id)
    if summary is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return summary


@audit_router.get("/audit", response_model=list[AuditEventView])
def list_audit_events(
    task_id: str | None = Query(default=None),
    agent_id: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    session: Session = Depends(get_session),
) -> list[AuditEventView]:
    stmt = select(AuditEvent).order_by(AuditEvent.created_at.desc(), AuditEvent.event_id.desc())
    if task_id:
        stmt = stmt.where(AuditEvent.task_id == task_id)
    if event_type:
        stmt = stmt.where(AuditEvent.event_type == event_type)
    rows = session.scalars(stmt.limit(limit)).all()
    if agent_id:
        rows = [r for r in rows if r.actor_id == agent_id or agent_id in (r.related_agent_ids or [])]
    return [_to_audit_view(r) for r in rows]


@audit_router.get("/security/events", response_model=list[SecurityEventView])
def list_security_events(
    attack_type: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    session: Session = Depends(get_session),
) -> list[SecurityEventView]:
    stmt = select(SecurityEvent).order_by(SecurityEvent.created_at.desc(), SecurityEvent.event_id.desc())
    if attack_type:
        stmt = stmt.where(SecurityEvent.attack_type == attack_type)
    rows = session.scalars(stmt.limit(limit)).all()
    return [
        SecurityEventView(
            event_id=r.event_id,
            attack_type=r.attack_type,
            source_agent_id=r.source_agent_id,
            target_agent_id=r.target_agent_id,
            outcome=r.outcome,
            reason=r.reason,
            task_id=r.task_id,
            created_at=r.created_at,
        )
        for r in rows
    ]


def _to_audit_view(r: AuditEvent) -> AuditEventView:
    return AuditEventView(
        event_id=r.event_id,
        task_id=r.task_id,
        run_id=r.run_id,
        actor_type=r.actor_type,
        actor_id=r.actor_id,
        event_type=r.event_type,
        action=r.action,
        details_summary=r.details_summary,
        decision=r.decision,
        reason=r.reason,
        related_agent_ids=list(r.related_agent_ids or []),
        severity=r.severity,
        created_at=r.created_at,
    )
