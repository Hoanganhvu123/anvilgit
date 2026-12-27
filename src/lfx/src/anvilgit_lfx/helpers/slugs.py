"""Organization, repository, and stack slug validation helpers."""

from __future__ import annotations

import re

SLUG_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$")


def validate_slug(value: str, *, label: str = "slug") -> str:
    """Validate and return a normalized lowercase slug."""
    cleaned = value.strip().lower()
    if not SLUG_PATTERN.match(cleaned) or ".." in cleaned:
        raise ValueError(f"Invalid {label}: {value!r}")
    return cleaned
