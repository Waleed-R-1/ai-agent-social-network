"""Task creation, status, and cancellation schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

TASK_STATUSES = frozenset(
    {"queued", "running", "verifying", "completed", "rejected", "failed", "cancelled"}
)


class CreateTaskRequest(BaseModel):
    user_request: str = Field(min_length=1, max_length=2000)
    simulate_bad_work: bool = Field(
        default=False,
        description="Test flag for Attack C: forces Analyst to return bad output.",
    )
    bad_work_mode: str = Field(
        default="missing_sections",
        description="Bad-work mode: 'missing_sections', 'malformed', or 'wrong_content'.",
    )
    auto_run: bool = Field(
        default=True,
        description="If True, run the LangGraph workflow immediately. If False, leave queued (useful for Stop Task demos).",
    )


class StopTaskRequest(BaseModel):
    reason: str = Field(default="Stopped by human operator.", max_length=500)


class TaskAssignmentView(BaseModel):
    assignment_id: str
    agent_id: str
    agent_name: str
    role: str
    status: str
    selection_reason: str


class TaskResponse(BaseModel):
    task_id: str
    user_request: str
    status: str
    cancellation_requested: bool
    structured_brief: dict[str, Any] | None = None
    assignments: list[TaskAssignmentView] = Field(default_factory=list)
    result: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class AuditEventView(BaseModel):
    event_id: str
    task_id: str | None
    run_id: str
    actor_type: str
    actor_id: str
    event_type: str
    action: str
    details_summary: str
    decision: str
    reason: str
    related_agent_ids: list[str]
    severity: str
    created_at: datetime


class SecurityEventView(BaseModel):
    event_id: str
    attack_type: str
    source_agent_id: str
    target_agent_id: str
    outcome: str
    reason: str
    task_id: str | None
    created_at: datetime
