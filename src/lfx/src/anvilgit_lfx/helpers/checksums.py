"""SHA-1/SHA-256 streaming digest and constant-time comparison helpers."""

from __future__ import annotations

import hashlib
import hmac


def sha256_hex(data: bytes) -> str:
    """Return lowercase SHA-256 hex digest."""
    return hashlib.sha256(data).hexdigest()


def digest_matches(left: str, right: str) -> bool:
    """Constant-time hex digest comparison."""
    return hmac.compare_digest(left.strip().lower(), right.strip().lower())
