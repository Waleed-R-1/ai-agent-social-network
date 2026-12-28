"""LangGraph workflow orchestrating Research -> Analyst -> Verification.

The graph is only the workflow engine. Identity, permissions, discovery,
verification, reputation, and audit services remain separate platform modules.
"""

import json
import uuid
from pathlib import Path
from typing import Any

from langgraph.graph import END, StateGraph
from sqlalchemy.orm import sessionmaker

from agenttrust.app.agents.analyst import run_analyst_agent
from agenttrust.app.agents.research import run_research_agent
from agenttrust.app.agents.verifier import run_verification_agent
from agenttrust.app.audit.events import log_audit_event, log_security_event
from agenttrust.app.config import PROJECT_ROOT, Settings
from agenttrust.app.database.models import Agent, Task, TaskAssignment, utcnow
from agenttrust.app.database.session import session_scope
from agenttrust.app.identity.message_validation import validate_and_record_message
from agenttrust.app.identity.signatures import build_signed_message
from agenttrust.app.orchestration.discovery import discover_for_task, parse_task_brief
from agenttrust.app.orchestration.state import AgentTaskState
from agenttrust.app.schemas.results import ResearchOutput
from agenttrust.app.trust.policies import (
    DELTA_TASK_APPROVED,
    DELTA_WORK_REJECTED,
    MAX_REVISIONS,
)
from agenttrust.app.trust.reputation import apply_reputation_event

DEFAULT_KEYS_FILE = PROJECT_ROOT / "secrets" / "demo_keys.json"


def _load_local_private_keys(keys_path: Path = DEFAULT_KEYS_FILE) -> dict[str, str]:
    """Load optional local demo private keys (gitignored). Map agent_id -> private_key_b64."""
    if not keys_path.exists():
        return {}
    try:
        raw = json.loads(keys_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    mapping: dict[str, str] = {}
    if isinstance(raw, dict):
        for entry in raw.values():
            if isinstance(entry, dict) and entry.get("agent_id") and entry.get("private_key"):
                mapping[entry["agent_id"]] = entry["private_key"]
    return mapping


def build_task_graph(
    session_factory: sessionmaker,
    settings: Settings,
    *,
    private_keys: dict[str, str] | None = None,
    step_hook=None,
):
    """Build a compiled LangGraph StateGraph bound to platform services.

    `step_hook(stage_name, task_id)` is an optional test hook run right before a
    checkpoint so cancellation tests can simulate pressing Stop Task mid-workflow.
    """
    keys_map = private_keys if private_keys is not None else _load_local_private_keys()

    def _check_cancelled(state: AgentTaskState) -> bool:
        with session_scope(session_factory) as session:
            task = session.get(Task, state["task_id"])
            if task is not None and task.cancellation_requested:
                return True
        return bool(state.get("cancellation_requested"))

    def _mark_cancelled(state: AgentTaskState, stage: str) -> dict[str, Any]:
        with session_scope(session_factory) as session:
            task = session.get(Task, state["task_id"])
            if task is not None:
                task.status = "cancelled"
                task.updated_at = utcnow()
            ev = log_audit_event(
                session,
                actor_type="platform",
                actor_id="workflow_guard",
                event_type="task_cancelled_checkpoint",
                action=f"halt_before_{stage}",
                decision="cancelled",
                reason=f"Stop request detected at safe checkpoint before '{stage}'. No further agent step executed.",
                task_id=state["task_id"],
                run_id=state["run_id"],
                severity="warning",
            )
            ev_id = ev.event_id
        return {
            "status": "cancelled",
            "cancellation_requested": True,
            "audit_event_ids": [*state["audit_event_ids"], ev_id],
        }

    def _update_task_status(task_id: str, status: str) -> None:
        with session_scope(session_factory) as session:
            task = session.get(Task, task_id)
            if task is not None and task.status != "cancelled":
                task.status = status
                task.updated_at = utcnow()

    def _maybe_sign_and_validate(
        *,
        task_id: str,
        sender_id: str,
        recipient_id: str,
        message_type: str,
        payload: dict[str, Any],
    ) -> str | None:
        priv = keys_map.get(sender_id)
        if not priv:
            return None
        msg = build_signed_message(
            sender_agent_id=sender_id,
            recipient_agent_id=recipient_id,
            message_type=message_type,
            payload=payload,
            private_key_b64=priv,
            task_id=task_id,
        )
        with session_scope(session_factory) as session:
            res = validate_and_record_message(session, msg, enforce_task_membership=True)
            if not res.valid:
                raise PermissionError(f"Signed message rejected: {res.reason}")
            return res.audit_event_id

    # --- Nodes ---

    def parse_task_node(state: AgentTaskState) -> dict[str, Any]:
        if _check_cancelled(state):
            return _mark_cancelled(state, "parse_task")
        brief = parse_task_brief(state["user_request"])
        with session_scope(session_factory) as session:
            task = session.get(Task, state["task_id"])
            if task is not None:
                task.structured_brief = brief
                task.status = "running"
                task.updated_at = utcnow()
            ev = log_audit_event(
                session,
                actor_type="platform",
                actor_id="coordinator",
                event_type="task_parsed",
                action="parse_task",
                decision="ok",
                reason=f"Derived required sections: {brief['expected_output_schema']['sections']}",
                details_summary=f"risk_level={brief['risk_level']}",
                task_id=state["task_id"],
                run_id=state["run_id"],
            )
            ev_id = ev.event_id
        return {
            "task_brief": brief,
            "required_capabilities": ["research", "analysis", "quality_check"],
            "status": "running",
            "executed_steps": [*state["executed_steps"], "parse_task"],
            "audit_event_ids": [*state["audit_event_ids"], ev_id],
        }

    def discover_agents_node(state: AgentTaskState) -> dict[str, Any]:
        if step_hook:
            step_hook("discover_agents", state["task_id"])
        if _check_cancelled(state):
            return _mark_cancelled(state, "discover_agents")
        with session_scope(session_factory) as session:
            discovery = discover_for_task(session, state["user_request"])
            if discovery.outcome != "selected":
                ev = log_audit_event(
                    session,
                    actor_type="platform",
                    actor_id="discovery",
                    event_type="discovery_failed",
                    action="discover_agents",
                    decision="no_suitable_agent",
                    reason=discovery.explanation,
                    task_id=state["task_id"],
                    run_id=state["run_id"],
                    severity="warning",
                )
                return {
                    "status": "failed",
                    "selected_agents": [],
                    "errors": [
                        *state["errors"],
                        {
                            "stage": "discover_agents",
                            "message": discovery.explanation,
                            "missing_roles": discovery.missing_roles,
                        },
                    ],
                    "executed_steps": [*state["executed_steps"], "discover_agents"],
                    "audit_event_ids": [*state["audit_event_ids"], ev.event_id],
                }
            selected_dicts = [item.model_dump() for item in discovery.selected_agents]
            ev = log_audit_event(
                session,
                actor_type="platform",
                actor_id="discovery",
                event_type="agents_discovered",
                action="discover_agents",
                decision="selected",
                reason=discovery.explanation,
                task_id=state["task_id"],
                run_id=state["run_id"],
                related_agent_ids=[item.agent_id for item in discovery.selected_agents],
            )
            ev_id = ev.event_id
        return {
            "selected_agents": selected_dicts,
            "executed_steps": [*state["executed_steps"], "discover_agents"],
            "audit_event_ids": [*state["audit_event_ids"], ev_id],
        }

    def assign_and_authorize_node(state: AgentTaskState) -> dict[str, Any]:
        if _check_cancelled(state):
            return _mark_cancelled(state, "assign_and_authorize")
        with session_scope(session_factory) as session:
            for item in state["selected_agents"]:
                agent = session.get(Agent, item["agent_id"])
                if agent is None or agent.status != "active":
                    msg = f"Agent '{item['agent_id']}' is no longer active."
                    return {
                        "status": "failed",
                        "errors": [*state["errors"], {"stage": "assign_and_authorize", "message": msg}],
                        "executed_steps": [*state["executed_steps"], "assign_and_authorize"],
                    }
                session.add(
                    TaskAssignment(
                        assignment_id=f"asgn-{uuid.uuid4().hex[:12]}",
                        task_id=state["task_id"],
                        agent_id=item["agent_id"],
                        role=item["role"],
                        status="assigned",
                        selection_reason=item["reason"],
                        assigned_at=utcnow(),
                    )
                )
            ev = log_audit_event(
                session,
                actor_type="platform",
                actor_id="policy_service",
                event_type="agents_assigned",
                action="assign_and_authorize",
                decision="authorized",
                reason="All 3 distinct roles verified active and permitted.",
                task_id=state["task_id"],
                run_id=state["run_id"],
                related_agent_ids=[i["agent_id"] for i in state["selected_agents"]],
            )
            ev_id = ev.event_id
        return {
            "executed_steps": [*state["executed_steps"], "assign_and_authorize"],
            "audit_event_ids": [*state["audit_event_ids"], ev_id],
        }

    def research_node(state: AgentTaskState) -> dict[str, Any]:
        if step_hook:
            step_hook("research", state["task_id"])
        if _check_cancelled(state):
            return _mark_cancelled(state, "research")
        by_role = {i["role"]: i for i in state["selected_agents"]}
        researcher = by_role["research"]
        analyst = by_role["analysis"]
        try:
            output = run_research_agent(state["user_request"], state["task_brief"], settings)
            payload = output.model_dump()
            msg_ev = _maybe_sign_and_validate(
                task_id=state["task_id"],
                sender_id=researcher["agent_id"],
                recipient_id=analyst["agent_id"],
                message_type="research_result",
                payload=payload,
            )
        except Exception as exc:
            return _fail_node(state, "research", exc, session_factory)

        # Check cancellation again before accepting result
        if _check_cancelled(state):
            return _mark_cancelled(state, "accept_research")

        with session_scope(session_factory) as session:
            ev = log_audit_event(
                session,
                actor_type="agent",
                actor_id=researcher["agent_id"],
                event_type="research_completed",
                action="research",
                decision="ok",
                reason=f"Produced {len(payload['findings'])} findings and {len(payload['evidence_sources'])} source(s).",
                details_summary=f"source_mode={payload['source_mode']} signed={msg_ev is not None}",
                task_id=state["task_id"],
                run_id=state["run_id"],
                related_agent_ids=[researcher["agent_id"]],
            )
            ev_id = ev.event_id
        new_events = [ev_id] + ([msg_ev] if msg_ev else [])
        return {
            "research_result": payload,
            "executed_steps": [*state["executed_steps"], "research"],
            "audit_event_ids": [*state["audit_event_ids"], *new_events],
        }

    def analyze_node(state: AgentTaskState) -> dict[str, Any]:
        if step_hook:
            step_hook("analyze", state["task_id"])
        if _check_cancelled(state):
            return _mark_cancelled(state, "analyze")
        by_role = {i["role"]: i for i in state["selected_agents"]}
        analyst = by_role["analysis"]
        verifier = by_role["verification"]
        research_out = ResearchOutput.model_validate(state["research_result"])
        feedback = ""
        if state.get("verification_result"):
            feedback = "; ".join(state["verification_result"].get("reasons", [])[:3])
        is_revision = state["revision_count"] > 0 or bool(state.get("verification_result"))
        try:
            draft = run_analyst_agent(
                state["user_request"],
                state["task_brief"],
                research_out,
                settings,
                revision_feedback=feedback,
                simulate_bad_work=state["simulate_bad_work"],
                bad_work_mode=state["bad_work_mode"],
            )
            msg_ev = _maybe_sign_and_validate(
                task_id=state["task_id"],
                sender_id=analyst["agent_id"],
                recipient_id=verifier["agent_id"],
                message_type="analysis_draft",
                payload=draft if isinstance(draft, dict) else {"raw": str(draft)},
            )
        except Exception as exc:
            return _fail_node(state, "analyze", exc, session_factory)

        if _check_cancelled(state):
            return _mark_cancelled(state, "accept_analysis")

        new_rev = state["revision_count"] + 1 if is_revision else state["revision_count"]
        with session_scope(session_factory) as session:
            ev = log_audit_event(
                session,
                actor_type="agent",
                actor_id=analyst["agent_id"],
                event_type="analysis_completed",
                action="analyze_revision" if is_revision else "analyze",
                decision="submitted_for_verification",
                reason=f"Draft submitted (revision={new_rev}, simulate_bad_work={state['simulate_bad_work']}).",
                details_summary=f"signed={msg_ev is not None} bad_work_mode={state['bad_work_mode'] if state['simulate_bad_work'] else 'none'}",
                task_id=state["task_id"],
                run_id=state["run_id"],
                related_agent_ids=[analyst["agent_id"]],
            )
            ev_id = ev.event_id
        new_events = [ev_id] + ([msg_ev] if msg_ev else [])
        return {
            "analysis_result": draft,
            "revision_count": new_rev,
            "executed_steps": [*state["executed_steps"], "analyze"],
            "audit_event_ids": [*state["audit_event_ids"], *new_events],
        }

    def verify_node(state: AgentTaskState) -> dict[str, Any]:
        if step_hook:
            step_hook("verify", state["task_id"])
        if _check_cancelled(state):
            return _mark_cancelled(state, "verify")
        _update_task_status(state["task_id"], "verifying")
        by_role = {i["role"]: i for i in state["selected_agents"]}
        analyst = by_role["analysis"]
        verifier = by_role["verification"]
        research_out = ResearchOutput.model_validate(state["research_result"])
        try:
            ver = run_verification_agent(
                checker_agent_id=verifier["agent_id"],
                worker_agent_id=analyst["agent_id"],
                user_request=state["user_request"],
                brief=state["task_brief"],
                research_output=research_out,
                analysis_raw=state["analysis_result"] or {},
                settings=settings,
                revision_count=state["revision_count"],
                max_revisions=state["max_revisions"],
            )
            ver_dict = ver.model_dump()
            msg_ev = _maybe_sign_and_validate(
                task_id=state["task_id"],
                sender_id=verifier["agent_id"],
                recipient_id="platform",
                message_type="verification_result",
                payload=ver_dict,
            )
        except Exception as exc:
            return _fail_node(state, "verify", exc, session_factory)

        if _check_cancelled(state):
            return _mark_cancelled(state, "accept_verification")

        with session_scope(session_factory) as session:
            ev = log_audit_event(
                session,
                actor_type="agent",
                actor_id=verifier["agent_id"],
                event_type="verification_completed",
                action="verify",
                decision=ver.recommendation,
                reason="; ".join(ver.reasons[:4]),
                details_summary=f"passed={ver.passed} score={ver.score} issues={len(ver.issues)} signed={msg_ev is not None}",
                task_id=state["task_id"],
                run_id=state["run_id"],
                related_agent_ids=[verifier["agent_id"], analyst["agent_id"]],
                severity="info" if ver.passed else "warning",
            )
            ev_id = ev.event_id
        new_events = [ev_id] + ([msg_ev] if msg_ev else [])
        return {
            "verification_result": ver_dict,
            "executed_steps": [*state["executed_steps"], "verify"],
            "audit_event_ids": [*state["audit_event_ids"], *new_events],
        }

    def record_outcome_node(state: AgentTaskState) -> dict[str, Any]:
        if _check_cancelled(state):
            return _mark_cancelled(state, "record_outcome")
        ver = state.get("verification_result") or {}
        by_role = {i["role"]: i for i in state["selected_agents"]}
        rep_updates: list[dict[str, Any]] = []
        passed = bool(ver.get("passed"))
        final_status = "completed" if passed else "rejected"

        with session_scope(session_factory) as session:
            if passed:
                for role, agent_info in by_role.items():
                    ev = apply_reputation_event(
                        session,
                        agent_id=agent_info["agent_id"],
                        delta=DELTA_TASK_APPROVED,
                        reason=f"Task '{state['task_id']}' approved after deterministic & independent verification (role={role}).",
                        task_id=state["task_id"],
                        evidence_ref=f"task_approved:{state['task_id']}:{role}",
                    )
                    if ev is not None:
                        rep_updates.append({"agent_id": ev.agent_id, "role": role, "delta": ev.delta, "reason": ev.reason})
            else:
                analyst = by_role["analysis"]
                issue_codes = [i.get("code", "") for i in ver.get("issues", [])]
                ev = apply_reputation_event(
                    session,
                    agent_id=analyst["agent_id"],
                    delta=DELTA_WORK_REJECTED,
                    reason=f"Work rejected on task '{state['task_id']}' (issues={issue_codes}).",
                    task_id=state["task_id"],
                    evidence_ref=f"work_rejected:{state['task_id']}:analysis",
                )
                if ev is not None:
                    rep_updates.append({"agent_id": ev.agent_id, "role": "analysis", "delta": ev.delta, "reason": ev.reason})
                if state["simulate_bad_work"]:
                    log_security_event(
                        session,
                        attack_type="bad_work",
                        source_agent_id=analyst["agent_id"],
                        target_agent_id=by_role["verification"]["agent_id"],
                        outcome="blocked",
                        reason=f"Bad work ({state['bad_work_mode']}) rejected: {issue_codes}",
                        task_id=state["task_id"],
                    )

            for assignment in session.query(TaskAssignment).filter_by(task_id=state["task_id"]).all():
                assignment.status = final_status

            outcome_ev = log_audit_event(
                session,
                actor_type="platform",
                actor_id="reputation_service",
                event_type="task_outcome_recorded",
                action="record_outcome",
                decision=final_status,
                reason=f"Recorded {len(rep_updates)} reputation update(s).",
                task_id=state["task_id"],
                run_id=state["run_id"],
                severity="info" if passed else "warning",
            )
            ev_id = outcome_ev.event_id

        return {
            "status": final_status,
            "reputation_updates": rep_updates,
            "executed_steps": [*state["executed_steps"], "record_outcome"],
            "audit_event_ids": [*state["audit_event_ids"], ev_id],
        }

    def finalize_node(state: AgentTaskState) -> dict[str, Any]:
        final_status = state["status"]
        result_payload = {
            "status": final_status,
            "executed_steps": [*state["executed_steps"], "finalize"],
            "revision_count": state["revision_count"],
            "selected_agents": state["selected_agents"],
            "research_result": state["research_result"],
            "analysis_result": state["analysis_result"],
            "verification_result": state["verification_result"],
            "reputation_updates": state["reputation_updates"],
            "errors": state["errors"],
        }
        with session_scope(session_factory) as session:
            task = session.get(Task, state["task_id"])
            if task is not None:
                if task.cancellation_requested:
                    final_status = "cancelled"
                    result_payload["status"] = "cancelled"
                task.status = final_status
                task.result = result_payload
                task.updated_at = utcnow()
            log_audit_event(
                session,
                actor_type="platform",
                actor_id="coordinator",
                event_type="task_finalized",
                action="finalize",
                decision=final_status,
                reason=f"Task finished with status='{final_status}' (revisions={state['revision_count']}).",
                task_id=state["task_id"],
                run_id=state["run_id"],
                severity="info" if final_status == "completed" else "warning",
            )
        return {
            "status": final_status,
            "executed_steps": result_payload["executed_steps"],
        }

    # --- Conditional routers ---

    def _route_after_status(state: AgentTaskState, next_node: str) -> str:
        if state["status"] in ("cancelled", "failed"):
            return "finalize"
        return next_node

    def _route_after_verify(state: AgentTaskState) -> str:
        if state["status"] in ("cancelled", "failed"):
            return "finalize"
        ver = state.get("verification_result") or {}
        if ver.get("recommendation") == "revise" and state["revision_count"] < state["max_revisions"]:
            return "analyze"
        return "record_outcome"

    graph = StateGraph(AgentTaskState)
    graph.add_node("parse_task", parse_task_node)
    graph.add_node("discover_agents", discover_agents_node)
    graph.add_node("assign_and_authorize", assign_and_authorize_node)
    graph.add_node("research", research_node)
    graph.add_node("analyze", analyze_node)
    graph.add_node("verify", verify_node)
    graph.add_node("record_outcome", record_outcome_node)
    graph.add_node("finalize", finalize_node)

    graph.set_entry_point("parse_task")
    graph.add_conditional_edges("parse_task", lambda s: _route_after_status(s, "discover_agents"))
    graph.add_conditional_edges("discover_agents", lambda s: _route_after_status(s, "assign_and_authorize"))
    graph.add_conditional_edges("assign_and_authorize", lambda s: _route_after_status(s, "research"))
    graph.add_conditional_edges("research", lambda s: _route_after_status(s, "analyze"))
    graph.add_conditional_edges("analyze", lambda s: _route_after_status(s, "verify"))
    graph.add_conditional_edges("verify", _route_after_verify)
    graph.add_edge("record_outcome", "finalize")
    graph.add_edge("finalize", END)

    return graph.compile()


def _fail_node(
    state: AgentTaskState,
    stage: str,
    exc: Exception,
    session_factory: sessionmaker,
) -> dict[str, Any]:
    message = f"{type(exc).__name__}: {exc}"
    with session_scope(session_factory) as session:
        ev = log_audit_event(
            session,
            actor_type="platform",
            actor_id="workflow_guard",
            event_type="node_failed",
            action=stage,
            decision="failed",
            reason=message,
            task_id=state["task_id"],
            run_id=state["run_id"],
            severity="error",
        )
        ev_id = ev.event_id
    return {
        "status": "failed",
        "errors": [*state["errors"], {"stage": stage, "message": message}],
        "executed_steps": [*state["executed_steps"], stage],
        "audit_event_ids": [*state["audit_event_ids"], ev_id],
    }


def make_initial_state(
    *,
    task_id: str,
    user_request: str,
    simulate_bad_work: bool = False,
    bad_work_mode: str = "missing_sections",
    max_revisions: int = MAX_REVISIONS,
) -> AgentTaskState:
    return {
        "task_id": task_id,
        "run_id": f"run-{uuid.uuid4().hex[:10]}",
        "user_request": user_request,
        "task_brief": {},
        "required_capabilities": [],
        "selected_agents": [],
        "research_result": None,
        "analysis_result": None,
        "verification_result": None,
        "status": "queued",
        "revision_count": 0,
        "max_revisions": max_revisions,
        "cancellation_requested": False,
        "simulate_bad_work": simulate_bad_work,
        "bad_work_mode": bad_work_mode,
        "executed_steps": [],
        "errors": [],
        "audit_event_ids": [],
        "reputation_updates": [],
    }





