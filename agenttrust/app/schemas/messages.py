"""Signed inter-agent message contracts."""

from typing import Any

from pydantic import BaseModel, Field

ALLOWED_MESSAGE_TYPES = frozenset(
    {
        "task_assignment",
        "research_result",
        "analysis_draft",
        "verification_result",
        "revision_request",
        "review_submission",
    }
)


class SignedMessage(BaseModel):
    message_id: str = Field(min_length=1, max_length=64)
    task_id: str | None = Field(default=None, max_length=64)
    sender_agent_id: str = Field(min_length=1, max_length=64)
    recipient_agent_id: str = Field(min_length=1, max_length=64)
    message_type: str = Field(min_length=1, max_length=64)
    timestamp: str = Field(min_length=1, max_length=64)
    nonce: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)
    signature: str = ""


class MessageValidationResult(BaseModel):
    valid: bool
    message_id: str
    sender_agent_id: str
    status: str
    reason: str
    security_event_id: str | None = None
    audit_event_id: str | None = None
