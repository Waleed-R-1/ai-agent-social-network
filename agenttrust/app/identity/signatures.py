"""Canonical Ed25519 message signing and verification.

The signature binds message_id, task_id, sender_agent_id, recipient_agent_id,
message_type, timestamp, nonce, and payload so altering any field breaks verification.
"""

import base64
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from agenttrust.app.schemas.messages import SignedMessage


def canonical_envelope(message: SignedMessage | dict[str, Any]) -> dict[str, Any]:
    """Return the exact signed envelope fields (signature excluded)."""
    data = message.model_dump() if isinstance(message, SignedMessage) else dict(message)
    return {
        "message_id": data["message_id"],
        "task_id": data.get("task_id"),
        "sender_agent_id": data["sender_agent_id"],
        "recipient_agent_id": data["recipient_agent_id"],
        "message_type": data["message_type"],
        "timestamp": data["timestamp"],
        "nonce": data["nonce"],
        "payload": data.get("payload", {}),
    }


def canonical_bytes(message: SignedMessage | dict[str, Any]) -> bytes:
    """Serialize the envelope deterministically as UTF-8 JSON bytes."""
    envelope = canonical_envelope(message)
    return json.dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_envelope(message: SignedMessage | dict[str, Any], private_key_b64: str) -> str:
    """Sign a canonical message envelope with a base64-encoded raw Ed25519 private key."""
    raw_private = base64.b64decode(private_key_b64, validate=True)
    private_key = Ed25519PrivateKey.from_private_bytes(raw_private)
    signature = private_key.sign(canonical_bytes(message))
    return base64.b64encode(signature).decode("ascii")


def build_signed_message(
    *,
    sender_agent_id: str,
    recipient_agent_id: str,
    message_type: str,
    payload: dict[str, Any],
    private_key_b64: str,
    task_id: str | None = None,
    message_id: str | None = None,
    nonce: str | None = None,
    timestamp: str | None = None,
) -> SignedMessage:
    """Create and sign a new SignedMessage."""
    msg = SignedMessage(
        message_id=message_id or f"msg-{uuid.uuid4().hex[:12]}",
        task_id=task_id,
        sender_agent_id=sender_agent_id,
        recipient_agent_id=recipient_agent_id,
        message_type=message_type,
        timestamp=timestamp or datetime.now(timezone.utc).isoformat(),
        nonce=nonce or uuid.uuid4().hex[:16],
        payload=payload,
        signature="",
    )
    signature = sign_envelope(msg, private_key_b64)
    return msg.model_copy(update={"signature": signature})


def verify_signature(message: SignedMessage | dict[str, Any], signature_b64: str, public_key_b64: str) -> bool:
    """Verify an Ed25519 signature over the canonical envelope. Never raises on bad input."""
    if not signature_b64 or not public_key_b64:
        return False
    try:
        raw_public = base64.b64decode(public_key_b64, validate=True)
        raw_sig = base64.b64decode(signature_b64, validate=True)
        public_key = Ed25519PublicKey.from_public_bytes(raw_public)
        public_key.verify(raw_sig, canonical_bytes(message))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False
