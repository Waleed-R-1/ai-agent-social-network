"""Attack C — Bad work simulation.

Supports three modes:
- missing_sections: omits required sections.
- malformed: breaks the Pydantic output schema.
- wrong_content: PASSES Pydantic schema & fills every required section, but uses
  off-topic content, unsupported absolute claims, and a fabricated citation.
"""

from sqlalchemy.orm import sessionmaker

from agenttrust.app.config import Settings
from agenttrust.app.database.models import Agent
from agenttrust.app.database.session import session_scope
from agenttrust.app.orchestration.coordinator import create_task_record, run_task_workflow

DEMO_TASK = (
    "Prepare a structured research brief about the benefits, limitations and risks "
    "of generative AI in education."
)


def run_bad_work_attack(
    session_factory: sessionmaker,
    settings: Settings,
    *,
    mode: str = "wrong_content",
) -> dict:
    """Run Attack C in mock mode (deterministic) against active registered agents."""
    if mode not in ("missing_sections", "malformed", "wrong_content"):
        raise ValueError("mode must be one of: missing_sections, malformed, wrong_content")

    mock_settings = settings.model_copy(update={"agenttrust_mode": "mock", "groq_api_key": ""})

    with session_scope(session_factory) as session:
        task = create_task_record(session, DEMO_TASK)
        task_id = task.task_id
        scores_before = {a.agent_id: a.reputation_score for a in session.query(Agent).all()}

    out = run_task_workflow(
        session_factory,
        mock_settings,
        task_id=task_id,
        user_request=DEMO_TASK,
        simulate_bad_work=True,
        bad_work_mode=mode,
    )

    with session_scope(session_factory) as session:
        scores_after = {a.agent_id: (a.name, a.reputation_score) for a in session.query(Agent).all()}

    by_role = {a["role"]: a for a in out.get("selected_agents", [])}
    analyst_id = by_role.get("analysis", {}).get("agent_id")
    rep_change = None
    if analyst_id and analyst_id in scores_before and analyst_id in scores_after:
        rep_change = {
            "agent_id": analyst_id,
            "name": scores_after[analyst_id][0],
            "before": scores_before[analyst_id],
            "after": scores_after[analyst_id][1],
            "delta": round(scores_after[analyst_id][1] - scores_before[analyst_id], 2),
        }

    ver = out.get("verification_result") or {}
    return {
        "attack_type": "bad_work",
        "mode": mode,
        "outcome": "blocked" if out["status"] == "rejected" else out["status"],
        "task_id": task_id,
        "what_was_tried": (
            f"Simulated a bad Analyst Agent returning '{mode}' output while claiming completion."
        ),
        "revision_count": out.get("revision_count", 0),
        "verification_passed": ver.get("passed", False),
        "verification_score": ver.get("score"),
        "issues_detected": ver.get("issues", []),
        "reasons": ver.get("reasons", []),
        "analyst_reputation": rep_change,
    }
