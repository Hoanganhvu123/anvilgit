"""Payload mapper translating Snyk events into AnvilGit envelopes."""

from __future__ import annotations

from ..provider import SUPPORTED_EVENTS


def map_snyk_event(event_type: str, payload: dict[str, object]) -> dict[str, object]:
    """Normalize an inbound Snyk event for AnvilGit routing."""
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"Unsupported snyk event: {event_type}")
    return {
        "bundle": "snyk",
        "category": "security",
        "event_type": event_type,
        "org": str(payload.get("org", "anvil-labs")),
        "repo": str(payload.get("repo", "core-forge")),
        "payload_keys": sorted(payload.keys()),
    }
