"""Typed shared state for the LangGraph multi-agent task workflow."""

from typing import Any, TypedDict


class AgentTaskState(TypedDict):
    task_id: str
    run_id: str
    user_request: str
    task_brief: dict[str, Any]
    required_capabilities: list[str]
    selected_agents: list[dict[str, Any]]
    research_result: dict[str, Any] | None
    analysis_result: dict[str, Any] | None
    verification_result: dict[str, Any] | None
    status: str
    revision_count: int
    max_revisions: int
    cancellation_requested: bool
    simulate_bad_work: bool
    bad_work_mode: str
    executed_steps: list[str]
    errors: list[dict[str, Any]]
    audit_event_ids: list[str]
    reputation_updates: list[dict[str, Any]]
