"""Coordinator helpers: create, run, cancel, and read tasks."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from agenttrust.app.audit.events import log_audit_event
from agenttrust.app.config import Settings
from agenttrust.app.database.models import Agent, Task, TaskAssignment, utcnow
from agenttrust.app.database.session import session_scope
from agenttrust.app.orchestration.graph import build_task_graph, make_initial_state
from agenttrust.app.schemas.tasks import TaskAssignmentView, TaskResponse


def create_task_record(session: Session, user_request: str) -> Task:
    task = Task(
        task_id=f"task-{uuid.uuid4().hex[:12]}",
        user_request=user_request.strip(),
        status="queued",
        cancellation_requested=0,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(task)
    session.flush()
    log_audit_event(
        session,
        actor_type="user",
        actor_id="operator",
        event_type="task_created",
        action="create_task",
        decision="queued",
        reason="User submitted task without selecting agent IDs.",
        details_summary=task.user_request[:200],
        task_id=task.task_id,
    )
    return task


def run_task_workflow(
    session_factory: sessionmaker,
    settings: Settings,
    *,
    task_id: str,
    user_request: str,
    simulate_bad_work: bool = False,
    bad_work_mode: str = "missing_sections",
    private_keys: dict[str, str] | None = None,
    step_hook=None,
) -> dict:
    compiled = build_task_graph(
        session_factory,
        settings,
        private_keys=private_keys,
        step_hook=step_hook,
        
    )
    initial = make_initial_state(
        task_id=task_id,
        user_request=user_request,
        simulate_bad_work=simulate_bad_work,
        bad_work_mode=bad_work_mode,
    )
    return compiled.invoke(initial)


def request_stop_task(session: Session, task_id: str, reason: str) -> Task | None:
    """Persist cancellation_requested=1 so the workflow stops at the next safe checkpoint."""
    task = session.get(Task, task_id)
    if task is None:
        return None
    task.cancellation_requested = 1
    if task.status in ("queued", "running", "verifying"):
        task.status = "cancelled"
    task.updated_at = utcnow()
    session.flush()
    log_audit_event(
        session,
        actor_type="user",
        actor_id="operator",
        event_type="task_stop_requested",
        action="stop_task",
        decision="cancelled",
        reason=(
            f"{reason.strip()} Note: if a synchronous provider call is already running, "
            "cancellation takes effect at the next safe checkpoint and prevents all further agent steps."
        ),
        task_id=task.task_id,
        severity="warning",
    )
    return task


def task_to_response(session: Session, task: Task) -> TaskResponse:
    rows = session.scalars(
        select(TaskAssignment)
        .where(TaskAssignment.task_id == task.task_id)
        .order_by(TaskAssignment.assigned_at, TaskAssignment.assignment_id)
    ).all()
    agent_ids = {r.agent_id for r in rows}
    names: dict[str, str] = {}
    if agent_ids:
        for agent in session.scalars(select(Agent).where(Agent.agent_id.in_(agent_ids))).all():
            names[agent.agent_id] = agent.name
    return TaskResponse(
        task_id=task.task_id,
        user_request=task.user_request,
        status=task.status,
        cancellation_requested=bool(task.cancellation_requested),
        structured_brief=task.structured_brief,
        assignments=[
            TaskAssignmentView(
                assignment_id=r.assignment_id,
                agent_id=r.agent_id,
                agent_name=names.get(r.agent_id, ""),
                role=r.role,
                status=r.status,
                selection_reason=r.selection_reason,
            )
            for r in rows
        ],
        result=task.result,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def get_task_response(session_factory: sessionmaker, task_id: str) -> TaskResponse | None:
    with session_scope(session_factory) as session:
        task = session.get(Task, task_id)
        if task is None:
            return None
        return task_to_response(session, task)
