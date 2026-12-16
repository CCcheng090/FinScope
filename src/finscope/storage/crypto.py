"""Authenticated AES-256-GCM envelope encryption for per-user BYOK API secrets.

Format stored in database:
    ``enc:v1:<urlsafe_b64_nonce_12B>:<urlsafe_b64_ciphertext_plus_tag>``

Never log plaintext secrets or master keys.
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_ENC_PREFIX = "enc:v1:"


def generate_master_key() -> str:
    """Generate one cryptographically strong 32-byte urlsafe base64 master key."""

    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def _derive_aes256_key(master_key: str) -> bytes:
    cleaned = (master_key or "").strip()
    if not cleaned:
        raise ValueError("FINSCOPE_MASTER_KEY is required for secret encryption")
    try:
        decoded = base64.urlsafe_b64decode(cleaned.encode("ascii"))
        if len(decoded) == 32:
            return decoded
    except Exception:
        pass
    # Deterministic SHA-256 fallback so passphrase-style keys still produce a 32-byte AES-256 key.
    return hashlib.sha256(cleaned.encode("utf-8")).digest()


def is_encrypted_secret(value: str | None) -> bool:
    return isinstance(value, str) and value.startswith(_ENC_PREFIX)


def encrypt_secret(plaintext: str, *, master_key: str, aad: str = "") -> str:
    """Encrypt one secret string with a fresh 96-bit random nonce and optional AAD."""

    key = _derive_aes256_key(master_key)
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(
        nonce,
        plaintext.encode("utf-8"),
        aad.encode("utf-8") if aad else None,
    )
    b64_nonce = base64.urlsafe_b64encode(nonce).decode("ascii")
    b64_ct = base64.urlsafe_b64encode(ciphertext).decode("ascii")
    return f"{_ENC_PREFIX}{b64_nonce}:{b64_ct}"


def decrypt_secret(stored: str, *, master_key: str | None, aad: str = "") -> str:
    """Decrypt an ``enc:v1:...`` secret; passes through unencrypted local values only when unprefixed."""

    if not stored:
        return ""
    if not is_encrypted_secret(stored):
        return stored
    if not master_key or not master_key.strip():
        raise ValueError("FINSCOPE_MASTER_KEY is required to decrypt stored secret")
    payload = stored[len(_ENC_PREFIX) :]
    nonce_b64, sep, ct_b64 = payload.partition(":")
    if not sep or not nonce_b64 or not ct_b64:
        raise ValueError("Encrypted secret payload is malformed")
    key = _derive_aes256_key(master_key)
    try:
        nonce = base64.urlsafe_b64decode(nonce_b64.encode("ascii"))
        ciphertext = base64.urlsafe_b64decode(ct_b64.encode("ascii"))
        plaintext = AESGCM(key).decrypt(
            nonce,
            ciphertext,
            aad.encode("utf-8") if aad else None,
        )
    except (InvalidTag, ValueError) as exc:
        raise ValueError("Encrypted secret failed authentication or was tampered") from exc
    return plaintext.decode("utf-8")
