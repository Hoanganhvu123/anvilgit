"""Payload mapper translating PostgreSQL events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_postgres_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound PostgreSQL event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported postgres event: {event_type}")
    return {
        "bundle": "postgres",
        "category": "data",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
