"""Write structured audit and security events without storing secrets or chain-of-thought."""

import uuid

from sqlalchemy.orm import Session

from agenttrust.app.database.models import AuditEvent, SecurityEvent, utcnow

_REDACTED_KEYS = ("api_key", "private_key", "secret", "password", "token")


def redact_text(text: str) -> str:
    """Best-effort redaction if caller accidentally includes a key=value secret."""
    lowered = text.lower()
    if any(k in lowered for k in _REDACTED_KEYS):
        lines = []
        for line in text.splitlines():
            if any(k in line.lower() for k in _REDACTED_KEYS) and ("=" in line or ":" in line):
                sep = "=" if "=" in line else ":"
                key_part = line.split(sep, 1)[0]
                lines.append(f"{key_part}{sep}[REDACTED]")
            else:
                lines.append(line)
        return "\n".join(lines)
    return text


def log_audit_event(
    session: Session,
    *,
    actor_type: str,
    actor_id: str,
    event_type: str,
    action: str,
    decision: str = "",
    reason: str = "",
    details_summary: str = "",
    task_id: str | None = None,
    run_id: str = "",
    related_agent_ids: list[str] | None = None,
    severity: str = "info",
) -> AuditEvent:
    event = AuditEvent(
        event_id=f"evt-{uuid.uuid4().hex[:12]}",
        task_id=task_id,
        run_id=run_id,
        actor_type=actor_type,
        actor_id=actor_id,
        event_type=event_type,
        action=action,
        details_summary=redact_text(details_summary),
        decision=decision,
        reason=redact_text(reason),
        related_agent_ids=list(related_agent_ids or []),
        severity=severity,
        created_at=utcnow(),
    )
    session.add(event)
    session.flush()
    return event


def log_security_event(
    session: Session,
    *,
    attack_type: str,
    source_agent_id: str,
    target_agent_id: str,
    outcome: str,
    reason: str,
    task_id: str | None = None,
) -> SecurityEvent:
    event = SecurityEvent(
        event_id=f"sec-{uuid.uuid4().hex[:12]}",
        attack_type=attack_type,
        source_agent_id=source_agent_id,
        target_agent_id=target_agent_id,
        outcome=outcome,
        reason=redact_text(reason),
        task_id=task_id,
        created_at=utcnow(),
    )
    session.add(event)
    session.flush()
    return event
