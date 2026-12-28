"""Agent registration and discovery contracts."""

from datetime import datetime

from pydantic import BaseModel, Field

ALLOWED_CAPABILITIES = frozenset(
    {
        "research",
        "retrieval",
        "evidence_collection",
        "analysis",
        "synthesis",
        "report_writing",
        "quality_check",
        "schema_validation",
        "evidence_check",
    }
)

ALLOWED_PERMISSIONS = frozenset(
    {
        "read_sources",
        "write_report",
        "submit_verification",
        "sign_messages",
    }
)


class RegisterAgentRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    owner_id: str | None = None
    owner_display_name: str = Field(min_length=1, max_length=200)
    capabilities: list[str] = Field(min_length=1)
    permissions: list[str] = Field(min_length=1)


class AgentProfile(BaseModel):
    agent_id: str
    name: str
    description: str
    owner_id: str
    owner_display_name: str
    capabilities: list[str]
    permissions: list[str]
    public_key: str
    status: str
    reputation_score: float
    created_at: datetime
    updated_at: datetime


ALLOWED_AGENT_STATUSES = frozenset({"pending", "active", "suspended", "revoked"})


class UpdateAgentStatusRequest(BaseModel):
    status: str = Field(min_length=1, max_length=32)
    reason: str = Field(default="Human operator status update.", max_length=500)


class RegisterAgentResponse(AgentProfile):
    private_key: str
    private_key_handling: str


class DiscoverySelection(BaseModel):
    role: str
    agent_id: str
    agent_name: str
    reason: str


class TaskDiscoveryResponse(BaseModel):
    outcome: str
    task_brief: dict
    required_capabilities: list[str]
    selected_agents: list[DiscoverySelection]
    missing_roles: list[str]
    explanation: str
