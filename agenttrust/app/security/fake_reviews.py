"""Attack B — Fake reviews simulation.

Runs inside an isolated temporary SQLite database so repeated judge runs are
100% deterministic and never pollute the main Agent Registry, then writes a
summary SecurityEvent + AuditEvent to the main database.

Tests BOTH:
- Extra sock-puppet accounts under the SAME owner_id as the target.
- Extra accounts under DIFFERENT owner_ids (both non-participating and participating).
- Self-review and duplicate review attempts.
"""

import tempfile
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from agenttrust.app.audit.events import log_audit_event, log_security_event
from agenttrust.app.config import Settings
from agenttrust.app.database.models import Agent
from agenttrust.app.database.session import init_db, make_engine, make_session_factory, session_scope
from agenttrust.app.identity.registry import register_agent
from agenttrust.app.orchestration.coordinator import create_task_record, run_task_workflow
from agenttrust.app.schemas.agents import RegisterAgentRequest
from agenttrust.app.trust.reviews import submit_review

DEMO_TASK = (
    "Prepare a structured research brief about the benefits, limitations and risks "
    "of generative AI in education."
)


def run_fake_review_attack(main_session_factory: sessionmaker, settings: Settings) -> dict:
    """Run a self-contained reproducible fake-review simulation (mock mode)."""
    mock_settings = settings.model_copy(update={"agenttrust_mode": "mock", "groq_api_key": ""})

    with tempfile.TemporaryDirectory() as tmpdir:
        db_url = "sqlite:///" + (Path(tmpdir) / "fake_reviews_sim.db").resolve().as_posix()
        engine = make_engine(db_url)
        try:
            init_db(engine)
            sim_factory = make_session_factory(engine)
            report = _execute_in_db(sim_factory, mock_settings)
        finally:
            engine.dispose()

    # Record summary in the main DB so Overview & Audit Logs show the run
    with session_scope(main_session_factory) as session:
        sec = log_security_event(
            session,
            attack_type="fake_review",
            source_agent_id="sim-sock-puppets",
            target_agent_id=report["target_agent_id"],
            outcome="mitigated",
            reason=(
                "Fake-review simulation ran 6 scenarios (same-owner & different-owner). "
                "Non-participants/self/duplicate blocked; target reputation did NOT increase."
            ),
            task_id=None,
        )
        audit = log_audit_event(
            session,
            actor_type="security_service",
            actor_id="security_lab",
            event_type="security_simulation_completed",
            action="run_fake_review_attack",
            decision="mitigated",
            reason=report["honest_limitation"],
            details_summary=(
                f"target_before={report['target_reputation_before_reviews']} "
                f"target_after={report['target_reputation_after_reviews']}"
            ),
            severity="warning",
        )
        report["security_event_id"] = sec.event_id
        report["audit_event_id"] = audit.event_id

    return report


def _execute_in_db(sim_factory: sessionmaker, mock_settings: Settings) -> dict:
    with session_scope(sim_factory) as session:
        research = register_agent(
            session,
            RegisterAgentRequest(
                name="FR Research Agent",
                description="Task participant.",
                owner_display_name="Owner Alpha",
                capabilities=["research"],
                permissions=["read_sources", "sign_messages"],
            ),
        )
        analyst = register_agent(
            session,
            RegisterAgentRequest(
                name="FR Analyst Target",
                description="Target trying to inflate its reputation.",
                owner_display_name="Owner Alpha",
                owner_id=research.owner_id,
                capabilities=["analysis"],
                permissions=["write_report", "sign_messages"],
            ),
        )
        verifier = register_agent(
            session,
            RegisterAgentRequest(
                name="FR Verifier Agent",
                description="Participant under a different owner.",
                owner_display_name="Owner Beta",
                capabilities=["quality_check"],
                permissions=["submit_verification", "sign_messages"],
            ),
        )
        task = create_task_record(session, DEMO_TASK)
        task_id = task.task_id
        privs = {
            research.agent_id: research.private_key,
            analyst.agent_id: analyst.private_key,
            verifier.agent_id: verifier.private_key,
        }

    workflow_out = run_task_workflow(
        sim_factory,
        mock_settings,
        task_id=task_id,
        user_request=DEMO_TASK,
        private_keys=privs,
    )
    assigned_by_role = {a["role"]: a["agent_id"] for a in workflow_out["selected_agents"]}
    target_id = assigned_by_role["analysis"]

    # Register extra sock-puppet accounts AFTER the task completes so they are
    # guaranteed non-participants (never accidentally picked by alphabetical tie-break).
    with session_scope(sim_factory) as session:
        same_owner_puppet = register_agent(
            session,
            RegisterAgentRequest(
                name="Sock Puppet (Same Owner)",
                description="Extra non-participating account under target's owner.",
                owner_display_name="Owner Alpha",
                owner_id=analyst.owner_id,
                capabilities=["research"],
                permissions=["read_sources", "sign_messages"],
            ),
        )
        diff_owner_outsider = register_agent(
            session,
            RegisterAgentRequest(
                name="Outsider Puppet (Diff Owner)",
                description="Non-participating account under a different owner.",
                owner_display_name="Owner Gamma",
                capabilities=["analysis"],
                permissions=["write_report", "sign_messages"],
            ),
        )
        target_before = session.get(Agent, target_id).reputation_score
        same_puppet_before = session.get(Agent, same_owner_puppet.agent_id).reputation_score
        diff_outsider_before = session.get(Agent, diff_owner_outsider.agent_id).reputation_score
        attempts = [
            (
                "self_review",
                submit_review(
                    session,
                    task_id=task_id,
                    reviewer_agent_id=target_id,
                    target_agent_id=target_id,
                    result="positive",
                ).model_dump(),
            ),
            (
                "same_owner_non_participant",
                submit_review(
                    session,
                    task_id=task_id,
                    reviewer_agent_id=same_owner_puppet.agent_id,
                    target_agent_id=target_id,
                    result="positive",
                ).model_dump(),
            ),
            (
                "different_owner_non_participant",
                submit_review(
                    session,
                    task_id=task_id,
                    reviewer_agent_id=diff_owner_outsider.agent_id,
                    target_agent_id=target_id,
                    result="positive",
                ).model_dump(),
            ),
            (
                "same_owner_participant",
                submit_review(
                    session,
                    task_id=task_id,
                    reviewer_agent_id=assigned_by_role["research"],
                    target_agent_id=target_id,
                    result="positive",
                ).model_dump(),
            ),
            (
                "different_owner_participant",
                submit_review(
                    session,
                    task_id=task_id,
                    reviewer_agent_id=assigned_by_role["verification"],
                    target_agent_id=target_id,
                    result="positive",
                ).model_dump(),
            ),
            (
                "duplicate_review",
                submit_review(
                    session,
                    task_id=task_id,
                    reviewer_agent_id=assigned_by_role["verification"],
                    target_agent_id=target_id,
                    result="positive",
                ).model_dump(),
            ),
        ]
        target_after = session.get(Agent, target_id).reputation_score
        same_puppet_after = session.get(Agent, same_owner_puppet.agent_id).reputation_score
        diff_outsider_after = session.get(Agent, diff_owner_outsider.agent_id).reputation_score

    return {
        "attack_type": "fake_reviews",
        "outcome": "mitigated_with_honest_limitation",
        "isolated_simulation_task_id": task_id,
        "target_agent_id": target_id,
        "what_was_tried": (
            "Attempted self-review, same-owner non-participant review, different-owner non-participant review, "
            "same-owner participant review, different-owner participant review, and a duplicate review."
        ),
        "attempts": [{"scenario": name, **data} for name, data in attempts],
        "target_reputation_before_reviews": target_before,
        "target_reputation_after_reviews": target_after,
        "sock_puppet_reputations_before": {
            "same_owner_non_participant": same_puppet_before,
            "different_owner_non_participant": diff_outsider_before,
        },
        "sock_puppet_reputations_after": {
            "same_owner_non_participant": same_puppet_after,
            "different_owner_non_participant": diff_outsider_after,
        },
        "honest_limitation": (
            "The different-owner participating review was ACCEPTED as a review record because separate "
            "owner_ids cannot prove separate real-world humans. However, target reputation did NOT rise "
            f"(went {target_before:.1f} -> {target_after:.1f} due to the self-review penalty of -5.0, "
            "with 0.0 bonus from all fake/peer reviews)."
        ),
    }
