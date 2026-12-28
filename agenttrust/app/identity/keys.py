"""Ed25519 key generation. The server stores only the public key."""

import base64

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat


def generate_ed25519_keypair() -> tuple[str, str]:
    """Return (public_key_b64, private_key_b64). The private key is not stored."""
    private_key = Ed25519PrivateKey.generate()
    public_raw = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    private_raw = private_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    return _b64(public_raw), _b64(private_raw)


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")
