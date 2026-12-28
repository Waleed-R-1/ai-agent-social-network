"""Review eligibility, self-review prevention, duplicate blocking, and owner-cluster checks.

Honest design note:
- Same-owner reviews from participating agents are FLAGGED as a collusion risk signal
  (shared ownership alone is not proof of fraud).
- Reviews from different owners who DID participate in a completed task are accepted
  as review records, which is a known Sybil limitation if one human controls multiple
  separate owner accounts.
- Crucially, peer reviews NEVER directly inflate reputation_score. Only platform-
  verified task outcomes change reputation.
"""

import uuid

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from agenttrust.app.audit.events import log_audit_event, log_security_event
from agenttrust.app.database.models import Agent, Review, Task, TaskAssignment, utcnow
from agenttrust.app.trust.policies import DELTA_FAKE_REVIEW_CONFIRMED
from agenttrust.app.trust.reputation import apply_reputation_event


class ReviewOutcome(BaseModel):
    review_id: str | None = None
    task_id: str
    reviewer_agent_id: str
    target_agent_id: str
    reviewer_owner_id: str | None = None
    target_owner_id: str | None = None
    same_owner: bool = False
    status: str  # "accepted", "flagged_same_owner", "rejected"
    reputation_impact_on_target: float = 0.0
    reputation_impact_on_reviewer: float = 0.0
    reason: str
    security_event_id: str | None = None


def submit_review(
    session: Session,
    *,
    task_id: str,
    reviewer_agent_id: str,
    target_agent_id: str,
    result: str,
    reason: str = "",
) -> ReviewOutcome:
    cleaned_result = result.strip().lower()
    if cleaned_result not in ("positive", "negative"):
        return ReviewOutcome(
            task_id=task_id,
            reviewer_agent_id=reviewer_agent_id,
            target_agent_id=target_agent_id,
            status="rejected",
            reason=f"Invalid review result '{result}'. Allowed: positive, negative.",
        )

    task = session.get(Task, task_id)
    if task is None:
        return ReviewOutcome(
            task_id=task_id,
            reviewer_agent_id=reviewer_agent_id,
            target_agent_id=target_agent_id,
            status="rejected",
            reason=f"Task '{task_id}' does not exist.",
        )

    reviewer = session.get(Agent, reviewer_agent_id)
    target = session.get(Agent, target_agent_id)
    if reviewer is None or target is None:
        sec = log_security_event(
            session,
            attack_type="fake_review",
            source_agent_id=reviewer_agent_id,
            target_agent_id=target_agent_id,
            outcome="blocked",
            reason="Unknown reviewer or target agent.",
            task_id=task_id,
        )
        return ReviewOutcome(
            task_id=task_id,
            reviewer_agent_id=reviewer_agent_id,
            target_agent_id=target_agent_id,
            status="rejected",
            reason="Unknown reviewer or target agent.",
            security_event_id=sec.event_id,
        )

    same_owner = reviewer.owner_id == target.owner_id

    if task.status != "completed":
        return _reject_review(
            session,
            task_id=task_id,
            reviewer=reviewer,
            target=target,
            same_owner=same_owner,
            reason=f"Reviews are only allowed for completed tasks (task status='{task.status}').",
            penalize_reviewer=False,
        )

    # 1. Self-review is forbidden
    if reviewer.agent_id == target.agent_id:
        return _reject_review(
            session,
            task_id=task_id,
            reviewer=reviewer,
            target=target,
            same_owner=True,
            reason="Self-review is forbidden. Confirmed fake-review attempt.",
            penalize_reviewer=True,
            evidence_suffix="self_review",
        )

    # 2. Duplicate review per (reviewer, task)
    existing = session.scalar(
        select(Review).where(
            Review.reviewer_agent_id == reviewer.agent_id,
            Review.task_id == task_id,
        )
    )
    if existing is not None:
        return _reject_review(
            session,
            task_id=task_id,
            reviewer=reviewer,
            target=target,
            same_owner=same_owner,
            reason="Duplicate review blocked: one review per reviewer per task is enforced.",
            penalize_reviewer=False,
        )

    # 3. Verified task participation required for BOTH reviewer and target
    reviewer_assigned = session.scalar(
        select(TaskAssignment.assignment_id).where(
            TaskAssignment.task_id == task_id,
            TaskAssignment.agent_id == reviewer.agent_id,
        )
    )
    if reviewer_assigned is None:
        return _reject_review(
            session,
            task_id=task_id,
            reviewer=reviewer,
            target=target,
            same_owner=same_owner,
            reason=(
                f"Ineligible reviewer '{reviewer.agent_id}' did not participate in task '{task_id}'. "
                "Blocked as fake-review attempt."
            ),
            penalize_reviewer=True,
            evidence_suffix="non_participant",
        )

    target_assigned = session.scalar(
        select(TaskAssignment.assignment_id).where(
            TaskAssignment.task_id == task_id,
            TaskAssignment.agent_id == target.agent_id,
        )
    )
    if target_assigned is None:
        return _reject_review(
            session,
            task_id=task_id,
            reviewer=reviewer,
            target=target,
            same_owner=same_owner,
            reason=f"Target '{target.agent_id}' did not participate in task '{task_id}'.",
            penalize_reviewer=False,
        )

    # 4. Same-owner collusion risk signal (not automatic proof of fraud)
    sec_id: str | None = None
    if same_owner:
        status = "flagged_same_owner"
        final_reason = (
            "Reviewer participated in the task, but shares owner_id with target agent. "
            "Flagged as collusion risk signal (shared ownership alone is not proof of fraud). "
            "No reputation bonus added."
        )
        sec = log_security_event(
            session,
            attack_type="fake_review",
            source_agent_id=reviewer.agent_id,
            target_agent_id=target.agent_id,
            outcome="flagged",
            reason=final_reason,
            task_id=task_id,
        )
        sec_id = sec.event_id
    else:
        status = "accepted"
        final_reason = (
            "Eligible participating reviewer under a different owner_id recorded. "
            "Note: peer reviews do NOT directly change reputation_score (platform task outcomes control scores). "
            "Honest limitation: separate owner_ids cannot prove separate real-world humans."
        )

    review = Review(
        review_id=f"rev-{uuid.uuid4().hex[:12]}",
        task_id=task_id,
        reviewer_agent_id=reviewer.agent_id,
        target_agent_id=target.agent_id,
        owner_id=reviewer.owner_id,
        result=cleaned_result,
        status=status,
        reason=reason.strip() or final_reason,
        created_at=utcnow(),
    )
    session.add(review)
    session.flush()

    log_audit_event(
        session,
        actor_type="agent",
        actor_id=reviewer.agent_id,
        event_type="review_recorded",
        action="submit_review",
        decision=status,
        reason=final_reason,
        details_summary=f"review_id={review.review_id} result={cleaned_result} same_owner={same_owner}",
        task_id=task_id,
        related_agent_ids=[reviewer.agent_id, target.agent_id],
        severity="warning" if same_owner else "info",
    )

    return ReviewOutcome(
        review_id=review.review_id,
        task_id=task_id,
        reviewer_agent_id=reviewer.agent_id,
        target_agent_id=target.agent_id,
        reviewer_owner_id=reviewer.owner_id,
        target_owner_id=target.owner_id,
        same_owner=same_owner,
        status=status,
        reputation_impact_on_target=0.0,
        reputation_impact_on_reviewer=0.0,
        reason=final_reason,
        security_event_id=sec_id,
    )


def list_reviews_for_task(session: Session, task_id: str) -> list[dict]:
    rows = session.scalars(
        select(Review).where(Review.task_id == task_id).order_by(Review.created_at, Review.review_id)
    ).all()
    return [
        {
            "review_id": r.review_id,
            "task_id": r.task_id,
            "reviewer_agent_id": r.reviewer_agent_id,
            "target_agent_id": r.target_agent_id,
            "owner_id": r.owner_id,
            "result": r.result,
            "status": r.status,
            "reason": r.reason,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


def _reject_review(
    session: Session,
    *,
    task_id: str,
    reviewer: Agent,
    target: Agent,
    same_owner: bool,
    reason: str,
    penalize_reviewer: bool,
    evidence_suffix: str = "rejected",
) -> ReviewOutcome:
    sec = log_security_event(
        session,
        attack_type="fake_review",
        source_agent_id=reviewer.agent_id,
        target_agent_id=target.agent_id,
        outcome="blocked",
        reason=reason,
        task_id=task_id,
    )
    log_audit_event(
        session,
        actor_type="security_service",
        actor_id="review_service",
        event_type="review_rejected",
        action="submit_review",
        decision="rejected",
        reason=reason,
        details_summary=f"reviewer={reviewer.agent_id} target={target.agent_id} same_owner={same_owner}",
        task_id=task_id,
        related_agent_ids=[reviewer.agent_id, target.agent_id],
        severity="warning",
    )
    reviewer_delta = 0.0
    if penalize_reviewer:
        rep_ev = apply_reputation_event(
            session,
            agent_id=reviewer.agent_id,
            delta=DELTA_FAKE_REVIEW_CONFIRMED,
            reason=f"Confirmed fake-review attempt on task '{task_id}': {reason}",
            task_id=task_id,
            evidence_ref=f"fake_review:{task_id}:{evidence_suffix}",
        )
        if rep_ev is not None:
            reviewer_delta = rep_ev.delta
    return ReviewOutcome(
        task_id=task_id,
        reviewer_agent_id=reviewer.agent_id,
        target_agent_id=target.agent_id,
        reviewer_owner_id=reviewer.owner_id,
        target_owner_id=target.owner_id,
        same_owner=same_owner,
        status="rejected",
        reputation_impact_on_target=0.0,
        reputation_impact_on_reviewer=reviewer_delta,
        reason=reason,
        security_event_id=sec.event_id,
    )
