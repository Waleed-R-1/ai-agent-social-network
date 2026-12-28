"""Structured agent output schemas used for deterministic validation."""

from pydantic import BaseModel, Field


class Finding(BaseModel):
    claim: str = Field(min_length=1)
    category: str = Field(min_length=1)
    evidence_ref: str = Field(min_length=1)


class ResearchOutput(BaseModel):
    topic: str = Field(min_length=1)
    source_mode: str = Field(description="'synthetic_reference' or 'llm_groq'")
    findings: list[Finding] = Field(min_length=1)
    evidence_sources: list[str] = Field(min_length=1)


class AnalysisOutput(BaseModel):
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    sections: dict[str, str] = Field(default_factory=dict)
    cited_evidence: list[str] = Field(default_factory=list)


class VerificationIssue(BaseModel):
    code: str
    severity: str  # "error" or "warning"
    message: str
    checker: str  # "deterministic" or "verification_agent"


class VerificationOutput(BaseModel):
    passed: bool
    score: int = Field(ge=0, le=100)
    checker_agent_id: str
    deterministic_passed: bool
    agent_review_passed: bool
    issues: list[VerificationIssue] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    recommendation: str  # "approve", "revise", or "reject"
