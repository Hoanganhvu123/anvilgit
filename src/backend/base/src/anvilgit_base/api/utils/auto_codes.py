"""Deterministic human-readable domain codes for AnvilGit entities."""

from __future__ import annotations

import hashlib
import re
import secrets

_CODE_ALPHABET = "kmpqrstuvwxyz"
_PREFIX_RE = re.compile(r"^[A-Z]{2,6}$")


def generate_code(prefix: str, sequence: int | None = None, *, seed: str | None = None) -> str:
    """Return a deterministic or random entity code such as TRL-0042 or BTC-9F2A1C."""
    clean = prefix.upper().strip()
    if not _PREFIX_RE.match(clean):
        raise ValueError(f"Invalid code prefix: {prefix!r}")
    if sequence is not None:
        return f"{clean}-{sequence:04d}"
    if seed is not None:
        digest = hashlib.sha256(f"{clean}:{seed}".encode("utf-8")).hexdigest()[:6].upper()
        return f"{clean}-{digest}"
    return f"{clean}-{secrets.token_hex(3).upper()}"


def generate_trail_code(sequence: int | None = None, *, seed: str | None = None) -> str:
    """Generate an Agent Trail code (TRL-XXXX)."""
    return generate_code("TRL", sequence, seed=seed)


def generate_batch_code(sequence: int | None = None, *, seed: str | None = None) -> str:
    """Generate a Merge Batch code (BTC-XXXX)."""
    return generate_code("BTC", sequence, seed=seed)


def generate_bisect_code(sequence: int | None = None, *, seed: str | None = None) -> str:
    """Generate a Bisect Run code (BSX-XXXX)."""
    return generate_code("BSX", sequence, seed=seed)


def generate_pipeline_code(sequence: int | None = None, *, seed: str | None = None) -> str:
    """Generate a CI Pipeline Run code (RUN-XXXX)."""
    return generate_code("RUN", sequence, seed=seed)


def generate_change_id(seed: str | None = None) -> str:
    """Generate a Jujutsu-style reverse-hex change_id using letters k-z."""
    raw = hashlib.sha256(seed.encode("utf-8")).digest() if seed else secrets.token_bytes(16)
    chars: list[str] = []
    for byte in raw[:8]:
        chars.append(_CODE_ALPHABET[(byte >> 4) % len(_CODE_ALPHABET)])
        chars.append(_CODE_ALPHABET[(byte & 0x0F) % len(_CODE_ALPHABET)])
    return "".join(chars[:12])
