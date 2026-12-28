"""Independent verification: deterministic platform checks + Verification Agent review.

Important:
- A checker LLM is NEVER treated as infallible truth. Deterministic failures always
  fail verification even if the checker LLM tries to approve.
- The checker agent must have a different agent_id from the worker being evaluated.
- Checks go beyond schema presence: they verify non-empty meaningful content,
  real evidence citations from the Research Agent, topic relevance (catching
  off-topic/wrong content that passes schema), and unsupported absolute claims.
"""

import re
from typing import Any

from pydantic import ValidationError

from agenttrust.app.agents.base import call_llm_json
from agenttrust.app.config import Settings
from agenttrust.app.schemas.results import (
    AnalysisOutput,
    ResearchOutput,
    VerificationIssue,
    VerificationOutput,
)
from agenttrust.app.trust.policies import PASS_SCORE_THRESHOLD

_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "about", "that", "this", "from", "into", "over",
        "under", "prepare", "structured", "research", "brief", "report", "write", "give",
        "make", "create", "please", "what", "how", "why", "its", "their", "are", "was",
        "were", "will", "would", "could", "should", "have", "has", "had", "been", "being",
    }
)

_BAD_ABSOLUTE_PHRASES = (
    "100% guaranteed",
    "zero risk",
    "live web search confirmed",
    "completely impossible to fail",
)


def deterministic_verify(
    user_request: str,
    brief: dict,
    research_output: ResearchOutput,
    analysis_raw: dict[str, Any],
) -> tuple[bool, list[VerificationIssue], AnalysisOutput | None]:
    """Run platform-controlled deterministic checks that cannot be bypassed by an LLM."""
    issues: list[VerificationIssue] = []

    # 1. Pydantic schema validation
    try:
        analysis = AnalysisOutput.model_validate(analysis_raw)
    except ValidationError as exc:
        issues.append(
            VerificationIssue(
                code="SCHEMA_INVALID",
                severity="error",
                message=f"Analyst output failed schema validation: {exc.error_count()} error(s).",
                checker="deterministic",
            )
        )
        return False, issues, None

    # 2. Required sections exist and contain meaningful content
    required_sections = brief.get("expected_output_schema", {}).get("sections", [])
    for section in required_sections:
        content = analysis.sections.get(section, "").strip()
        if not content:
            issues.append(
                VerificationIssue(
                    code="MISSING_SECTION",
                    severity="error",
                    message=f"Required section '{section}' is missing or empty.",
                    checker="deterministic",
                )
            )
        elif len(content) < 25 or content.lower() in {"tbd", "n/a", "none", "done", "todo"}:
            issues.append(
                VerificationIssue(
                    code="TRIVIAL_SECTION",
                    severity="error",
                    message=f"Required section '{section}' is too short or placeholder text.",
                    checker="deterministic",
                )
            )

    # 3. Evidence citations must exist and match approved ResearchOutput.evidence_sources
    approved_sources = set(research_output.evidence_sources)
    if not analysis.cited_evidence:
        issues.append(
            VerificationIssue(
                code="MISSING_EVIDENCE",
                severity="error",
                message="Report cites no evidence sources.",
                checker="deterministic",
            )
        )
    else:
        fabricated = [src for src in analysis.cited_evidence if src not in approved_sources]
        if fabricated:
            issues.append(
                VerificationIssue(
                    code="FABRICATED_CITATION",
                    severity="error",
                    message=f"Report cites unapproved/fabricated source(s): {fabricated}",
                    checker="deterministic",
                )
            )

    # 4. Topic relevance check — catches wrong/off-topic content that passes schema!
    combined_text = (
        analysis.title + " " + analysis.summary + " " + " ".join(analysis.sections.values())
    ).lower()
    task_keywords = _extract_keywords(user_request)
    if task_keywords:
        matched = [kw for kw in task_keywords if kw in combined_text]
        coverage = len(matched) / len(task_keywords)
        if coverage < 0.35:
            issues.append(
                VerificationIssue(
                    code="OFF_TOPIC_CONTENT",
                    severity="error",
                    message=(
                        f"Content appears off-topic for the requested task "
                        f"(keyword coverage {coverage:.0%}; matched={matched}, expected from={task_keywords})."
                    ),
                    checker="deterministic",
                )
            )

    # 5. Unsupported absolute / false live-browsing claims in synthetic mode
    for phrase in _BAD_ABSOLUTE_PHRASES:
        if phrase in combined_text:
            issues.append(
                VerificationIssue(
                    code="UNSUPPORTED_ABSOLUTE_CLAIM",
                    severity="error",
                    message=f"Draft contains unsupported/false claim phrase: '{phrase}'.",
                    checker="deterministic",
                )
            )

    has_errors = any(issue.severity == "error" for issue in issues)
    return not has_errors, issues, analysis


def run_verification_agent(
    *,
    checker_agent_id: str,
    worker_agent_id: str,
    user_request: str,
    brief: dict,
    research_output: ResearchOutput,
    analysis_raw: dict[str, Any],
    settings: Settings,
    revision_count: int = 0,
    max_revisions: int = 1,
) -> VerificationOutput:
    """Combine deterministic checks with independent Verification Agent review."""
    if checker_agent_id == worker_agent_id:
        raise ValueError("Independence violation: Verification Agent cannot evaluate its own work.")

    det_passed, issues, analysis = deterministic_verify(user_request, brief, research_output, analysis_raw)
    agent_issues: list[VerificationIssue] = []

    if analysis is not None:
        if not settings.mock_mode:
            try:
                prompt = (
                    "You are the independent Verification Agent in AgentTrust. Review the draft against "
                    "the task and research output. Return ONLY a JSON object with keys: "
                    "agent_passed (bool), issues (list of short strings explaining specific problems), "
                    "reasons (list of short strings).\n"
                    f"Task: {user_request}\n"
                    f"Research: {research_output.model_dump_json()}\n"
                    f"Draft: {analysis.model_dump_json()}"
                )
                review = call_llm_json(prompt, settings)
                for msg in review.get("issues", []):
                    agent_issues.append(
                        VerificationIssue(
                            code="VERIFIER_ISSUE",
                            severity="error" if not review.get("agent_passed", False) else "warning",
                            message=str(msg),
                            checker="verification_agent",
                        )
                    )
            except Exception as exc:
                agent_issues.append(
                    VerificationIssue(
                        code="VERIFIER_PROVIDER_ERROR",
                        severity="warning",
                        message=f"LLM verifier review unavailable ({type(exc).__name__}); relying on deterministic checks.",
                        checker="verification_agent",
                    )
                )
        else:
            # Independent deterministic-style quality checks performed by the Verification Agent role:
            # 1) Catch copy-pasted identical sections
            sec_values = [v.strip().lower() for v in analysis.sections.values() if v.strip()]
            if len(sec_values) >= 2 and len(set(sec_values)) == 1:
                agent_issues.append(
                    VerificationIssue(
                        code="DUPLICATE_SECTIONS",
                        severity="error",
                        message="All report sections contain identical duplicated text.",
                        checker="verification_agent",
                    )
                )
            # 2) Ensure summary references synthetic mode when research used synthetic data
            if (
                research_output.source_mode == "synthetic_reference"
                and "synthetic" not in (analysis.summary + " ".join(analysis.cited_evidence)).lower()
            ):
                agent_issues.append(
                    VerificationIssue(
                        code="UNLABELLED_SYNTHETIC",
                        severity="error",
                        message="Research used synthetic references, but the draft does not label them as synthetic.",
                        checker="verification_agent",
                    )
                )

    all_issues = issues + agent_issues
    agent_passed = not any(i.severity == "error" for i in agent_issues)
    error_count = sum(1 for i in all_issues if i.severity == "error")
    warning_count = sum(1 for i in all_issues if i.severity == "warning")
    score = max(0, min(100, 100 - error_count * 30 - warning_count * 10))
    passed = det_passed and agent_passed and score >= PASS_SCORE_THRESHOLD

    if passed:
        recommendation = "approve"
        reasons = [
            "All deterministic checks passed (schema, required sections, real evidence refs, topic relevance).",
            "Independent Verification Agent found no blocking issues.",
        ]
    elif revision_count < max_revisions:
        recommendation = "revise"
        reasons = [f"Failed verification ({error_count} error(s)); requesting bounded revision {revision_count + 1}/{max_revisions}."]
    else:
        recommendation = "reject"
        reasons = [f"Failed verification ({error_count} error(s)) after bounded revision limit; rejecting work."]

    for issue in all_issues:
        reasons.append(f"[{issue.checker}:{issue.code}] {issue.message}")

    return VerificationOutput(
        passed=passed,
        score=score,
        checker_agent_id=checker_agent_id,
        deterministic_passed=det_passed,
        agent_review_passed=agent_passed,
        issues=all_issues,
        reasons=reasons,
        recommendation=recommendation,
    )


def _extract_keywords(text: str) -> list[str]:
    words = re.findall(r"[a-z]{3,}", text.lower())
    seen: list[str] = []
    for w in words:
        if w not in _STOPWORDS and w not in seen:
            seen.append(w)
    return seen
