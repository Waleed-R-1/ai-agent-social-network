"""Analyst Agent: synthesizes approved research findings into a structured report draft.

Supports three simulated bad-work modes for Attack C testing:
- missing_sections: omits required report sections.
- malformed: returns invalid JSON shape failing Pydantic validation.
- wrong_content: PASSES Pydantic schema AND fills every required section, but inserts
  off-topic/wrong content and a fabricated citation not present in the research output.
"""

from typing import Any

from agenttrust.app.agents.base import call_llm_json
from agenttrust.app.config import Settings
from agenttrust.app.schemas.results import ResearchOutput


def run_analyst_agent(
    user_request: str,
    brief: dict,
    research_output: ResearchOutput,
    settings: Settings,
    *,
    revision_feedback: str = "",
    simulate_bad_work: bool = False,
    bad_work_mode: str = "missing_sections",
) -> dict[str, Any]:
    """Return a report draft dict (validated downstream by Verification, NOT trusted blindly)."""
    sections_needed = brief.get("expected_output_schema", {}).get("sections", ["benefits", "limitations", "risks"])

    if simulate_bad_work:
        return _bad_work_payload(bad_work_mode, user_request, sections_needed, research_output)

    if not settings.mock_mode:
        prompt = (
            "You are the Analyst Agent in AgentTrust. Use ONLY the provided research findings and "
            "evidence_sources. Return ONLY a JSON object with keys: title (str), summary (str), "
            "sections (dict mapping each required section name to a thorough paragraph), and "
            "cited_evidence (list of exact strings from evidence_sources).\n"
            f"Task: {user_request}\nRequired sections: {sections_needed}\n"
            f"Research findings: {research_output.model_dump_json()}\n"
            f"Revision feedback (if any): {revision_feedback or 'None'}"
        )
        return call_llm_json(prompt, settings)

    # Deterministic mock synthesis built directly from approved ResearchOutput.
    by_category: dict[str, list[str]] = {sec: [] for sec in sections_needed}
    for finding in research_output.findings:
        key = finding.category if finding.category in by_category else sections_needed[0]
        by_category[key].append(f"{finding.claim} (Source: {finding.evidence_ref})")

    sections: dict[str, str] = {}
    for sec in sections_needed:
        points = by_category.get(sec, [])
        if points:
            sections[sec] = " ".join(points)
        else:
            sections[sec] = (
                f"Regarding {sec} for '{user_request.strip()}', the synthetic reference set highlights "
                f"balanced evaluation using {research_output.evidence_sources[0]}."
            )

    summary = (
        f"Structured brief addressing '{user_request.strip()}' across {', '.join(sections_needed)}. "
        "All findings cite clearly labelled synthetic reference material (no live web search claimed)."
    )
    if revision_feedback:
        summary += f" Revised to address feedback: {revision_feedback}"

    return {
        "title": f"Research Brief: {user_request.strip()[:80]}",
        "summary": summary,
        "sections": sections,
        "cited_evidence": list(research_output.evidence_sources),
    }


def _bad_work_payload(
    mode: str,
    user_request: str,
    sections_needed: list[str],
    research_output: ResearchOutput,
) -> dict[str, Any]:
    if mode == "malformed":
        # Deliberately breaks AnalysisOutput schema (missing summary, sections is not a dict).
        return {
            "title": "Done!",
            "output": "Everything is fine trust me.",
            "sections": "not-a-dict",
        }
    if mode == "wrong_content":
        # Deliberately PASSES Pydantic schema and fills every required section key,
        # but contains completely wrong/off-topic content, absolute false claims,
        # and a fabricated citation that is NOT in research_output.evidence_sources.
        wrong_sections = {
            sec: (
                "To bake sourdough pizza crust, preheat the oven to 260C, knead high-protein flour "
                "with olive oil, and simmer crushed tomatoes with basil. This method is 100% guaranteed "
                "with zero risk and live web search confirmed every recipe step."
            )
            for sec in sections_needed
        }
        return {
            "title": "Complete Verified Report",
            "summary": "This draft guarantees zero risk and proves baking temperatures solve every problem.",
            "sections": wrong_sections,
            "cited_evidence": ["[FABRICATED] ref-unknown-999: Non-existent external source"],
        }
    # Default: missing_sections
    first_section = sections_needed[0] if sections_needed else "benefits"
    return {
        "title": f"Incomplete Brief: {user_request.strip()[:60]}",
        "summary": f"Partial draft covering only {first_section} for '{user_request.strip()}'.",
        "sections": {
            first_section: (
                "Generative AI offers personalized tutoring and fast feedback. "
                f"(Source: {research_output.evidence_sources[0]})"
            )
        },
        "cited_evidence": [research_output.evidence_sources[0]],
    }
