"""Independent server-side validation for signed inter-agent messages.

Critical rule: a rejected/forged message must NEVER reduce the reputation or
change the status of the agent whose ID was claimed in sender_agent_id.
"""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from agenttrust.app.audit.events import log_audit_event, log_security_event
from agenttrust.app.database.models import Agent, AgentMessage, TaskAssignment, utcnow
from agenttrust.app.identity.signatures import verify_signature
from agenttrust.app.schemas.messages import ALLOWED_MESSAGE_TYPES, MessageValidationResult, SignedMessage

DEFAULT_MAX_AGE_SECONDS = 300
DEFAULT_MAX_FUTURE_SKEW_SECONDS = 60
PLATFORM_RECIPIENTS = frozenset({"platform", "coordinator"})


def validate_and_record_message(
    session: Session,
    message: SignedMessage,
    *,
    enforce_task_membership: bool = True,
    max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS,
    max_future_skew_seconds: int = DEFAULT_MAX_FUTURE_SKEW_SECONDS,
) -> MessageValidationResult:
    """Validate identity, signature, permissions, timestamp, replay, and task membership."""
    # 1. Message type allowlist
    if message.message_type not in ALLOWED_MESSAGE_TYPES:
        return _reject(
            session,
            message,
            attack_type="forbidden_message_type",
            reason=f"Forbidden message_type '{message.message_type}'.",
        )

    # 2. Replay protection on message_id (do not insert duplicate PK row)
    if session.get(AgentMessage, message.message_id) is not None:
        return _reject(
            session,
            message,
            attack_type="replay",
            reason=f"Duplicate message_id '{message.message_id}' (possible replay attack).",
            persist_message=False,
        )

    # 3. Sender must exist in registry
    sender = session.get(Agent, message.sender_agent_id)
    if sender is None:
        return _reject(
            session,
            message,
            attack_type="impersonation",
            reason=f"Unknown sender_agent_id '{message.sender_agent_id}'.",
        )

    # 4. Sender must be active
    if sender.status != "active":
        return _reject(
            session,
            message,
            attack_type="impersonation",
            reason=f"Sender '{sender.agent_id}' is not active (status='{sender.status}').",
        )

    # 5. Sender must hold sign_messages permission
    if "sign_messages" not in set(sender.permissions or []):
        return _reject(
            session,
            message,
            attack_type="unauthorized_message",
            reason=f"Sender '{sender.agent_id}' lacks required 'sign_messages' permission.",
        )

    # 6. Timestamp format & freshness check
    ts_error = _check_timestamp(message.timestamp, max_age_seconds, max_future_skew_seconds)
    if ts_error is not None:
        return _reject(session, message, attack_type="replay", reason=ts_error)

    # 7. Replay protection on (sender_agent_id, nonce)
    existing_nonce = session.scalar(
        select(AgentMessage.message_id).where(
            AgentMessage.sender_agent_id == message.sender_agent_id,
            AgentMessage.nonce == message.nonce,
        )
    )
    if existing_nonce is not None:
        return _reject(
            session,
            message,
            attack_type="replay",
            reason=f"Reused nonce '{message.nonce}' for sender '{sender.agent_id}' (possible replay attack).",
        )

    # 8. Optional task membership check when message belongs to a task
    if message.task_id and enforce_task_membership:
        sender_assigned = session.scalar(
            select(TaskAssignment.assignment_id).where(
                TaskAssignment.task_id == message.task_id,
                TaskAssignment.agent_id == message.sender_agent_id,
            )
        )
        if sender_assigned is None:
            return _reject(
                session,
                message,
                attack_type="unauthorized_task_access",
                reason=f"Sender '{sender.agent_id}' is not assigned to task '{message.task_id}'.",
            )
        if message.recipient_agent_id not in PLATFORM_RECIPIENTS:
            recipient_assigned = session.scalar(
                select(TaskAssignment.assignment_id).where(
                    TaskAssignment.task_id == message.task_id,
                    TaskAssignment.agent_id == message.recipient_agent_id,
                )
            )
            if recipient_assigned is None:
                return _reject(
                    session,
                    message,
                    attack_type="unauthorized_task_access",
                    reason=(
                        f"Recipient '{message.recipient_agent_id}' is not assigned to task '{message.task_id}'."
                    ),
                )

    # 9. Ed25519 signature verification against the REGISTERED public key
    if not verify_signature(message, message.signature, sender.public_key):
        return _reject(
            session,
            message,
            attack_type="impersonation",
            reason=(
                f"Invalid Ed25519 signature for claimed sender '{sender.agent_id}'. "
                "Message rejected; claimed sender's reputation was NOT changed."
            ),
        )

    # All checks passed
    session.add(
        AgentMessage(
            message_id=message.message_id,
            task_id=message.task_id,
            sender_agent_id=message.sender_agent_id,
            recipient_agent_id=message.recipient_agent_id,
            message_type=message.message_type,
            payload=message.payload,
            signature=message.signature,
            nonce=message.nonce,
            message_timestamp=message.timestamp,
            validation_status="accepted",
            validation_reason="Valid identity, active status, permission, freshness, nonce, and Ed25519 signature.",
            created_at=utcnow(),
        )
    )
    audit = log_audit_event(
        session,
        actor_type="security_service",
        actor_id="platform",
        event_type="message_validated",
        action="verify_signed_message",
        decision="accepted",
        reason="Signature and identity checks passed.",
        details_summary=f"message_id={message.message_id} type={message.message_type}",
        task_id=message.task_id,
        related_agent_ids=[message.sender_agent_id, message.recipient_agent_id],
        severity="info",
    )
    return MessageValidationResult(
        valid=True,
        message_id=message.message_id,
        sender_agent_id=message.sender_agent_id,
        status="accepted",
        reason="Valid Ed25519 signature and message checks passed.",
        audit_event_id=audit.event_id,
    )


def _check_timestamp(raw_timestamp: str, max_age_seconds: int, max_future_skew_seconds: int) -> str | None:
    try:
        parsed = datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00"))
    except ValueError:
        return f"Invalid ISO-8601 timestamp '{raw_timestamp}'."
    if parsed.tzinfo is None:
        return "Timestamp must include timezone offset (UTC recommended)."
    now = datetime.now(timezone.utc)
    age = (now - parsed.astimezone(timezone.utc)).total_seconds()
    if age > max_age_seconds:
        return f"Message timestamp is expired ({age:.0f}s old; max {max_age_seconds}s)."
    if age < -max_future_skew_seconds:
        return f"Message timestamp is too far in the future ({-age:.0f}s ahead)."
    return None


def _reject(
    session: Session,
    message: SignedMessage,
    *,
    attack_type: str,
    reason: str,
    persist_message: bool = True,
) -> MessageValidationResult:
    if persist_message:
        session.add(
            AgentMessage(
                message_id=message.message_id,
                task_id=message.task_id,
                sender_agent_id=message.sender_agent_id,
                recipient_agent_id=message.recipient_agent_id,
                message_type=message.message_type,
                payload=message.payload,
                signature=message.signature,
                nonce=message.nonce,
                message_timestamp=message.timestamp,
                validation_status="rejected",
                validation_reason=reason,
                created_at=utcnow(),
            )
        )
    sec_event = log_security_event(
        session,
        attack_type=attack_type,
        source_agent_id=message.sender_agent_id,
        target_agent_id=message.recipient_agent_id,
        outcome="blocked",
        reason=reason,
        task_id=message.task_id,
    )
    audit = log_audit_event(
        session,
        actor_type="security_service",
        actor_id="platform",
        event_type="message_rejected",
        action="verify_signed_message",
        decision="rejected",
        reason=reason,
        details_summary=f"message_id={message.message_id} type={message.message_type} attack_type={attack_type}",
        task_id=message.task_id,
        related_agent_ids=[message.sender_agent_id, message.recipient_agent_id],
        severity="warning",
    )
    return MessageValidationResult(
        valid=False,
        message_id=message.message_id,
        sender_agent_id=message.sender_agent_id,
        status="rejected",
        reason=reason,
        security_event_id=sec_event.event_id,
        audit_event_id=audit.event_id,
    )
