
"""Research Agent: produces structured findings with labelled evidence references."""

from agenttrust.app.agents.base import call_llm_json
from agenttrust.app.config import Settings
from agenttrust.app.schemas.results import Finding, ResearchOutput


SYNTHETIC_EDUCATION_SOURCES = [
    "[SYNTHETIC] ref-edu-01: Classroom tutoring study summary (demo dataset)",
    "[SYNTHETIC] ref-edu-02: Educator workload and drafting survey (demo dataset)",
    "[SYNTHETIC] ref-edu-03: Academic integrity and hallucination review (demo dataset)",
    "[SYNTHETIC] ref-edu-04: Student privacy and bias policy brief (demo dataset)",
]


def normalize_evidence_references(raw: dict) -> dict:
    """
    Normalize integer evidence references into their corresponding
    evidence source strings before Pydantic validation.

    Integer references are treated as 1-based indexes.
    String references are preserved.
    """

    evidence_sources = raw.get("evidence_sources", [])

    if not isinstance(evidence_sources, list):
        raise ValueError("evidence_sources must be a list.")

    findings = raw.get("findings", [])

    if not isinstance(findings, list):
        raise ValueError("findings must be a list.")

    for finding in findings:
        if not isinstance(finding, dict):
            raise ValueError("Each finding must be a JSON object.")

        ref = finding.get("evidence_ref")

        if isinstance(ref, bool):
            raise ValueError("Boolean evidence references are not allowed.")

        if isinstance(ref, int):
            if 1 <= ref <= len(evidence_sources):
                finding["evidence_ref"] = evidence_sources[ref - 1]
            else:
                raise ValueError(
                    f"Invalid evidence_ref index: {ref}. "
                    f"Available evidence sources: {len(evidence_sources)}"
                )

    return raw


def run_research_agent(
    user_request: str,
    brief: dict,
    settings: Settings,
) -> ResearchOutput:
    """Gather findings and evidence references in mock mode or optional Groq live mode."""

    # LIVE GROQ MODE
    if not settings.mock_mode:
        prompt = (
            "You are the Research Agent in AgentTrust. "
            "Return ONLY a valid JSON object with these keys: "
            "topic (string), "
            "source_mode ('llm_groq'), "
            "findings (list of objects containing claim, category, evidence_ref), "
            "and evidence_sources (list of non-empty strings).\n\n"

            "IMPORTANT RULES:\n"
            "1. Every evidence_ref must be a STRING.\n"
            "2. Never return evidence_ref as an integer.\n"
            "3. Each evidence_ref must exactly match an entry in evidence_sources.\n"
            "4. Do not invent evidence sources or claim live web browsing.\n"
            "5. Clearly label model knowledge and synthetic sources.\n\n"

            f"Task: {user_request}\n"
            f"Required sections: "
            f"{brief.get('expected_output_schema', {}).get('sections', [])}"
        )

        raw = call_llm_json(prompt, settings)

        # Normalize LLM output before Pydantic validation.
        raw = normalize_evidence_references(raw)

        return ResearchOutput.model_validate(raw)

    # MOCK MODE: EDUCATION / AI TOPICS
    lowered = user_request.lower()

    if "education" in lowered or "ai" in lowered:
        return ResearchOutput(
            topic=user_request.strip(),
            source_mode="synthetic_reference",
            findings=[
                Finding(
                    claim=(
                        "Generative AI enables personalized tutoring, adaptive "
                        "explanations, and faster formative feedback for students "
                        "learning at different paces."
                    ),
                    category="benefits",
                    evidence_ref=SYNTHETIC_EDUCATION_SOURCES[0],
                ),
                Finding(
                    claim=(
                        "Teachers can reduce routine lesson-drafting and rubric "
                        "preparation time, freeing more time for direct mentoring."
                    ),
                    category="benefits",
                    evidence_ref=SYNTHETIC_EDUCATION_SOURCES[1],
                ),
                Finding(
                    claim=(
                        "Outputs can be fluent yet factually inaccurate "
                        "(hallucinations), lack local curriculum context, and vary "
                        "unevenly across subjects and languages."
                    ),
                    category="limitations",
                    evidence_ref=SYNTHETIC_EDUCATION_SOURCES[2],
                ),
                Finding(
                    claim=(
                        "Heavy reliance on AI drafting can mask learning gaps "
                        "and weaken independent critical thinking if assignments "
                        "are not adapted."
                    ),
                    category="limitations",
                    evidence_ref=SYNTHETIC_EDUCATION_SOURCES[2],
                ),
                Finding(
                    claim=(
                        "Risks include academic dishonesty, student data privacy "
                        "exposure, algorithmic bias, and unequal access between "
                        "well-funded and under-resourced schools."
                    ),
                    category="risks",
                    evidence_ref=SYNTHETIC_EDUCATION_SOURCES[3],
                ),
            ],
            evidence_sources=list(SYNTHETIC_EDUCATION_SOURCES),
        )

    # MOCK MODE: GENERIC SYNTHETIC RESEARCH
    sections = brief.get(
        "expected_output_schema", {}
    ).get(
        "sections",
        ["summary", "findings", "evidence"],
    )

    sources = [
        f"[SYNTHETIC] ref-{i + 1}: Synthetic reference note for '{sec}'"
        for i, sec in enumerate(sections)
    ]

    findings = [
        Finding(
            claim=(
                f"Synthetic evidence point addressing '{sec}' "
                f"for task: {user_request.strip()}."
            ),
            category=sec,
            evidence_ref=sources[i],
        )
        for i, sec in enumerate(sections)
    ]

    return ResearchOutput(
        topic=user_request.strip(),
        source_mode="synthetic_reference",
        findings=findings,
        evidence_sources=sources,
    )
