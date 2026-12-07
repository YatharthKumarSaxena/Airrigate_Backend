"""
Gateway Credential Security Utility Module.

Layer: Utility / Security.
Interacts with: `app.configs.settings`, `app.middlewares.common.gateway_auth`,
    and `scripts.seed`.

Responsibilities:
    - Derive deterministic HMAC-SHA256 hashes of gateway keys using the
      configured server pepper so plaintext gateway keys are never persisted
      in PostgreSQL while still enabling O(1) indexed database lookup.
    - Provide constant-time digest comparison via `hmac.compare_digest`.

Does NOT own:
    - HTTP header extraction or farm database queries (owned by auth middleware
      and `FarmRepository`).
"""

import hashlib
import hmac


def hash_gateway_key(raw_key: str, pepper: str) -> str:
    """
    Compute the deterministic HMAC-SHA256 hex digest for a gateway key.

    Why HMAC-SHA256 instead of raw SHA-256 or per-row bcrypt:
        1. Including a server-side secret pepper protects against rainbow-table
           or offline dictionary attacks if the database is leaked.
        2. Deterministic hashing enables direct indexed lookup on
           `farms.gateway_key_hash` from an incoming `X-Gateway-Key` header
           without iterating and hashing against every farm row.

    Parameters:
        raw_key (str): Plaintext gateway key supplied by seed data or `X-Gateway-Key`.
        pepper (str): Server-side secret pepper (`Settings.gateway_key_pepper`).

    Returns:
        str: Lowercase 64-character hexadecimal HMAC-SHA256 digest.

    Raises:
        ValueError: If `raw_key` or `pepper` is empty after stripping.
    """
    cleaned_key = raw_key.strip()
    if not cleaned_key:
        raise ValueError("Gateway key cannot be empty.")
    if not pepper:
        raise ValueError("Gateway key pepper cannot be empty.")

    return hmac.new(
        key=pepper.encode("utf-8"),
        msg=cleaned_key.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).hexdigest()


def verify_gateway_key(raw_key: str, stored_hash: str, pepper: str) -> bool:
    """
    Verify a plaintext gateway key against a stored HMAC-SHA256 digest in constant time.

    Parameters:
        raw_key (str): Incoming plaintext gateway key from request headers.
        stored_hash (str): Hexadecimal hash stored on the `Farm` record.
        pepper (str): Server-side secret pepper (`Settings.gateway_key_pepper`).

    Returns:
        bool: True if the computed digest matches `stored_hash`, False otherwise.
    """
    try:
        candidate_hash = hash_gateway_key(raw_key=raw_key, pepper=pepper)
    except ValueError:
        return False

    return hmac.compare_digest(candidate_hash, stored_hash)
